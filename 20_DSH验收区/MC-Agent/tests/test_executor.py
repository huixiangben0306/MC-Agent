"""执行器测试：白名单（B4/B5）、Schema 拒绝零执行（B3）、参数归一（B1/B2）、
预算收口、降级标记、处理器异常结构化（B6）、原生通路 prior 组装。"""
from __future__ import annotations

import json

import pytest

from agent import executor


@pytest.fixture()
def spy(monkeypatch):
    """替换三件工具实现为可观测桩，并捕获审计调用。"""
    calls: list = []
    audits: list = []

    def fake_kb(args, ctx):
        calls.append(("search_knowledge_base", dict(args)))
        return {"source": "fts5", "hits": [{"title": "T", "content": "C"}]}

    def fake_ctx(args, ctx):
        calls.append(("get_conversation_context", dict(args)))
        return {"history": [], "last_result_summary": "尚未计算"}

    def fake_rt(args, ctx):
        calls.append(("get_runtime_info", dict(args)))
        return {"model": "X", "llm_key_configured": False,
                "kb_status": "unconfigured", "version": "v0.7.1"}

    monkeypatch.setitem(executor.HANDLERS, "search_knowledge_base", fake_kb)
    monkeypatch.setitem(executor.HANDLERS, "get_conversation_context", fake_ctx)
    monkeypatch.setitem(executor.HANDLERS, "get_runtime_info", fake_rt)
    monkeypatch.setattr(executor.audit, "log_call",
                        lambda *a, **k: audits.append((a, k)))
    return {"calls": calls, "audits": audits}


def _script_prompt(monkeypatch, replies):
    """让 _call_prompt 按脚本依次返回；记录每次收到的 user 文本。"""
    seen: list = []
    it = iter(replies)

    def fake(system, user, defs, history):
        seen.append(user)
        return next(it)
    monkeypatch.setattr(executor, "_call_prompt", fake)
    return seen


# ── B5 / B4：白名单 ──

def test_unknown_tool_rejected_not_executed(monkeypatch, spy):
    seen = _script_prompt(monkeypatch, [
        {"parsed": {"tool": "drop_database", "arguments": {}}},
        {"parsed": {"answer": "该操作不被允许"}},
    ])
    res = executor.run("删库")
    assert res["answer"] == "该操作不被允许"
    assert "E_UNKNOWN_TOOL" in seen[1]          # 结构化错误回给了模型
    assert spy["calls"] == []                    # 零执行
    assert spy["audits"][0][1].get("error_code") == "E_UNKNOWN_TOOL"


def test_business_action_not_in_whitelist(monkeypatch, spy):
    """阶段 1 裁定：calculate_mrp 等业务动作未工具化，白名单外一律拒绝。"""
    _script_prompt(monkeypatch, [
        {"parsed": {"tool": "calculate_mrp", "arguments": {}}},
        {"parsed": {"answer": "计算请走本地引擎菜单"}},
    ])
    res = executor.run("帮我重算")
    assert spy["calls"] == []
    assert res["tool_trace"] == ["calculate_mrp"]  # 有留痕（审计口径）


# ── B3：Schema 拒绝，禁止半执行 ──

def test_missing_required_arg_rejected(monkeypatch, spy):
    seen = _script_prompt(monkeypatch, [
        {"parsed": {"tool": "search_knowledge_base", "arguments": {}}},  # 缺 query
        {"parsed": {"answer": "请补充检索内容"}},
    ])
    executor.run("查制度")
    assert spy["calls"] == []                    # handler 未被调用
    assert "E_SCHEMA" in seen[1]


def test_enum_and_type_validation(spy):
    reg_ok, _ = executor.validate_args(
        {"type": "object", "properties": {"detail": {"type": "string",
                                                     "enum": ["all", "model"]}}},
        {"detail": "model"})
    assert reg_ok
    bad_type, msg = executor.validate_args(
        {"type": "object", "properties": {"top_k": {"type": "integer"}}},
        {"top_k": "5"})
    assert not bad_type and "integer" in msg
    bad_enum, _ = executor.validate_args(
        {"type": "object", "properties": {"detail": {"type": "string",
                                                     "enum": ["all"]}}},
        {"detail": "nope"})
    assert not bad_enum
    top, _ = executor.validate_args({"type": "object"}, ["not", "a", "dict"])
    assert not top


# ── B1/B2：dict 与 JSON 字符串参数执行结果一致 ──

def test_dict_and_string_args_equivalent(spy):
    reg = executor.tool_registry.get_registry()
    r1 = executor.execute_tool("search_knowledge_base",
                               {"query": "提前期"}, reg, {})  # dict 原生
    r2 = executor.execute_tool("search_knowledge_base",
                               json.dumps({"query": "提前期"}), reg, {})  # 字符串
    assert r1 == r2 and r1["ok"] is True
    assert spy["calls"][0][1] == spy["calls"][1][1]


def test_bad_json_string_returns_structured_error(spy):
    reg = executor.tool_registry.get_registry()
    out = executor.execute_tool("search_knowledge_base", "{broken", reg, {})
    assert out["ok"] is False and out["error_code"] == "E_BAD_ARGS"
    assert spy["calls"] == []


# ── 预算收口 ──

def test_call_budget_forces_stop(monkeypatch, spy):
    n = {"i": 0}

    def loop(system, user, defs, history):
        n["i"] += 1
        return {"parsed": {"tool": "get_runtime_info", "arguments": {}}}
    monkeypatch.setattr(executor, "_call_prompt", loop)
    res = executor.run("一直查")
    assert res["degraded"] is True
    assert res["reason"] in ("E_BUDGET_CALLS", "E_BUDGET_STEPS")
    assert len(spy["calls"]) <= executor.MAX_TOOL_CALLS
    assert n["i"] <= executor.MAX_STEPS + 1


# ── B6：模型通路失败 → 降级标记（调用方回退 answer_chat） ──

def test_llm_unavailable_degrades(monkeypatch, spy):
    monkeypatch.setattr(executor, "_call_prompt",
                        lambda *a, **k: {"error": {"code": "E_LLM_UNAVAILABLE",
                                                   "message": "x"}})
    res = executor.run("你好")
    assert res["degraded"] is True and res["answer"] is None
    assert res["reason"] == "E_LLM_UNAVAILABLE"


def test_handler_exception_structured(monkeypatch, spy):
    def boom(args, ctx):
        raise RuntimeError("内部炸了 (token=sk-fake)")
    monkeypatch.setitem(executor.HANDLERS, "get_runtime_info", boom)
    seen = _script_prompt(monkeypatch, [
        {"parsed": {"tool": "get_runtime_info", "arguments": {}}},
        {"parsed": {"answer": "查询暂时不可用"}},
    ])
    res = executor.run("你连了哪个模型")
    assert res["answer"] == "查询暂时不可用"
    assert "E_INTERNAL" in seen[1]
    assert "sk-fake" not in seen[1]  # 异常信息不回显疑似凭据片段
    assert spy["audits"][-1][1].get("error_code") == "E_INTERNAL"


# ── 正常链路：一次工具后作答 ──

def test_single_tool_then_answer(monkeypatch, spy):
    _script_prompt(monkeypatch, [
        {"parsed": {"tool": "get_runtime_info", "arguments": {"detail": "all"}}},
        {"parsed": {"answer": "我连的是 X 模型，Key 未配置"}},
    ])
    res = executor.run("你连了哪个大模型？")
    assert res["degraded"] is False
    assert res["tool_trace"] == ["get_runtime_info"]
    assert spy["calls"] == [("get_runtime_info", {"detail": "all"})]


# ── 原生通路（NATIVE_TOOLS_VERIFIED=True）：prior 组装与白名单同样生效 ──

def test_native_loop_assembles_tool_messages(monkeypatch, spy):
    monkeypatch.setattr(executor, "NATIVE_TOOLS_VERIFIED", True)
    seq = [
        {"content": None, "error": None, "tool_calls": [
            {"id": "c1", "name": "get_runtime_info", "arguments": "{}"}]},
        {"content": "已连 X 模型", "tool_calls": [], "error": None},
    ]
    priors: list = []

    def fake_native(system, user, defs, history, prior):
        priors.append(list(prior))
        return seq[len(priors) - 1]
    monkeypatch.setattr(executor, "_call_native", fake_native)
    res = executor.run("你连了哪个大模型？")
    assert res["answer"] == "已连 X 模型"
    assert len(priors[1]) == 2
    asst, tool_msg = priors[1]
    assert asst["role"] == "assistant"
    assert asst["tool_calls"][0]["function"]["name"] == "get_runtime_info"
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "c1"
    assert json.loads(tool_msg["content"])["ok"] is True
