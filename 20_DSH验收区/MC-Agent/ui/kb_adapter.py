"""WeKnora Lite 知识库检索适配器——只检索片段，不参与数值计算、不回显密钥。

检索结果作为 RAG 上下文注入对话大模型，由对话大模型组织语言并标注来源；
所有 MRP 数值仍只来自 core 确定性引擎。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "rules" / "kb_config.json"
_DEFAULT_DB = Path(r"D:\AI\WeKnora\WeKnora-main\data\weknora.db")
_STOPWORDS = {
    "什么", "怎么", "如何", "可以", "是否", "一下", "请问", "告诉", "我们", "你们",
    "有没有", "连接", "知识库", "今天", "觉得", "应该", "处理", "帮我", "我想",
    "需要", "这个", "那个", "一下", "的吗", "能不能", "给我", "一下吧", "事情",
    "优先", "先做", "怎么办", "怎么样", "知道", "了解", "一下", "一些", "关于",
}

DEFAULT_CONFIG = {
    "enabled": True,
    "base_url": "http://127.0.0.1:8080",
    "api_key": "",
    "match_count": 5,
    "db_path": str(_DEFAULT_DB),
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if _CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(_CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    if not cfg.get("api_key"):
        cfg["api_key"] = os.environ.get("MC_KB_API_KEY", "")
    if not cfg.get("base_url"):
        cfg["base_url"] = os.environ.get("MC_KB_BASE_URL", "http://127.0.0.1:8080")
    return cfg


def _headers(cfg: dict) -> dict:
    key = str(cfg.get("api_key") or "")
    return {
        "X-API-Key": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _request(cfg: dict, path: str, payload: Optional[dict] = None,
             timeout: float = 8.0) -> dict:
    url = str(cfg.get("base_url") or "http://127.0.0.1:8080").rstrip("/") + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers=_headers(cfg), method="POST" if data else "GET"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def health_check(cfg: Optional[dict] = None) -> dict:
    """实测知识库连接状态；绝不回显 api_key。"""
    cfg = cfg if cfg is not None else load_config()
    result = {"connected": False, "kb_count": 0, "kb_names": [], "reason": ""}
    if not cfg.get("enabled", True):
        result["reason"] = "知识库连接已在配置中关闭"
        return result
    if not cfg.get("api_key"):
        result["reason"] = "未配置知识库 API Key"
        return result
    try:
        data = _request(cfg, "/api/v1/knowledge-bases", timeout=3.0)
        kbs = data.get("data") or []
        result["connected"] = True
        result["kb_count"] = len(kbs)
        result["kb_names"] = [str(k.get("name") or "") for k in kbs]
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        result["reason"] = f"连接失败（{type(exc).__name__}）"
    return result


def _kb_ids(cfg: dict) -> tuple[list[str], dict[str, str]]:
    data = _request(cfg, "/api/v1/knowledge-bases", timeout=3.0)
    kbs = data.get("data") or []
    return [str(k["id"]) for k in kbs if k.get("id")], {
        str(k["id"]): str(k.get("name") or "") for k in kbs if k.get("id")
    }


def _normalize_hits(data: dict, names: dict[str, str]) -> list[dict]:
    out = []
    for h in data.get("data") or []:
        content = str(h.get("content") or "").strip()
        if not content:
            continue
        out.append({
            "title": str(h.get("knowledge_title") or "未命名文档"),
            "content": content[:700],
            "kb_name": names.get(str(h.get("knowledge_base_id") or ""), "知识库"),
            "score": float(h.get("score") or 0),
            "source": "weknora",
        })
    return out


def _query_terms(query: str) -> list[str]:
    """关键词降级时的候选词：原句 + 中文长词 + 英文词，提升无向量召回。"""
    terms = [query.strip()]
    cn = re.findall(r"[\u4e00-\u9fff]{2,8}", query)
    for seg in cn:
        if seg not in _STOPWORDS and len(seg) >= 2:
            terms.append(seg)
            if len(seg) >= 4:
                terms.append(seg[:2])
                terms.append(seg[-2:])
    en = re.findall(r"[A-Za-z0-9_-]{2,}", query)
    terms.extend(en)
    seen, out = set(), []
    for t in terms:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out[:6]


_COLLOQUIAL_CHARS = set("我你他她它该先要吧呢吗啊呀哦嗯可就都还很太也了着的过把给跟和对在是")


def _business_terms(query: str) -> list[str]:
    """过滤口语停用词后的业务词，用于关键词降级的相关性门槛。"""
    cleaned = query
    for sw in sorted(_STOPWORDS, key=len, reverse=True):
        cleaned = cleaned.replace(sw, " ")
    terms: list[str] = []
    for seg in re.findall(r"[\u4e00-\u9fff]{2,8}", cleaned):
        if sum(ch in _COLLOQUIAL_CHARS for ch in seg) / len(seg) >= 0.5:
            continue
        terms.append(seg)
        if len(seg) >= 4:
            terms.extend([seg[:2], seg[-2:]])
    terms.extend(re.findall(r"[A-Za-z0-9_-]{2,}", cleaned))
    return list(dict.fromkeys(terms))


def _is_relevant(query: str, hit: dict) -> bool:
    """关键词降级时过滤噪声：须命中业务词，或命中至少 2 个候选词。"""
    terms = _business_terms(query)
    if not terms:
        return False
    hay = (hit.get("title", "") + "\n" + hit.get("content", "")).lower()
    strong = [t for t in terms if len(t) >= 3 and t.lower() in hay]
    if strong:
        return True
    weak = [t for t in terms if t.lower() in hay]
    return len(weak) >= 2


def retrieve(query: str, top_k: int = 5, cfg: Optional[dict] = None) -> list[dict]:
    """混合检索优先；Ollama 不可用时自动降级关键词检索。失败返回空列表。"""
    cfg = cfg if cfg is not None else load_config()
    if not cfg.get("enabled", True) or not cfg.get("api_key") or not query.strip():
        return []
    try:
        ids, names = _kb_ids(cfg)
        if not ids:
            return []
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return []

    count = int(cfg.get("match_count") or top_k)
    payload = {"query": query.strip(), "knowledge_base_ids": ids, "match_count": max(top_k, count)}
    try:
        data = _request(cfg, "/api/v1/knowledge-search", payload, timeout=10.0)
        hits = _normalize_hits(data, names)
        if hits:
            return hits[:top_k]
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
        pass  # 向量不可用（如 Ollama 未启动）→ 降级关键词检索

    # 关键词降级：逐词检索并合并去重
    merged: dict[tuple[str, str], dict] = {}
    for term in _query_terms(query):
        p = {"query": term, "knowledge_base_ids": ids,
             "match_count": top_k, "disable_vector_match": True}
        try:
            data = _request(cfg, "/api/v1/knowledge-search", p, timeout=6.0)
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
            continue
        for h in _normalize_hits(data, names):
            if _is_relevant(query, h):
                merged.setdefault((h["title"], h["content"][:80]), h)
    ranked = sorted(merged.values(), key=lambda h: -h["score"])
    return ranked[:top_k]


def retrieve_local_sqlite(query: str, top_k: int = 5,
                          db_path: Optional[str] = None) -> list[dict]:
    """服务离线时的只读 FTS5 兜底，不写库、不依赖 sqlite-vec 扩展。"""
    path = db_path or load_config().get("db_path") or str(_DEFAULT_DB)
    if not path or not Path(path).exists():
        return []
    terms = [t for t in _query_terms(query) if re.search(r"[\u4e00-\u9fff]", t)]
    if not terms:
        return []
    try:
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=3)
        names = {r[0]: r[1] for r in conn.execute("select id, name from knowledge_bases")}
        merged: dict[tuple[str, str], dict] = {}
        for term in terms[:3]:
            rows = conn.execute(
                "select chunk_id, knowledge_base_id, content, "
                "bm25(lite_embeddings_fts) as rank from lite_embeddings_fts "
                "where lite_embeddings_fts match ? order by rank limit ?",
                (term, top_k),
            ).fetchall()
            for _cid, kbid, content, rank in rows:
                hit = {
                    "title": "本地知识库片段",
                    "content": str(content)[:700],
                    "kb_name": names.get(str(kbid), "知识库"),
                    "score": -float(rank),
                    "source": "weknora_sqlite",
                }
                if not _is_relevant(query, hit):
                    continue
                key = (str(kbid), str(content)[:80])
                merged.setdefault(key, hit)
        conn.close()
        return sorted(merged.values(), key=lambda h: -h["score"])[:top_k]
    except (sqlite3.Error, OSError):
        return []


def format_context(hits: list[dict]) -> str:
    """把检索片段格式化为 LLM 上下文；只含标题与正文，不含密钥与路径。"""
    if not hits:
        return ""
    lines = []
    for i, h in enumerate(hits, 1):
        lines.append(
            f"[{i}] 来源：{h['kb_name']} / {h['title']}\n"
            f"内容：{h['content']}"
        )
    return "\n\n".join(lines)
