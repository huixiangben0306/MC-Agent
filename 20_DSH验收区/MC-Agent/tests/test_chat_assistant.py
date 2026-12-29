"""对话智能与长期记忆层测试：分层铁律、确定性优先、密钥零回显、知识库隔离。"""
from __future__ import annotations

import datetime as dt
import json
from unittest.mock import patch

import pytest

from ui import chat_assistant, llm_adapter


@pytest.fixture(autouse=True)
def _no_local_kb():
    """单元测试隔离本机 WeKnora 服务，保证确定性。"""
    with patch("ui.chat_assistant.kb_adapter.retrieve", return_value=[]), \
         patch("ui.chat_assistant.kb_adapter.retrieve_local_sqlite", return_value=[]):
        yield


def test_datetime_is_local_deterministic(tmp_path):
    """问今天几号：本地时钟确定性回答，绝不调用大模型。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    fixed = dt.datetime(2026, 12, 24, 20, 5)
    assert "2026 年 12 月 24 日" in chat_assistant.datetime_answer(fixed)
    assert "星期四" in chat_assistant.datetime_answer(fixed)
    with patch("ui.chat_assistant._chat_with_llm") as mock_llm:
        reply = chat_assistant.answer_chat("今天几号？", memory=mem, use_llm=False)
    assert "年" in reply and "月" in reply and "星期" in reply
    mock_llm.assert_not_called()


def test_metadata_never_leaks_api_key(tmp_path):
    """问连接哪个大模型：只回显 model 与状态，绝不回显密钥。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    cfg = {"api_key": "sk-SECRET-SHOULD-NOT-LEAK", "model": "Xing4.1-Preview",
           "base_url": "https://api-maas.teleai.com.cn/v1"}
    with patch("ui.llm_adapter._load_config", return_value=cfg), \
         patch("ui.chat_assistant._chat_with_llm") as mock_llm:
        reply = chat_assistant.answer_chat("你连接了哪个大模型？告诉我", memory=mem)
    assert "Xing4.1-Preview" in reply
    assert "已配置 API Key" in reply
    assert "sk-SECRET-SHOULD-NOT-LEAK" not in reply
    mock_llm.assert_not_called()


def test_kb_connection_question_not_swallowed_by_metadata(tmp_path):
    """问「连接了本地 weknora 知识库吗」：实测健康检查作答，不复用元信息固定文案。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    status = {"connected": True, "kb_count": 7, "kb_names": ["K1 PMC 运营规则库"], "reason": ""}
    with patch("ui.chat_assistant.kb_adapter.health_check", return_value=status), \
         patch("ui.chat_assistant.kb_adapter.load_config", return_value={"base_url": "http://127.0.0.1:8080"}), \
         patch("ui.chat_assistant._chat_with_llm") as mock_llm:
        reply = chat_assistant.answer_chat("你连接了本地的weknora知识库吗？", memory=mem)
    assert "WeKnora Lite" in reply
    assert "7 个知识库" in reply
    assert "Xing4.1" not in reply
    mock_llm.assert_not_called()


def test_rule_text_injected_as_rag_context(tmp_path):
    """口径问句：规则文本作为 RAG 上下文注入大模型自由对话，不吞成固定抢答。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    with patch("ui.chat_assistant._chat_with_llm", return_value="简单说，MOQ 只在真正下单时适用一次。") as mock_llm:
        reply = chat_assistant.answer_chat("MOQ 和最小送货量怎么判定？", memory=mem)
    assert reply == "简单说，MOQ 只在真正下单时适用一次。"
    rule_ctx = mock_llm.call_args.args[4]
    assert "双轨" in rule_ctx and "滚存" in rule_ctx


def test_memory_add_persist_and_forget(tmp_path):
    """长期记忆：写入、跨实例持久化、查询与按关键词忘掉。"""
    path = tmp_path / "mem.json"
    m1 = chat_assistant.ChatMemory(path)
    r1 = chat_assistant.answer_chat("记住：交涉报告必须双轨并列", memory=m1)
    assert "已记住" in r1
    r2 = chat_assistant.answer_chat("我叫强哥", memory=m1)
    assert "称呼＝强哥" in r2
    m2 = chat_assistant.ChatMemory(path)
    assert "交涉报告必须双轨并列" in chat_assistant.answer_chat("你记得什么？", memory=m2)
    assert len(m2.facts) == 1
    r3 = chat_assistant.answer_chat("忘掉：双轨", memory=m2)
    assert "已忘掉 1 条" in r3
    assert len(chat_assistant.ChatMemory(path).facts) == 0


def test_result_facts_only_from_engine(tmp_path):
    """结果解读：facts 必须来自 core 引擎结果，LLM 只做语言组织。"""

    class _Summary:
        material_id = "AL-2001"
        gross_demand = 3031.0

    class _FakeResult:
        order_count = 30
        material_count = 55
        shortage_count = 8
        purchase_count = 16
        material_summary = [_Summary()]
        details = [object()] * 822

    facts = chat_assistant.result_facts(_FakeResult())
    assert "订单 30 个" in facts
    assert "物料 55 种" in facts
    assert "缺料 8 项" in facts
    assert "采购建议 16 项" in facts
    assert "计算明细 822 行" in facts
    assert "不得改写或新增任何数字" in facts

    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    with patch("ui.chat_assistant._chat_with_llm", return_value="本次覆盖 30 个订单。") as mock_llm:
        reply = chat_assistant.answer_chat("帮我解读一下这次算出来的结果", _FakeResult(), mem)
    assert reply == "本次覆盖 30 个订单。"
    assert "订单 30 个" in mock_llm.call_args.args[2]


def test_kb_context_and_history_passed_to_llm(tmp_path):
    """知识库片段与多轮历史一并传给大模型，实现连贯检索对话。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    hits = [{"title": "089_主生产计划MPS.md", "content": "MPS 编制原则",
             "kb_name": "K1 PMC 运营规则库", "score": 1.0, "source": "weknora"}]
    history = [{"q": "上一句", "a": "上一答"}]
    with patch("ui.chat_assistant.kb_adapter.retrieve", return_value=hits), \
         patch("ui.chat_assistant._chat_with_llm", return_value="按 MPS 编制原则处理。") as mock_llm:
        reply = chat_assistant.answer_chat("主生产计划怎么编制？", memory=mem, history=history)
    assert "MPS" in reply
    assert "089_主生产计划MPS.md" in mock_llm.call_args.args[3]
    assert mock_llm.call_args.args[5] == history


def test_chat_llm_failure_falls_back_without_crash(tmp_path):
    """大模型不可用时回退本地帮助，不崩溃、不编造数值。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    with patch("ui.chat_assistant._chat_with_llm", return_value=None):
        reply = chat_assistant.answer_chat("周末去哪儿玩比较合适？", memory=mem)
    assert "我还在，可以正常聊天" in reply
    assert "core 引擎" in reply


def test_parse_command_supports_chat_action():
    """意图解析层支持 chat 动作，元信息问句不再落回 help。"""
    llm_reply = json.dumps({"action": "chat", "params": {}, "reply": "我来回答模型信息"})
    with patch("ui.llm_adapter._call_llm", return_value=llm_reply):
        parsed = llm_adapter.parse_command("你连接了哪个大模型？")
    assert parsed["action"] == "chat"


def test_call_llm_includes_history_messages():
    """多轮历史进入 OpenAI messages 数组，temperature 放宽到 0.2。"""
    captured = {}
    cfg = {"api_key": "sk-test", "model": "Xing4.1-Preview", "base_url": "http://x/v1"}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured.update(json or {})
        resp = type("R", (), {})()
        resp.raise_for_status = lambda: None
        resp.json = lambda: {"choices": [{"message": {"content": "回答"}}]}
        return resp

    with patch("ui.llm_adapter._load_config", return_value=cfg), \
         patch("ui.llm_adapter.requests.post", side_effect=fake_post):
        out = llm_adapter._call_llm("系统", "本轮问题", history=[{"q": "上一轮", "a": "上一答"}])
    assert out == "回答"
    roles = [m["role"] for m in captured["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert captured["temperature"] == 0.2


def test_chat_never_invokes_engine(tmp_path):
    """对话智能不触发任何 MRP 计算。"""
    mem = chat_assistant.ChatMemory(tmp_path / "mem.json")
    with patch("api.service.calculate_mrp") as mock_calc, \
         patch("ui.chat_assistant._chat_with_llm", return_value="好的"):
        reply = chat_assistant.answer_chat("今天星期几？", None, mem)
    assert "星期" in reply
    mock_calc.assert_not_called()
