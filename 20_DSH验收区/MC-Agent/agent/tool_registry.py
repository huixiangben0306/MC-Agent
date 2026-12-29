"""工具注册表：加载并校验 rules/tools.json，提供白名单查询与 OpenAI tools 定义。

阶段 1 约束（负责人裁定）：
  - 只允许 read_only 权限的工具注册；
  - 业务动作（calculate/shortage/purchase/trace/word_report）不注册、不工具化；
  - 不新增依赖：校验用手写三档（type/required/enum），此处仅做注册项结构校验。
"""
from __future__ import annotations

import json
import os
from typing import Optional

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_PATH = os.path.join(_ROOT, "rules", "tools.json")

REQUIRED_FIELDS = ("name", "description", "permission", "timeout_s",
                   "input_schema", "output_schema", "error_codes")
ALLOWED_PERMISSIONS = ("read_only",)  # 阶段 1 只读元工具


class ToolRegistryError(RuntimeError):
    """注册表加载/校验失败。"""


def _validate(entry: dict, idx: int) -> None:
    if not isinstance(entry, dict):
        raise ToolRegistryError(f"tools.json 第 {idx} 项不是对象")
    for f in REQUIRED_FIELDS:
        if f not in entry:
            raise ToolRegistryError(f"工具「{entry.get('name', idx)}」缺必填字段：{f}")
    if entry["permission"] not in ALLOWED_PERMISSIONS:
        raise ToolRegistryError(
            f"工具「{entry['name']}」权限级别 {entry['permission']!r} 不被阶段 1 允许（仅 read_only）")
    if not isinstance(entry["timeout_s"], (int, float)) or entry["timeout_s"] <= 0:
        raise ToolRegistryError(f"工具「{entry['name']}」timeout_s 必须为正数")
    for schema_key in ("input_schema", "output_schema"):
        if not isinstance(entry[schema_key], dict) or entry[schema_key].get("type") != "object":
            raise ToolRegistryError(f"工具「{entry['name']}」{schema_key} 必须是 type=object 的 Schema")
    if not isinstance(entry["error_codes"], dict) or not entry["error_codes"]:
        raise ToolRegistryError(f"工具「{entry['name']}」error_codes 必须是非空对象")


def load_registry(path: Optional[str] = None) -> dict[str, dict]:
    """加载 tools.json → {name: 注册项}。校验失败抛 ToolRegistryError。"""
    p = path or TOOLS_PATH
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ToolRegistryError(f"无法加载工具注册表 {p}：{e}") from e
    tools = data.get("tools")
    if not isinstance(tools, list) or not tools:
        raise ToolRegistryError("tools.json 缺 tools 数组或为空")
    reg: dict[str, dict] = {}
    for i, entry in enumerate(tools):
        _validate(entry, i)
        name = str(entry["name"]).strip()
        if name in reg:
            raise ToolRegistryError(f"工具名重复：{name}")
        reg[name] = entry
    return reg


_cache: Optional[dict[str, dict]] = None


def get_registry() -> dict[str, dict]:
    """默认注册表（进程内缓存）。"""
    global _cache
    if _cache is None:
        _cache = load_registry()
    return _cache


def lookup(name: str, reg: Optional[dict[str, dict]] = None) -> Optional[dict]:
    """白名单查询：未注册的工具名返回 None（DSH 用例 B5）。"""
    return (reg if reg is not None else get_registry()).get(str(name or "").strip())


def get_tool_defs(reg: Optional[dict[str, dict]] = None) -> list[dict]:
    """生成 OpenAI 兼容 tools 数组，喂给模型。"""
    r = reg if reg is not None else get_registry()
    return [{
        "type": "function",
        "function": {
            "name": e["name"],
            "description": e["description"],
            "parameters": e["input_schema"],
        },
    } for e in r.values()]
