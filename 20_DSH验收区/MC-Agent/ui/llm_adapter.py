"""LLM 指令解析层（天翼 Xing4.1）——只做理解，绝不做计算。

分层铁律：
  LLM 层：自然语言 → 结构化 JSON {action, params, reply}
  本地引擎：结构化指令 → 确定性计算结果
  LLM 层（可选）：计算结果摘要 → 人话解读

禁止：LLM 参与任何数量计算、修改任何数值、编造业务规则。
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

import requests

_CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), "..", "rules", "llm_config.json"
)

_SYSTEM_PARSE = (
    "你是物料需求计算智能体的指令解析器。你的唯一职责：把用户的自然语言解析为"
    "结构化指令 JSON。你绝对不能做任何数量计算、不能编造任何数值、不能猜测业务规则。"
    '只输出 JSON，格式：{"action": "calculate|shortage|purchase|trace|word_report|chat|help", '
    '"params": {"material_id": "可选", "date_hint": "可选", "topic": "可选"}, '
    '"reply": "给用户的一句话确认"}。'
    "业务计算指令（calculate 计算/算需求、shortage 缺料/预警、purchase 采购/申购、"
    "trace 追溯物料来源、word_report 出Word/交涉报告/起订量或最小送货量离谱/库存太大/需与供应商交涉）"
    "按对应动作输出。"
    "其余一切对话意图（问今天几号、你是谁、连接哪个大模型、能做什么、口径解释、长期记忆、"
    "基于结果的解读、寒暄与开放提问）一律 action 填 chat，reply 一句话说明将如何回答；"
    "严禁因不属于计算指令而填 help 或拒答。"
    "只有完全无法识别且无对话意义时才填 help。"
)

_SYSTEM_INTERPRET = (
    "你是 MC 物料需求智能体的结果解读器。把引擎计算结果摘要用人话讲给用户。"
    "不要修改任何数值，不要编造。只做语言转换。"
)


def _load_config() -> dict:
    """读 rules/llm_config.json，回退环境变量。"""
    cfg = {
        "api_key": "",
        "model": "Xing4.1-Preview",
        "base_url": "https://api-maas.teleai.com.cn/v1",
    }
    if os.path.exists(_CONFIG_PATH):
        try:
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except (OSError, json.JSONDecodeError):
            pass
    if not cfg.get("api_key"):
        cfg["api_key"] = os.environ.get("MC_LLM_API_KEY", "")
    return cfg


def _call_llm(system_prompt: str, user_message: str, timeout: int = 15,
              history: Optional[list[dict]] = None) -> Optional[str]:
    """调天翼 MaaS OpenAI 兼容接口，返回 assistant message 或 None（失败）。

    history 为最近对话轮次列表 [{"q": 用户问, "a": 助手答}]，用于多轮连贯对话。
    """
    cfg = _load_config()
    if not cfg.get("api_key"):
        return None
    url = cfg.get("base_url", "https://api-maas.teleai.com.cn/v1") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    messages = [{"role": "system", "content": system_prompt}]
    for turn in (history or [])[-6:]:
        q = str(turn.get("q") or "").strip()
        a = str(turn.get("a") or "").strip()
        if q:
            messages.append({"role": "user", "content": q[:400]})
        if a:
            messages.append({"role": "assistant", "content": a[:600]})
    messages.append({"role": "user", "content": user_message})
    payload = {
        "model": cfg.get("model", "Xing4.1-Preview"),
        "messages": messages,
        "temperature": 0.2 if history else 0.1,
    }
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]
    except Exception:  # noqa: BLE001
        return None


def _parse_json_response(text: str) -> dict:
    """从 LLM 回复中提取 JSON，失败返回 help。"""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass
        return {"action": "help", "params": {}, "reply": "没听懂，请换个说法"}


def parse_command(user_text: str) -> dict:
    """解析用户自然语言 → {action, params, reply}。

    LLM 未配置或调用失败时返回 help（调用方应回退关键词匹配）。
    """
    raw = _call_llm(_SYSTEM_PARSE, user_text)
    if raw is None:
        return {
            "action": "help",
            "params": {},
            "reply": "未配置大模型或调用失败，请用关键词指令（计算/缺料/采购/追溯）",
        }
    return _parse_json_response(raw)


def interpret_result(engine_summary: str) -> str:
    """把引擎结果摘要用人话复述给用户。失败时原样返回摘要。"""
    raw = _call_llm(_SYSTEM_INTERPRET, engine_summary)
    if raw is None:
        return engine_summary
    return raw.strip()


# ── v0.8.0 阶段 1：工具调用通道（新增，不动上方既有路径） ──


def _normalize_tool_calls(raw_calls: list) -> list[dict]:
    """归一化模型返回的 tool_calls 数组。

    每项 → {"id": str, "name": str, "arguments": str}。
    arguments 归一化规则（DSH 用例 B1/B2/B3）：
      dict / list → json.dumps 转字符串；
      str → 原样保留；None/缺失 → "{}"；
      其他类型 → 原样透传，由执行器 json.loads 失败后回结构化错误。
    """
    out = []
    for tc in raw_calls or []:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
        name = str(fn.get("name") or "").strip()
        args = fn.get("arguments")
        if isinstance(args, (dict, list)):
            args = json.dumps(args, ensure_ascii=False)
        elif args is None:
            args = "{}"
        out.append({"id": str(tc.get("id") or ""), "name": name, "arguments": args})
    return out


def call_with_tools(system_prompt: str, user_message: str, tools: list[dict],
                    history: Optional[list[dict]] = None,
                    timeout: int = 15,
                    prior_messages: Optional[list[dict]] = None) -> dict:
    """带 tools 字段的模型调用：payload 增 tools，解析 choices[0].message.tool_calls。

    prior_messages：多轮工具循环时，前序 assistant(tool_calls)/tool(result) 消息，
    插在历史与本轮 user 消息之间（OpenAI 兼容语义）。

    返回 {"content": str|None, "tool_calls": [...], "error": None|{"code","message"}}。
    错误码：E_LLM_NOT_CONFIGURED / E_LLM_UNAVAILABLE / E_LLM_BAD_RESPONSE。
    任何情况下不回显 API Key。
    """
    cfg = _load_config()
    if not cfg.get("api_key"):
        return {"content": None, "tool_calls": [],
                "error": {"code": "E_LLM_NOT_CONFIGURED",
                          "message": "未配置大模型 Key"}}
    url = cfg.get("base_url", "https://api-maas.teleai.com.cn/v1") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    messages = [{"role": "system", "content": system_prompt}]
    for turn in (history or [])[-6:]:
        q = str(turn.get("q") or "").strip()
        a = str(turn.get("a") or "").strip()
        if q:
            messages.append({"role": "user", "content": q[:400]})
        if a:
            messages.append({"role": "assistant", "content": a[:600]})
    messages.extend(prior_messages or [])
    messages.append({"role": "user", "content": user_message})
    payload = {
        "model": cfg.get("model", "Xing4.1-Preview"),
        "messages": messages,
        "temperature": 0.2,
        "tools": tools,
        "tool_choice": "auto",
    }
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        msg = data["choices"][0]["message"]
    except Exception:  # noqa: BLE001
        return {"content": None, "tool_calls": [],
                "error": {"code": "E_LLM_UNAVAILABLE",
                          "message": "大模型调用失败（网络/服务异常）"}}
    if not isinstance(msg, dict):
        return {"content": None, "tool_calls": [],
                "error": {"code": "E_LLM_BAD_RESPONSE",
                          "message": "模型响应结构异常"}}
    return {
        "content": msg.get("content"),
        "tool_calls": _normalize_tool_calls(msg.get("tool_calls") or []),
        "error": None,
    }
