"""v0.8.0 工具调用通道测试：payload 含 tools、tool_calls 解析、arguments 归一化。

对应 DSH 阶段 0 用例 B1（arguments=dict）/ B2（arguments=JSON 字符串）/
B3（arguments=list·None·缺字段）/ B6（失败不崩溃、不回显 Key）。
"""
from __future__ import annotations

import json
from unittest.mock import patch, MagicMock

from ui import llm_adapter

_TOOLS = [{"type": "function", "function": {
    "name": "get_runtime_info", "description": "d", "parameters": {}}}
]
_CFG = {"api_key": "sk-fake-secret", "model": "Xing4.1-Preview",
        "base_url": "https://example.invalid/v1"}


def _mock_msg_response(message: dict, captured: dict | None = None):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"choices": [{"message": message}]}
    resp.raise_for_status = MagicMock()

    def _post(url, json=None, headers=None, timeout=None):  # noqa: A002
        if captured is not None:
            captured["payload"] = json
            captured["headers"] = headers
        return resp

    return _post


def _call(message, captured=None):
    with patch("ui.llm_adapter._load_config", return_value=dict(_CFG)):
        with patch("ui.llm_adapter.requests.post",
                   side_effect=_mock_msg_response(message, captured)):
            return llm_adapter.call_with_tools("sys", "user", _TOOLS)


# ── 请求侧 ──

def test_payload_contains_tools_field():
    """动作①核心：请求 payload 必须带 tools 字段。"""
    captured: dict = {}
    _call({"content": "hi"}, captured)
    payload = captured["payload"]
    assert payload["tools"] == _TOOLS
    assert payload["tool_choice"] == "auto"


def test_prior_messages_inserted_before_user():
    """多轮工具循环：prior_messages（assistant/tool）插在历史与本轮 user 之间。"""
    captured: dict = {}
    prior = [{"role": "assistant", "content": None, "tool_calls": [{}]},
             {"role": "tool", "tool_call_id": "c1", "content": "{}"}]
    with patch("ui.llm_adapter._load_config", return_value=dict(_CFG)):
        with patch("ui.llm_adapter.requests.post",
                   side_effect=_mock_msg_response({"content": "done"}, captured)):
            llm_adapter.call_with_tools("sys", "user", _TOOLS,
                                        prior_messages=prior)
    msgs = captured["payload"]["messages"]
    assert msgs[-1] == {"role": "user", "content": "user"}
    assert msgs[1]["role"] == "assistant" and msgs[2]["role"] == "tool"


# ── B1/B2：arguments 归一化 ──

def test_arguments_dict_normalized_to_string():
    """B1：arguments 为 dict（原生）→ json.dumps 转字符串，内容等价。"""
    res = _call({"content": None, "tool_calls": [
        {"id": "c1", "function": {"name": "get_runtime_info",
                                  "arguments": {"detail": "all"}}}]})
    assert res["error"] is None
    assert res["tool_calls"][0]["arguments"] == json.dumps(
        {"detail": "all"}, ensure_ascii=False)
    # 转回 dict 与原值一致（B1 与 B2 结果一致判据）
    assert json.loads(res["tool_calls"][0]["arguments"]) == {"detail": "all"}


def test_arguments_string_passthrough():
    """B2：arguments 为 JSON 字符串 → 原样保留。"""
    s = json.dumps({"detail": "model"})
    res = _call({"content": None, "tool_calls": [
        {"id": "c1", "function": {"name": "get_runtime_info", "arguments": s}}]})
    assert res["tool_calls"][0]["arguments"] == s


def test_arguments_list_and_missing():
    """B3 上游：arguments 为 list → 转字符串；None/缺字段 → "{}"。"""
    res = _call({"content": None, "tool_calls": [
        {"id": "a", "function": {"name": "t1", "arguments": [1, 2]}},
        {"id": "b", "function": {"name": "t2", "arguments": None}},
        {"id": "c", "function": {"name": "t3"}}]})
    calls = {c["id"]: c for c in res["tool_calls"]}
    assert calls["a"]["arguments"] == "[1, 2]"
    assert calls["b"]["arguments"] == "{}"
    assert calls["c"]["arguments"] == "{}"


def test_plain_function_shape_supported():
    """兼容扁平结构 {name, arguments}（无 function 包裹）。"""
    res = _call({"content": None, "tool_calls": [
        {"id": "x", "name": "t", "arguments": {"k": 1}}]})
    assert res["tool_calls"][0]["name"] == "t"
    assert json.loads(res["tool_calls"][0]["arguments"]) == {"k": 1}


# ── 纯文本回答 ──

def test_plain_content_no_tool_calls():
    res = _call({"content": "你好"})
    assert res["content"] == "你好"
    assert res["tool_calls"] == []
    assert res["error"] is None


# ── B6：失败路径结构化、不崩溃、不回显 Key ──

def test_no_api_key_structured_error():
    with patch("ui.llm_adapter._load_config", return_value={"api_key": ""}):
        res = llm_adapter.call_with_tools("sys", "user", _TOOLS)
    assert res["error"]["code"] == "E_LLM_NOT_CONFIGURED"
    assert res["tool_calls"] == []


def test_network_failure_no_key_leak():
    def _boom(*a, **k):
        raise RuntimeError("connect failed (token=sk-fake-secret)")
    with patch("ui.llm_adapter._load_config", return_value=dict(_CFG)):
        with patch("ui.llm_adapter.requests.post", side_effect=_boom):
            res = llm_adapter.call_with_tools("sys", "user", _TOOLS)
    assert res["error"]["code"] == "E_LLM_UNAVAILABLE"
    assert "sk-fake-secret" not in json.dumps(res, ensure_ascii=False)


def test_bad_response_structure():
    """响应缺 choices → E_LLM_BAD_RESPONSE 或 E_LLM_UNAVAILABLE，不抛裸异常。"""
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {"unexpected": True}
    with patch("ui.llm_adapter._load_config", return_value=dict(_CFG)):
        with patch("ui.llm_adapter.requests.post", return_value=resp):
            res = llm_adapter.call_with_tools("sys", "user", _TOOLS)
    assert res["error"]["code"] in ("E_LLM_BAD_RESPONSE", "E_LLM_UNAVAILABLE")
