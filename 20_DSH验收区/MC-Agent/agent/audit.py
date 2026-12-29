"""工具调用审计日志：追加式 JSONL 写 Logs/tool_audit.jsonl。

约束（负责人裁定）：Logs/ 已 gitignore、不随安装包分发；本阶段不做界面查看入口
（归 v0.9.0）。脱敏：只记参数摘要（截断），绝不落 API Key；写失败不阻断主流程。
"""
from __future__ import annotations

import json
import os
import time
from typing import Optional

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(_ROOT, "Logs", "tool_audit.jsonl")

_MAX_ARGS_LEN = 120


def _digest(args: Optional[dict]) -> str:
    """参数摘要：JSON 序列化后截断。工具入参本身不含凭据（query/turns 等）。"""
    if args is None:
        return ""
    try:
        s = json.dumps(args, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        s = str(args)
    return s[:_MAX_ARGS_LEN]


def log_call(tool: str, args: Optional[dict] = None, status: str = "ok",
             error_code: Optional[str] = None, duration_ms: int = 0) -> None:
    """落一条审计。任何 IO 异常静默吞掉——审计不得影响对话主流程。"""
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tool": str(tool),
        "args_digest": _digest(args),
        "status": status,
        "error_code": error_code,
        "duration_ms": int(duration_ms),
    }
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except (OSError, ValueError):
        # 含非法路径等一切 IO 失败均静默——审计不得影响对话主流程
        pass
