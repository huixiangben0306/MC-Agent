"""工具注册表测试：三件只读元工具齐全、结构完整、白名单拒绝未注册名（DSH B5）。"""
from __future__ import annotations

import json

import pytest

from agent import tool_registry as tr

PHASE1_TOOLS = ("get_runtime_info", "search_knowledge_base", "get_conversation_context")


def test_three_readonly_tools_registered():
    reg = tr.load_registry()
    assert set(reg) == set(PHASE1_TOOLS)
    for e in reg.values():
        assert e["permission"] == "read_only"
        assert e["timeout_s"] == 10  # 负责人裁定的单工具超时
        assert e["description"] and e["error_codes"]


def test_business_actions_not_registered():
    """阶段 1 裁定：五个业务动作不工具化，不得出现在注册表。"""
    reg = tr.load_registry()
    for name in ("calculate", "shortage", "purchase", "trace", "word_report",
                 "calculate_mrp", "import_orders"):
        assert tr.lookup(name, reg) is None


def test_lookup_unknown_returns_none():
    """DSH B5：白名单外工具名 → None，不崩溃、不反射执行。"""
    reg = tr.load_registry()
    assert tr.lookup("drop_database", reg) is None
    assert tr.lookup("", reg) is None
    assert tr.lookup("get_runtime_info ", reg) is not None  # 首尾空白容错


def test_tool_defs_openai_shape():
    defs = tr.get_tool_defs()
    assert len(defs) == 3
    for d in defs:
        assert d["type"] == "function"
        fn = d["function"]
        assert fn["name"] in PHASE1_TOOLS
        assert fn["description"]
        assert fn["parameters"]["type"] == "object"


def test_invalid_entries_rejected(tmp_path):
    """缺字段 / 非 read_only 权限 / timeout 非法 → 加载即报错。"""
    base = {
        "name": "x", "description": "d", "permission": "read_only",
        "timeout_s": 10, "input_schema": {"type": "object"},
        "output_schema": {"type": "object"}, "error_codes": {"E_X": "x"},
    }
    def _write(tools):
        p = tmp_path / "tools.json"
        p.write_text(json.dumps({"tools": tools}, ensure_ascii=False), encoding="utf-8")
        return str(p)

    bad = dict(base)
    del bad["error_codes"]
    with pytest.raises(tr.ToolRegistryError, match="error_codes"):
        tr.load_registry(_write([bad]))

    write_perm = dict(base, permission="write")
    with pytest.raises(tr.ToolRegistryError, match="read_only"):
        tr.load_registry(_write([write_perm]))

    dup = [dict(base), dict(base)]
    with pytest.raises(tr.ToolRegistryError, match="重复"):
        tr.load_registry(_write(dup))


def test_missing_file_raises(tmp_path):
    with pytest.raises(tr.ToolRegistryError):
        tr.load_registry(str(tmp_path / "nope.json"))
