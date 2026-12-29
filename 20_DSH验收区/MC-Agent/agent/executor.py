"""工具执行器（v0.8.0 阶段 1）：模型 → 白名单校验 → Schema 校验 → 只读执行 → 回给模型。

负责人裁定的硬约束（2026-12-25）：
  - 预算：最大执行步数 4、单工具超时 10s、单轮总时长 30s、单轮工具调用 <6 次；
  - 协议：Xing4.1 原生 tools 探测暂不可用（基线机未配 Key）→ 默认提示词降级通路；
    原生通路代码就绪，NATIVE_TOOLS_VERIFIED 置 True 即切换（待补探测+DSH 复核）；
  - 红线：只读三件元工具；不碰计算引擎；不回显 Key；校验失败禁止半执行。
"""
from __future__ import annotations

import json
import time
from typing import Callable, Optional

from agent import audit, tool_registry
from ui import llm_adapter

# ── 预算常量（裁定值，阶段 1 验收后按真实调用数据再调） ──
MAX_STEPS = 4
TOOL_TIMEOUT_S = 10
TOTAL_TIMEOUT_S = 30
MAX_TOOL_CALLS = 5  # 单轮工具调用 <6 次

# 原生 tools 协议是否已实测可用（放行单表 7.2 第 4 项）。False=提示词降级通路。
NATIVE_TOOLS_VERIFIED = False


# ── 三件只读元工具的实现 ──

def _tool_get_runtime_info(args: dict, ctx: dict) -> dict:
    from ui import chat_assistant, kb_adapter
    cfg = llm_adapter._load_config()
    kb_cfg = kb_adapter.load_config()
    hc = kb_adapter.health_check(kb_cfg)
    if not kb_cfg.get("api_key"):
        kb_status = "unconfigured"
    elif hc.get("connected"):
        kb_status = "online"
    else:
        kb_status = "offline"
    return {
        "model": str(cfg.get("model") or ""),
        "base_url": str(cfg.get("base_url") or ""),
        "llm_key_configured": bool(cfg.get("api_key")),  # 只报有无，绝不回显
        "kb_status": kb_status,
        "kb_base_url": str(kb_cfg.get("base_url") or ""),
        "version": chat_assistant.VERSION,
    }


def _tool_search_knowledge_base(args: dict, ctx: dict) -> dict:
    from ui import kb_adapter
    query = str(args.get("query") or "").strip()
    top_k = min(int(args.get("top_k") or 5), 10)
    hc = kb_adapter.health_check()
    if hc.get("connected"):
        hits = kb_adapter.retrieve(query, top_k=top_k)
        return {"source": "weknora" if hits else "none", "hits": hits}
    # WeKnora 不可达 → 只读 FTS5 兜底（DSH B7 口径），仍空则如实 none
    hits = kb_adapter.retrieve_local_sqlite(query, top_k=top_k)
    return {"source": "fts5" if hits else "none", "hits": hits}


def _tool_get_conversation_context(args: dict, ctx: dict) -> dict:
    turns = min(int(args.get("turns") or 6), 10)
    history = ctx.get("history") or []
    return {
        "history": history[-turns:],
        "last_result_summary": ctx.get("result_summary") or "尚未计算",
    }


HANDLERS: dict[str, Callable[[dict, dict], dict]] = {
    "get_runtime_info": _tool_get_runtime_info,
    "search_knowledge_base": _tool_search_knowledge_base,
    "get_conversation_context": _tool_get_conversation_context,
}


# ── 手写三档 Schema 校验（type/required/enum；已知限制：非标准 JSON Schema 全语义） ──

def validate_args(schema: dict, args: object) -> tuple[bool, str]:
    if not isinstance(args, dict):
        return False, "arguments 顶层必须是 JSON 对象"
    props = schema.get("properties") or {}
    for key in schema.get("required") or []:
        v = args.get(key)
        if v is None or (isinstance(v, str) and not v.strip()):
            return False, f"缺必填参数：{key}"
    for key, val in args.items():
        spec = props.get(key)
        if spec is None:
            continue  # 未声明的额外字段：忽略不报错（宽松档）
        t = spec.get("type")
        if t == "string" and not isinstance(val, str):
            return False, f"参数 {key} 应为 string"
        if t == "integer" and (isinstance(val, bool) or not isinstance(val, int)):
            return False, f"参数 {key} 应为 integer"
        if "enum" in spec and val not in spec["enum"]:
            return False, f"参数 {key} 取值应属于 {spec['enum']}"
    return True, ""


# ── 单工具执行（白名单 → 解析 → 校验 → 执行 → 审计），永不抛裸异常 ──

def execute_tool(name: str, arguments: str, reg: dict, ctx: dict) -> dict:
    entry = tool_registry.lookup(name, reg)
    if entry is None or name not in HANDLERS:
        audit.log_call(name, status="rejected", error_code="E_UNKNOWN_TOOL")
        return {"ok": False, "error_code": "E_UNKNOWN_TOOL",
                "message": "未知工具，不在白名单内"}
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
    except (json.JSONDecodeError, TypeError):
        audit.log_call(name, status="error", error_code="E_BAD_ARGS")
        return {"ok": False, "error_code": "E_BAD_ARGS",
                "message": "arguments 不是合法 JSON"}
    ok, msg = validate_args(entry["input_schema"], args)
    if not ok:
        audit.log_call(name, args if isinstance(args, dict) else None,
                       status="error", error_code="E_SCHEMA")
        return {"ok": False, "error_code": "E_SCHEMA", "message": msg}
    t0 = time.monotonic()
    try:
        result = HANDLERS[name](args, ctx)
    except Exception as e:  # noqa: BLE001
        dur = int((time.monotonic() - t0) * 1000)
        audit.log_call(name, args, status="error", error_code="E_INTERNAL",
                       duration_ms=dur)
        return {"ok": False, "error_code": "E_INTERNAL",
                "message": f"工具执行异常：{type(e).__name__}"}
    dur = int((time.monotonic() - t0) * 1000)
    if dur > entry["timeout_s"] * 1000:
        audit.log_call(name, args, status="timeout", error_code="E_TIMEOUT",
                       duration_ms=dur)
        return {"ok": False, "error_code": "E_TIMEOUT",
                "message": f"工具超时（>{entry['timeout_s']}s）"}
    audit.log_call(name, args, status="ok", duration_ms=dur)
    return {"ok": True, "result": result}


# ── 两条协议通路（测试以 monkeypatch 替换） ──

_NATIVE_SYSTEM = (
    "你是 MC 物料需求计算智能体的对话助手。请按需调用 tools 中的只读工具获取真实信息；"
    "回答自身配置/模型/知识库状态前必须先调用工具，严禁猜测；不得编造数值。"
)


def _call_native(system: str, user: str, defs: list, history, prior) -> dict:
    return llm_adapter.call_with_tools(system, user, defs, history=history,
                                       timeout=TOOL_TIMEOUT_S,
                                       prior_messages=prior)


_FALLBACK_CONTRACT = (
    "你可以调用以下只读工具获取真实信息（每次最多一个）。需要工具时只输出 JSON："
    '{"tool": "<工具名>", "arguments": {...}}；'
    '不需要工具或已拿到工具结果时只输出 JSON：{"answer": "<给用户的回答>"}。\n'
    "铁律：关于自身配置/模型/知识库状态的回答必须来自工具实测结果，严禁猜测；"
    "不得编造数值；不得请求任何写操作或计算类工具。\n可用工具："
)


def _call_prompt(system: str, user: str, defs: list, history) -> dict:
    raw = llm_adapter._call_llm(system, user, timeout=TOOL_TIMEOUT_S,
                                history=history)
    if raw is None:
        return {"error": {"code": "E_LLM_UNAVAILABLE", "message": "大模型不可用"}}
    text = raw.strip()
    parsed = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        import re
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
            except json.JSONDecodeError:
                parsed = None
    if isinstance(parsed, dict) and ("tool" in parsed or "answer" in parsed):
        return {"parsed": parsed}
    return {"parsed": {"answer": text}}


def _tool_defs_brief(defs: list) -> str:
    return json.dumps(
        [{"name": d["function"]["name"],
          "description": d["function"]["description"][:120],
          "arguments": d["function"]["parameters"]} for d in defs],
        ensure_ascii=False)


# ── 主入口 ──

def run(user_text: str, history: Optional[list[dict]] = None,
        result_summary: Optional[str] = None) -> dict:
    """对话分支执行器。返回 {answer, tool_trace, degraded, reason}。

    degraded=True 表示模型通路不可用/预算耗尽，调用方应回退本地 answer_chat。
    """
    reg = tool_registry.get_registry()
    defs = tool_registry.get_tool_defs(reg)
    ctx = {"history": history or [], "result_summary": result_summary}
    trace: list[str] = []
    calls = 0
    deadline = time.monotonic() + TOTAL_TIMEOUT_S

    if NATIVE_TOOLS_VERIFIED:
        system = _NATIVE_SYSTEM
        prior: list[dict] = []
        for _step in range(MAX_STEPS):
            if time.monotonic() > deadline:
                return {"answer": None, "tool_trace": trace, "degraded": True,
                        "reason": "E_BUDGET_TIMEOUT"}
            resp = _call_native(system, user_text, defs, history, prior)
            if resp.get("error"):
                return {"answer": None, "tool_trace": trace, "degraded": True,
                        "reason": resp["error"]["code"]}
            tcs = resp.get("tool_calls") or []
            if not tcs:
                return {"answer": str(resp.get("content") or "").strip() or None,
                        "tool_trace": trace, "degraded": False, "reason": None}
            prior.append({"role": "assistant", "content": resp.get("content"),
                          "tool_calls": [
                              {"id": tc["id"] or f"call_{i}", "type": "function",
                               "function": {"name": tc["name"],
                                            "arguments": tc["arguments"]}}
                              for i, tc in enumerate(tcs)]})
            for tc in tcs:
                if calls >= MAX_TOOL_CALLS:
                    return {"answer": None, "tool_trace": trace,
                            "degraded": True, "reason": "E_BUDGET_CALLS"}
                calls += 1
                out = execute_tool(tc["name"], tc["arguments"], reg, ctx)
                trace.append(tc["name"])
                prior.append({"role": "tool",
                              "tool_call_id": tc["id"] or f"call_{calls - 1}",
                              "content": json.dumps(out, ensure_ascii=False)})
        return {"answer": None, "tool_trace": trace, "degraded": True,
                "reason": "E_BUDGET_STEPS"}

    # 提示词降级通路（默认，负责人裁定 ⑥）
    system = _FALLBACK_CONTRACT + _tool_defs_brief(defs)
    transcript = ""
    for _step in range(MAX_STEPS):
        if time.monotonic() > deadline:
            return {"answer": None, "tool_trace": trace, "degraded": True,
                    "reason": "E_BUDGET_TIMEOUT"}
        resp = _call_prompt(system, user_text + (("\n\n" + transcript)
                                                 if transcript else ""),
                            defs, history)
        if resp.get("error"):
            return {"answer": None, "tool_trace": trace, "degraded": True,
                    "reason": resp["error"]["code"]}
        parsed = resp.get("parsed") or {}
        if "answer" in parsed:
            ans = str(parsed.get("answer") or "").strip()
            return {"answer": ans or None, "tool_trace": trace,
                    "degraded": not bool(ans), "reason": None if ans else "E_EMPTY"}
        name = str(parsed.get("tool") or "")
        if calls >= MAX_TOOL_CALLS:
            return {"answer": None, "tool_trace": trace, "degraded": True,
                    "reason": "E_BUDGET_CALLS"}
        calls += 1
        args = parsed.get("arguments")
        out = execute_tool(name,
                           args if isinstance(args, str)
                           else json.dumps(args if isinstance(args, (dict, list))
                                           else {}, ensure_ascii=False),
                           reg, ctx)
        trace.append(name or "?")
        transcript += (f"[工具 {name or '?'} 返回] "
                       + json.dumps(out, ensure_ascii=False) + "\n")
    return {"answer": None, "tool_trace": trace, "degraded": True,
            "reason": "E_BUDGET_STEPS"}
