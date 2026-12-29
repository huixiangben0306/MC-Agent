"""LLM 适配层测试：mock HTTP 响应，验证解析、回退、数值不变。"""
from __future__ import annotations

import json
import os
from unittest.mock import patch, MagicMock

from ui import llm_adapter


# ── mock HTTP 响应 ──

def _mock_response(content: str):
    """构造 mock requests.post 响应。"""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "choices": [{"message": {"content": content}}]
    }
    resp.raise_for_status = MagicMock()
    return resp


def test_parse_command_valid_json():
    """LLM 返回合法 JSON → 正确解析。"""
    llm_reply = json.dumps({
        "action": "calculate",
        "params": {},
        "reply": "好的，我来算一下物料需求。"
    })
    with patch("ui.llm_adapter._call_llm", return_value=llm_reply):
        result = llm_adapter.parse_command("帮我算一下物料需求")
    assert result["action"] == "calculate"
    assert "物料需求" in result["reply"]


def test_parse_command_from_markdown_code_block():
    """LLM 返回 markdown 代码块包裹的 JSON → 正确提取。"""
    llm_reply = '```json\n{"action": "shortage", "params": {}, "reply": "查看缺料"}\n```'
    with patch("ui.llm_adapter._call_llm", return_value=llm_reply):
        result = llm_adapter.parse_command("哪些物料缺料")
    assert result["action"] == "shortage"


def test_parse_command_invalid_json_fallback_help():
    """LLM 返回非 JSON → 回退 help。"""
    with patch("ui.llm_adapter._call_llm", return_value="这不是JSON"):
        result = llm_adapter.parse_command("随便说点什么")
    assert result["action"] == "help"


def test_parse_command_no_api_key_fallback_help():
    """API Key 缺失 → 回退 help，不崩溃。"""
    with patch("ui.llm_adapter._load_config", return_value={"api_key": "", "model": "X", "base_url": "..."}):
        with patch("ui.llm_adapter._call_llm", return_value=None):
            result = llm_adapter.parse_command("帮我看看")
    assert result["action"] == "help"
    assert "未配置" in result["reply"] or "关键词" in result["reply"]


def test_parse_command_network_failure_fallback_help():
    """网络超时 → 回退 help，不崩溃。"""
    with patch("ui.llm_adapter._call_llm", return_value=None):
        result = llm_adapter.parse_command("帮我看看哪些物料赶不上出货")
    assert result["action"] == "help"


def test_interpret_result_preserves_numbers():
    """interpret_result 不修改数值——传入含数字的摘要，返回文字里数字一致。"""
    summary = "订单 30 个，物料 55 种，缺料 8 项，采购建议 16 项。"
    llm_reply = "本次计算覆盖 30 个订单、55 种物料，其中 8 项缺料，建议采购 16 项。"
    with patch("ui.llm_adapter._call_llm", return_value=llm_reply):
        result = llm_adapter.interpret_result(summary)
    # 数字应与摘要一致
    assert "30" in result
    assert "55" in result
    assert "8" in result
    assert "16" in result


def test_interpret_result_failure_returns_original():
    """interpret_result 失败时原样返回摘要。"""
    summary = "订单 30 个，缺料 8 项。"
    with patch("ui.llm_adapter._call_llm", return_value=None):
        result = llm_adapter.interpret_result(summary)
    assert result == summary


def test_parse_command_trace_with_material_id():
    """LLM 解析 trace 动作并提取 material_id。"""
    llm_reply = json.dumps({
        "action": "trace",
        "params": {"material_id": "EL-4202"},
        "reply": "追溯 EL-4202 的消耗来源"
    })
    with patch("ui.llm_adapter._call_llm", return_value=llm_reply):
        result = llm_adapter.parse_command("看看 EL-4202 被哪些订单消耗")
    assert result["action"] == "trace"
    assert result["params"]["material_id"] == "EL-4202"


def test_config_load_from_file(tmp_path):
    """从 llm_config.json 读取配置。"""
    cfg_path = tmp_path / "llm_config.json"
    cfg_path.write_text(json.dumps({"api_key": "sk-test", "model": "Xing4.1-Preview"}), encoding="utf-8")
    with patch("ui.llm_adapter._CONFIG_PATH", str(cfg_path)):
        cfg = llm_adapter._load_config()
    assert cfg["api_key"] == "sk-test"
    assert cfg["model"] == "Xing4.1-Preview"


def test_config_env_fallback(monkeypatch):
    """文件无 API Key → 回退环境变量。"""
    monkeypatch.setenv("MC_LLM_API_KEY", "sk-env-key")
    with patch("ui.llm_adapter._CONFIG_PATH", "/nonexistent/path.json"):
        cfg = llm_adapter._load_config()
    assert cfg["api_key"] == "sk-env-key"


def test_parse_command_word_report():
    """用户要求出 Word 报告 → action=word_report。"""
    llm_reply = json.dumps({
        "action": "word_report",
        "params": {"topic": "moq_negotiation"},
        "reply": "好的，我来生成 MOQ/结余交涉 Word 报告。"
    })
    with patch("ui.llm_adapter._call_llm", return_value=llm_reply):
        result = llm_adapter.parse_command("哪些材料起订量离谱？出word报告给我")
    assert result["action"] == "word_report"
    assert result["params"].get("topic") == "moq_negotiation"
