"""审计日志测试：JSONL 落盘、脱敏、写失败不阻断（DSH B6 相关）。"""
from __future__ import annotations

import json

from agent import audit


def test_log_call_appends_jsonl(tmp_path, monkeypatch):
    p = tmp_path / "Logs" / "tool_audit.jsonl"
    monkeypatch.setattr(audit, "LOG_PATH", str(p))
    audit.log_call("search_knowledge_base", {"query": "提前期"}, status="ok",
                   duration_ms=12)
    audit.log_call("drop_table", None, status="rejected",
                   error_code="E_UNKNOWN_TOOL")
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    e1, e2 = (json.loads(x) for x in lines)
    assert e1["tool"] == "search_knowledge_base" and e1["status"] == "ok"
    assert "提前期" in e1["args_digest"]
    assert e2["error_code"] == "E_UNKNOWN_TOOL"
    assert all("ts" in e and "duration_ms" in e for e in (e1, e2))


def test_args_digest_truncated(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    monkeypatch.setattr(audit, "LOG_PATH", str(p))
    audit.log_call("t", {"query": "x" * 500})
    entry = json.loads(p.read_text(encoding="utf-8"))
    assert len(entry["args_digest"]) <= audit._MAX_ARGS_LEN


def test_write_failure_never_raises(monkeypatch):
    """Logs 路径不可写 → 静默吞掉，不影响对话主流程。"""
    monkeypatch.setattr(audit, "LOG_PATH", "\x00invalid\x00/path.jsonl")
    audit.log_call("t", {"a": 1})  # 不抛异常即通过
