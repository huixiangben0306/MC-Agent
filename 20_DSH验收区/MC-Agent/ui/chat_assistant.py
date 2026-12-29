"""对话智能与长期记忆层——分层铁律不变，大模型绝不参与数值计算。

分层：
  1. 本地确定性层：日期时间、模型元信息、知识库连接状态、长期记忆读写
  2. core 确定性引擎：所有 MRP 数值的唯一来源
  3. WeKnora Lite 知识库：只检索片段，不生成、不计算
  4. LLM 理解层：自由对话、基于知识库片段与引擎事实的语言组织
     - 严禁 LLM 自行计算、修改或编造任何数值与业务规则
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Optional

from ui import kb_adapter, llm_adapter

VERSION = "v0.8.0"
DEFAULT_MEMORY_PATH = Path.home() / ".mc_agent" / "chat_memory.json"
_MAX_FACTS = 100
_MAX_RECENT = 12

_DEFAULT_PROFILE = {
    "称呼": "强哥",
    "角色": "制造业 PMC 总监 + IT 总监 + ERP 实施顾问组长",
    "行业": "汽车零部件",
}

# 口径规则知识库：固定文本，作为 RAG 上下文注入，不随大模型变化
_RULE_KB: list[tuple[tuple[str, ...], str]] = [
    (
        ("滚存", "批量结余", "MOQ", "起订量", "最小送货量", "双轨", "交涉", "卡点"),
        "批量口径：MOQ（最低起订量）与最小送货量都是「每次下单」的下限，绝不对每个需求日期重复适用。"
        "按物料需求日升序维护批量结余滚存链：先扣可用库存与同期在途/在制得本批净需求，"
        "再用前批结余抵扣得本批新增缺口，缺口大于 0 才触发一次下单，多买量滚存到后续批次。"
        "交涉判定采用双轨独立口径，分别统计卡批数与抬高金额，两轨同值时抬高量不叠加；"
        "再叠加相对规模门槛（bind_ratio_min=0.10、key_bind_ratio_min=0.25）与单批最大抬高金额。",
    ),
    (
        ("需求日", "计划开工", "开工日期", "交货日期", "提前期"),
        "需求日期口径：取自 04-生产计划表的「计划开工日期」，不取订单「需求交货日期」。"
        "若生产计划表缺该订单则回退交货日并给出警告；提前期按自然日倒推下单日。",
    ),
    (
        ("呆滞", "库存偏大", "结余", "尾差", "结转"),
        "呆滞风险口径：期末结余按「结余占比 ≥20% 或结余金额 ≥50,000 元」判定，"
        "低于阈值的包装取整尾差属正常结转，下期首笔需求即自动抵扣，不算呆滞。",
    ),
    (
        ("作者", "署名", "制作者"),
        "作者署名规范：所有 Word 报告与 Excel 表格均备注「制作者：WorkBuddy」。",
    ),
    (
        ("计算假设", "损耗率", "安全库存", "在途", "替代料"),
        "计算假设：损耗率=0、安全库存=0、在途全额按首期前到齐、WIP=0、替代料未定义不顶替、"
        "需求日期取生产计划表计划开工日期、提前期按自然日。所有数值均由 core/mrp_engine.py 确定性计算。",
    ),
    (
        ("导入", "母档", "四表", "怎么用", "操作", "菜单", "能做什么", "功能"),
        "使用方式：数据菜单导入中文母档（一键四表）或标准四表；计算菜单生成滚存链与五步计算过程；"
        "报告菜单导出 5-sheet Excel 与 MOQ／最小送货量双轨交涉 Word 报告。"
        "对话区支持业务指令、自由对话、知识库检索问答、日期、口径与长期记忆。",
    ),
]

# 精确匹配模式：避免「连接」这类宽泛词吞掉所有问句
_DATE_PATTERNS = (
    r"今天.{0,4}(几号|多少号|日期|星期|周几|是几)",
    r"(几月几号|星期几|周几|现在几点|当前时间|当前日期|今天几号)",
)
_META_PATTERNS = (
    r"(你|底层|系统).{0,8}(连接|接入|用的是|用的|基于).{0,8}(哪个|什么|哪款|何种).{0,4}(大模型|模型|AI|LLM)",
    r"(底层|使用的|连接的).{0,4}(大模型|模型名称|模型版本)",
    r"(什么|哪个|当前).{0,4}(版本|模型)",
    r"(你是谁|你叫什么|介绍一下你自己|你能做什么|你会什么|你的身份|干什么的)",
    r"(API.?Key|接口密钥|OpenAI|天翼)",
)
_KB_STATUS_PATTERNS = (
    r"(weknora|知识库|本地库|K[1-7]\b).{0,20}(连接|接入|是否已连|能不能查|可以查)",
    r"(连接|接入|有没有|是否).{0,12}(weknora|知识库|本地库)",
)

_MEMORY_ASK_KEYWORDS = ("记得什么", "记住了什么", "你记得什么", "长期记忆", "我的偏好", "记忆档案")
_MEMORY_FORGET_KEYWORDS = ("忘掉", "忘记", "删除记忆", "清除记忆")
_MEMORY_ADD_KEYWORDS = ("记住", "记一下", "帮我记", "以后都", "以后请", "我叫", "我是")


class ChatMemory:
    """跨启动持久化的本地长期记忆（JSON，按用户目录隔离，不随安装包分发）。"""

    def __init__(self, path: Optional[str | Path] = None):
        self.path = Path(path) if path is not None else DEFAULT_MEMORY_PATH
        self.profile: dict[str, str] = dict(_DEFAULT_PROFILE)
        self.facts: list[dict] = []
        self.recent: list[dict] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return
        if isinstance(data.get("profile"), dict):
            self.profile.update(data["profile"])
        if isinstance(data.get("facts"), list):
            self.facts = [f for f in data["facts"] if isinstance(f, dict) and f.get("text")][:_MAX_FACTS]
        if isinstance(data.get("recent"), list):
            self.recent = [r for r in data["recent"] if isinstance(r, dict)][:_MAX_RECENT]

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "profile": self.profile,
                "facts": self.facts,
                "recent": self.recent,
                "updated_at": _dt.datetime.now().isoformat(timespec="seconds"),
            }
            self.path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def add_fact(self, text: str, category: str = "用户指定") -> str:
        text = text.strip()
        if not text:
            return "没有需要记住的内容。"
        if any(f["text"] == text for f in self.facts):
            return f"这条我已经记过了：{text}"
        self.facts.append({
            "text": text,
            "category": category,
            "created_at": _dt.datetime.now().strftime("%Y-%m-%d"),
        })
        self.facts = self.facts[-_MAX_FACTS:]
        self.save()
        return f"已记住：{text}（累计 {len(self.facts)} 条长期记忆）"

    def set_profile(self, key: str, value: str) -> str:
        key, value = key.strip(), value.strip()
        if not key or not value:
            return "没有需要记录的信息。"
        self.profile[key] = value
        self.save()
        return f"已记住：{key}＝{value}"

    def forget(self, keyword: str) -> str:
        keyword = keyword.strip()
        if not keyword:
            return "请说明要忘掉哪一条，例如：忘掉 偏好xxx"
        before = len(self.facts)
        self.facts = [f for f in self.facts if keyword not in f["text"]]
        removed = before - len(self.facts)
        if removed:
            self.save()
            return f"已忘掉 {removed} 条包含「{keyword}」的记忆。"
        return f"没有找到包含「{keyword}」的记忆，未做任何删除。"

    def list_facts(self) -> str:
        lines = [f"{k}：{v}" for k, v in self.profile.items()]
        lines += [f"{i + 1}. {f['text']}（{f.get('created_at', '')}）"
                  for i, f in enumerate(self.facts)]
        return "当前长期记忆：" + "；".join(lines)

    def record_recent(self, user_text: str, ai_reply: str) -> None:
        self.recent.append({
            "at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "q": user_text[:120],
            "a": ai_reply[:400],
        })
        self.recent = self.recent[-_MAX_RECENT:]
        self.save()

    def context_text(self) -> str:
        parts = [f"{k}：{v}" for k, v in self.profile.items()]
        if self.facts:
            parts.append("用户长期指定：" + "；".join(f["text"] for f in self.facts[-20:]))
        return "\n".join(parts)


def _match_any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def metadata_answer() -> str:
    """模型与版本元信息：只读 model 字段，绝不回显密钥。"""
    cfg = llm_adapter._load_config()
    model = str(cfg.get("model") or "Xing4.1-Preview")
    base_url = str(cfg.get("base_url") or "https://api-maas.teleai.com.cn/v1")
    has_key = bool(cfg.get("api_key"))
    status = "已配置 API Key（密钥不回显）" if has_key else "未配置 API Key，仅本地确定性问答可用"
    return (
        f"我是{VERSION} 物料需求计算智能体。底层通过 OpenAI 兼容接口连接天翼星辰 "
        f"{model}（{base_url}），当前{status}。"
        f"分层铁律：大模型只做自然语言理解、知识库检索后的语言组织与自由对话，绝不参与任何数值计算；"
        f"所有 MRP 数值均由本地 core 确定性引擎产出。现在可以和我自由聊天，也可以问我今天几号、"
        f"口径规则，或让我记住您的长期偏好。"
    )


def kb_status_answer() -> str:
    """如实回答知识库连接状态，实测健康检查而非固定文案。"""
    cfg = kb_adapter.load_config()
    status = kb_adapter.health_check(cfg)
    if not status["connected"]:
        return (
            f"当前未连接本地 WeKnora 知识库：{status['reason']}。"
            "配置 rules/kb_config.json 中的地址与 API Key 后即可启用知识库检索；"
            "不影响正常对话与本地 MRP 计算。"
        )
    ollama_on = True
    try:
        import urllib.request
        urllib.request.urlopen("http://127.0.0.1:11434/", timeout=1.5).close()
    except Exception:  # noqa: BLE001
        ollama_on = False
    mode = "向量＋关键词混合检索" if ollama_on else "关键词检索（Ollama 未启动，启动后自动切换混合检索）"
    names = "、".join(status["kb_names"][:8])
    return (
        f"已连接本地 WeKnora Lite 知识库（{cfg.get('base_url')}），共 {status['kb_count']} 个知识库：{names}。"
        f"当前检索方式：{mode}。您问业务或专业问题时，我会先检索这些知识库的相关片段，"
        "再结合检索结果作答并标注来源；MRP 数值仍只来自本地 core 引擎，不交给大模型计算。"
    )


def datetime_answer(now: Optional[_dt.datetime] = None) -> str:
    now = now or _dt.datetime.now()
    week = "一二三四五六日"[now.weekday()]
    return f"今天是 {now.year} 年 {now.month} 月 {now.day} 日，星期{week}，当前时间 {now:%H:%M}。"


def rule_context(text: str) -> str:
    """命中本地口径规则知识库则返回固定文本，作为 RAG 上下文。"""
    low = text.lower()
    for keywords, answer in _RULE_KB:
        if any(k.lower() in low for k in keywords):
            return answer
    return ""


def result_facts(result) -> str:
    """从 core 引擎结果提取确定性事实串；不重算、不推断。"""
    if result is None:
        return ""
    parts = [
        f"订单 {result.order_count} 个，物料 {result.material_count} 种，"
        f"缺料 {result.shortage_count} 项，采购建议 {result.purchase_count} 项"
    ]
    summaries = getattr(result, "material_summary", None) or []
    detail = getattr(result, "details", None) or []
    if summaries:
        top = sorted(summaries, key=lambda s: -s.gross_demand)[:3]
        parts.append("毛需求前 3 种物料：" + "、".join(
            f"{s.material_id} {s.gross_demand:g}" for s in top))
    if detail:
        parts.append(f"计算明细 {len(detail)} 行")
    return "；".join(parts) + "。以上数值仅来自 core 确定性引擎，不得改写或新增任何数字。"


def _memory_command(text: str, memory: ChatMemory) -> Optional[str]:
    raw = text.strip()
    if any(k in raw for k in _MEMORY_ASK_KEYWORDS):
        return memory.list_facts()
    for k in _MEMORY_FORGET_KEYWORDS:
        if k in raw:
            keyword = raw.split(k, 1)[1].strip(" ：:，,。")
            return memory.forget(keyword)
    for k in ("我叫", "我是"):
        if raw.startswith(k):
            val = raw[len(k):].strip(" ：:，,。")
            if val and len(val) <= 30:
                return memory.set_profile("称呼" if k == "我叫" else "身份", val)
    for k in _MEMORY_ADD_KEYWORDS:
        if k in raw:
            val = raw.split(k, 1)[1].strip(" ：:，,。")
            if val:
                return memory.add_fact(val)
    return None


def _chat_with_llm(user_text: str, memory: ChatMemory, facts: str = "",
                   kb_context: str = "", rule_text: str = "",
                   history: Optional[list[dict]] = None) -> Optional[str]:
    """带长期记忆、知识库片段与引擎事实约束调用大模型；失败返回 None。"""
    cfg = llm_adapter._load_config()
    if not cfg.get("api_key"):
        return None
    system = (
        "你是物料需求计算智能体的对话助手，回答自然流利、简洁务实，像专业同事一样聊天，"
        "一般不超过 220 字，可适当分段；语气友好但不啰嗦，不使用表情符号。\n"
        "必须遵守：①不得做任何数量计算、不得修改或编造任何数值；"
        "②若提供了【引擎事实】，涉及业务数值时只能逐字引用其中的数字，不得新增；"
        "③优先依据【知识库检索】与【本地口径规则】回答专业问题，并在句末用「（来源：…）」"
        "标注引用到的文档标题；知识库无命中时坦诚说明，正常聊天，不硬套资料；"
        "④不得编造业务规则、模型名称或版本；遇到需要实际计算的请求，"
        "引导用户说「计算」走本地引擎；⑤参考【长期记忆】中的称呼与偏好，不得复述密钥或本机路径。\n"
        f"【长期记忆】\n{memory.context_text() or '无'}\n"
        f"【知识库检索】\n{kb_context or '无命中'}\n"
        f"【本地口径规则】\n{rule_text or '无'}\n"
        f"【引擎事实】\n{facts or '无（本次未提供引擎数值）'}"
    )
    return llm_adapter._call_llm(system, user_text, timeout=20, history=history)


def answer_chat(text: str, result=None, memory: Optional[ChatMemory] = None,
                use_llm: bool = True, history: Optional[list[dict]] = None) -> str:
    """统一对话入口：精确本地确定性优先，其余全部走大模型自由对话 + 知识库检索。"""
    memory = memory if memory is not None else ChatMemory()
    text = (text or "").strip()
    history = history if history is not None else memory.recent

    # 1. 长期记忆指令（精确匹配，本地确定性）
    mem_reply = _memory_command(text, memory)
    if mem_reply is not None:
        memory.record_recent(text, mem_reply)
        return mem_reply

    # 2. 今天几号 / 当前时间（本机时钟）
    if _match_any(text, _DATE_PATTERNS):
        reply = datetime_answer()
        memory.record_recent(text, reply)
        return reply

    # 3. 模型 / 版本元信息（精确匹配，绝不回显密钥）
    if _match_any(text, _META_PATTERNS):
        reply = metadata_answer()
        memory.record_recent(text, reply)
        return reply

    # 4. 知识库连接状态（实测健康检查，如实回答）
    if _match_any(text, _KB_STATUS_PATTERNS):
        reply = kb_status_answer()
        memory.record_recent(text, reply)
        return reply

    # 5. 自由对话：先检索知识库，再带记忆与引擎事实交给大模型组织语言
    kb_hits = kb_adapter.retrieve(text) if kb_adapter.load_config().get("enabled", True) else []
    if not kb_hits:
        kb_hits = kb_adapter.retrieve_local_sqlite(text)
    kb_context = kb_adapter.format_context(kb_hits)
    rule_text = rule_context(text)
    facts = result_facts(result) if any(
        k in text for k in ("结果", "算出来", "多少", "为什么", "分析", "总结", "解读", "重点", "哪种")) else ""

    reply = _chat_with_llm(text, memory, facts, kb_context, rule_text, history) if use_llm else None
    if not reply:
        if kb_hits:
            top = kb_hits[0]
            reply = (f"知识库检索到 {len(kb_hits)} 条相关片段，最相关的是「{top['kb_name']} / {top['title']}」："
                     f"{top['content'][:180]}……（大模型暂不可用，以上为原文摘录）")
        elif rule_text:
            reply = rule_text
        else:
            reply = (
                "我还在，可以正常聊天，也可以问我今天几号、模型版本、知识库状态、口径规则，"
                "或说「记住：…」沉淀长期记忆。涉及具体 MRP 数值请点「计算」，由 core 引擎给出可反推结果。"
            )
    memory.record_recent(text, reply)
    return reply
