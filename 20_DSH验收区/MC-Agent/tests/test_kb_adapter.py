"""WeKnora 知识库适配器测试：相关性门槛、密钥隔离与离线兜底。"""
from __future__ import annotations

from unittest.mock import patch

from ui import kb_adapter


def test_business_terms_filters_colloquial_words():
    """口语停用词不进入业务词表，避免闲聊触发噪声检索。"""
    terms = kb_adapter._business_terms("你觉得我今天该先处理什么？")
    assert terms == []
    terms2 = kb_adapter._business_terms("主生产计划 MPS 怎么编制")
    assert "主生产计划" in terms2
    assert "MPS" in terms2


def test_is_relevant_blocks_unrelated_hit():
    """关键词降级时过滤与提问无关的知识库片段。"""
    hit = {"title": "供应链专家之路", "content": "关于组织复杂度与绩效考核的讨论"}
    assert not kb_adapter._is_relevant("你觉得我今天该先处理什么？", hit)
    assert kb_adapter._is_relevant("主生产计划 MPS 怎么编制", {
        "title": "089_主生产计划 MPS.md", "content": "MPS 编制原则与流程"
    })


def test_health_check_never_exposes_api_key():
    """健康检查如实返回连接状态，响应文本不含密钥。"""
    key = "sk-SECRET-MUST-NOT-APPEAR"
    cfg = {"enabled": True, "base_url": "http://127.0.0.1:8080", "api_key": key}
    with patch("ui.kb_adapter._request", return_value={
        "data": [{"id": "1", "name": "K1 PMC 运营规则库"}]}):
        status = kb_adapter.health_check(cfg)
    assert status["connected"] is True
    assert status["kb_count"] == 1
    assert key not in str(status)


def test_retrieve_degrades_to_keyword_when_vector_unavailable():
    """向量检索失败时自动降级为关键词检索并过滤噪声。"""
    import urllib.error
    cfg = {"enabled": True, "base_url": "http://127.0.0.1:8080", "api_key": "sk-x", "match_count": 5}
    good = {"data": [{"knowledge_title": "089_主生产计划MPS.md",
                      "content": "MPS 主生产计划编制原则",
                      "knowledge_base_id": "kb1", "score": 0.98}], "success": True}

    def fake_request(_cfg, path, payload=None, timeout=8.0):
        if path == "/api/v1/knowledge-bases":
            return {"data": [{"id": "kb1", "name": "K1 PMC 运营规则库"}]}
        if payload and payload.get("disable_vector_match"):
            return good
        raise urllib.error.HTTPError("http://x", 500, "ollama unavailable", {}, None)

    with patch("ui.kb_adapter._request", side_effect=fake_request):
        hits = kb_adapter.retrieve("主生产计划 MPS 怎么编制", cfg=cfg)
    assert len(hits) == 1
    assert hits[0]["kb_name"] == "K1 PMC 运营规则库"
    assert hits[0]["title"] == "089_主生产计划MPS.md"


def test_format_context_uses_title_and_content_only():
    """注入 LLM 的上下文只含库名、标题与片段正文。"""
    ctx = kb_adapter.format_context([{
        "title": "制度 A", "content": "条款原文", "kb_name": "K7 公司规章制度库",
        "score": 1.0, "source": "weknora",
    }])
    assert "K7 公司规章制度库 / 制度 A" in ctx
    assert "条款原文" in ctx


def test_retrieve_disabled_or_no_key_returns_empty():
    """未启用或无密钥时直接返回空列表，不发网络请求。"""
    with patch("ui.kb_adapter._request") as mock_req:
        assert kb_adapter.retrieve("测试", cfg={"enabled": False, "api_key": "sk-x"}) == []
        assert kb_adapter.retrieve("测试", cfg={"enabled": True, "api_key": ""}) == []
    mock_req.assert_not_called()
