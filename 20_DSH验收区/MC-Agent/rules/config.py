"""业务规则参数配置（参数化进 rules/，改参数不改 core 源码）。

规则优先级：物料主数据（core.Material）> 全局默认（本文件）。
只有改变计算方法才允许改 core/ 源码。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict

# 全局默认规则参数（可被 rules/rules.json 覆盖）
DEFAULT_RULES: dict = {
    "default_safety_stock": 0.0,   # 默认安全库存
    "default_lead_time_days": 7,    # 默认提前期（天）
    "default_moq": 0.0,            # 默认最小订购量（0=无下限）
    "default_mindel": 0.0,         # 默认最小送货量
    "default_mult": 1.0,           # 默认包装倍数
    "default_scrap_rate": 0.0,     # 默认损耗率
    "rounding_tolerance": 0.000001,  # 浮点比较容差
    "overdue_grace_days": 0,       # 逾期宽限天数（0=当天必须下单）
}

RULES_FILE = os.path.join(os.path.dirname(__file__), "rules.json")


@dataclass
class Rules:
    """规则参数对象。"""
    default_safety_stock: float = 0.0
    default_lead_time_days: int = 7
    default_moq: float = 0.0
    default_mindel: float = 0.0
    default_mult: float = 1.0
    default_scrap_rate: float = 0.0
    rounding_tolerance: float = 0.000001
    overdue_grace_days: int = 0


def load_rules(path: str | None = None) -> Rules:
    """加载规则参数：优先读 rules.json，缺失字段回退默认值。"""
    path = path or RULES_FILE
    data = dict(DEFAULT_RULES)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data.update(json.load(f))
        except (OSError, json.JSONDecodeError):
            pass  # 配置损坏时回退默认，不中断计算
    return Rules(
        default_safety_stock=float(data.get("default_safety_stock", 0.0)),
        default_lead_time_days=int(data.get("default_lead_time_days", 7)),
        default_moq=float(data.get("default_moq", 0.0)),
        default_mindel=float(data.get("default_mindel", 0.0)),
        default_mult=float(data.get("default_mult", 1.0)),
        default_scrap_rate=float(data.get("default_scrap_rate", 0.0)),
        rounding_tolerance=float(data.get("rounding_tolerance", 0.000001)),
        overdue_grace_days=int(data.get("overdue_grace_days", 0)),
    )


def save_rules(rules: Rules, path: str | None = None) -> None:
    """保存规则参数到 rules.json。"""
    path = path or RULES_FILE
    with open(path, "w", encoding="utf-8") as f:
        json.dump(asdict(rules), f, ensure_ascii=False, indent=2)
