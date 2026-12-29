# MC 物料需求计算智能体 · 阶段 0 代码审计报告

- 基线：MC-Agent **v0.7.1-baseline**（本地提交 `90d847f3459befc65042b70c93ab4cffc3c4c54b`，收录上游确认版提交 `c13e282`）
- 审计性质：阶段 0 只审计、只出报告，**未修改任何代码**；本报告为提示词 01 首跑故障（4000009）换模型后的续跑完整产出
- 审计环境：Python 3.12.10 + pytest 9.2.0，Windows，工作区 `D:\AI\MC-v1.0\10_TRAE工作区\MC-Agent`
- 编制：TRAE CN（AI 编码工程师）｜日期：2026-12-25｜**版本：v2（按 WorkBuddy 审查清单 B1–B4/S1–S5 修正）**
- 事实层纪律：以源码与 CHANGELOG 为准；凡与《MC_v0.8.0_to_v1.0_智能体升级技术方案（GPT）》《反馈回复！》（基于 v0.6.2 截图）冲突处，均已在文中列出

### v2 修正记录（每处修正已在正文原位标注「WorkBuddy 审查 B×/S× 修正」）

| 编号 | 类型 | 修正内容 | 依据 |
|---|---|---|---|
| B1 | 阻塞 | 第八节规模数字：生产计划定为「**30 行有效计划**（32 非空行=30 有效＋1 行汇总＋1 行 AI生成）」；库存定为「56 行（55 真实物料＋1 行汇总）」 | WorkBuddy 实跑核验＋TRAE CN v2 复核；**项目负责人已裁定按 30 严格口径**（「对应订单号=SO-」，AI生成行不计入有效计划；mom_adapter 现状映射计数 plan_count=31（含 1 行「共 30 个订单排入」汇总伪键，非 SO- 键），阶段 1 补过滤后收敛为 30——严格口径 30 行有效计划的签认结论不变，30 订单全部命中计划日，计算不受口径差影响（伪键不匹配任何订单号）【v2 原位更正】） |
| B2 | 阻塞 | 「汇总」尾行在 02-库存总表而非 03-采购属性表（03 表 55 行无汇总）；登记新发现：mom_adapter 只过滤 AI 前缀行、不过滤「汇总」行，该行以物料「汇总」（on_hand=0/on_order=0）进入库存表，污染物料清单与计数口径 | WorkBuddy 实跑核验；TRAE CN v2 复核代码（mom_adapter.py L139-141 仅过滤空值与 AI 前缀）与母档数据双重证实；列为阶段 1 前置修正项 R12（涉 api/mom_adapter.py，走批准流程，本阶段不动） |
| B3 | 阻塞 | N14 EL-4003 11-14 批次净需求 121→**621**（2500−0−1879）；121 是忽略跨需求日滚存的静态算法，恰是本项目口径要防的错误 | WorkBuddy 实跑核验；TRAE CN v2 复核：11-11 批毛需求 500（SO-202611-019，BOM-2609 EL-4003 单台用量 1）先扣库存 428＋在途 72→净 0，在途余 1879 滚至 11-14 批；其余断言（下单 10000、order_date=2026-10-05、缺料预警）不变 |
| B4 | 阻塞 | B16 AL-2006 呆滞边界金额口径：53 件/**12,985 元**（53×245 单价）；1.5% 为**数量比**（53/3447），3447 是净需求数量不是金额，原「3447 元」表述会误导签认人 | WorkBuddy 实跑核验；TRAE CN v2 复核：AL-2006 含税单价 245 元（03 表实读），53×245=12,985 ✓ |
| S1 | 建议 | 第七节第 2 条措辞改「未配置态」：kb_config.json 不存在时 retrieve() 直接返回空列表（kb_adapter.py L169-170），关键词降级态只在配了 Key 且向量检索失败时出现 | WorkBuddy 审查建议；与代码 L169 一致 |
| S2 | 建议 | 十三字段第 2 项补损耗率口径：母档行级损耗率=0（mom_adapter 硬编码）；rules 默认 0.02 仅兜底参数 | WorkBuddy 审查建议 |
| S3 | 建议 | 签认材料附 params.json 风险阈值快照表 | WorkBuddy 审查建议；数值实读自 rules/params.json（基线 MD5 f1c0f73f…） |
| S4 | 建议 | D 专项批量规则每族补 2–3 行关键断言 | WorkBuddy 审查建议 |
| S5 | 建议 | 字段 13「计算批次 ID」挂「待阶段 1/2 快照机制」，签认先冻结第 1–12 项 | WorkBuddy 审查建议 |

---

## 一、总体结论（先行）

1. **基线完好，可复现**：70 行 MD5 清单逐行核验 **70/70 全部一致、0 差异、0 缺失**；回归实跑 **92 passed / 3 skipped（10.36s / 11.20s 两轮）**，与 v0.7.1-baseline 标签口径完全一致。4000009 故障未对基线造成任何影响。
2. **架构分层属实**：core 确定性引擎与 ui/api/mcp_server 通道层分离干净；「大模型绝不参与数值计算」的分层铁律在代码层可验证（llm_adapter 只产出 `{action, params, reply}` 文本 JSON，全部数值路径不经过 LLM）。
3. **唯一结构性缺口确认**：模型侧（MC 内部大模型→MC 自身能力）受控工具调用中心不存在。`mcp_server` 的 9 个工具方向是「外部 AI 客户端→MC」，二者不可互相替代（详见第二节专项核实）。
4. **一处方案与代码事实冲突（阶段 1 前必须修正口径）**：《改造意见》表 5.1 动作①写「在 `ui/llm_adapter.py` 的 tool_calls 解析处补 arguments 归一化」，但 **v0.7.1 的 llm_adapter.py 全文没有任何 tool_calls 解析处**（`_call_llm` 只读 `choices[0].message.content`，不发送也不解析 `tools`/`tool_calls` 字段）。阶段 1 该动作的准确表述应是「新增 tool_calls 请求与解析路径 + 归一化」，而非「修复既有解析处」。本阶段未做任何修改，仅如实登记。
5. **文档口径滞后（非计算缺陷）**：CHANGELOG/版本说明称 3 个 skipped 为「离线 LLM 实调用例」，实测原因是 `tests/test_mom_adapter_demand_date.py` 硬编码母档目录 `C:\Users\xiaod\Desktop\智能体测试档\WB测试` 不存在；README/智能体清单仍写 v0.4.0；`pyproject.toml` 与 `api/server.py` 版本字符串停在 0.6.1；「core 自 v0.2.0 未改」须限定为 `core/mrp_engine.py`（`core/models.py` 在 v0.3.0 加过 supplier/unit_price 字段）。
6. **WeKnora 接口核实完成（无臆造）**：本机 WeKnora Lite **v0.9.0** 在 `http://127.0.0.1:8080` 实际运行，认证、接口、字段、降级与异常行为均已实测（第七节）。
7. **环境风险 4000009 已定性登记**：TRAE CN Agent 工具调用链问题，**不是 MC 源码缺陷、不计入结构性缺口**；对应手册表 7.2 第 4 项的负向实证已闭环取证，关闭动作留待阶段 1 实施计划批准前（第十一节）。

**阶段 0 审计判定：基线可信、事实层清楚、差距定位与《改造意见》表 2.2 一致并有三处口径修正（第 4、5 条）。审计到此停止，等待项目负责人确认，不进入阶段 1。**

---

## 二、能力差距核查表（对照《改造意见》第二章表 2.2 六阶段）

| GPT 方案阶段 | v0.7.1 源码实证（本次审计核实） | 判定 | 备注 |
|---|---|---|---|
| 阶段 0 基线与审计 | Git 标签 v0.7.1-baseline、70 文件 MD5、CHANGELOG v0.1.0→v0.7.1 完整；50 组黄金样本目录为空、《字段验收标准》缺失、WeKnora 核实报告缺失 | **部分实现 → 本报告交付三件套初稿后待确认** | 黄金样本清单与十三字段口径草案见第八节；「待项目负责人确认」 |
| 阶段 1 对话中枢 | `ui/chat_assistant.py` 自由对话＋最近 6 轮上下文（`ChatMemory.recent`→`_call_llm(history)`）；`ui/llm_adapter.py` 超时 15/20 秒、失败回退关键词匹配（`main_window._send_keyword_fallback`）；元信息只读配置、密钥零回显（`metadata_answer`） | **部分实现** | 缺：多模型 Provider 适配、capabilities 探测、流式输出（现为一次性 `requests.post`，无 SSE/stream） |
| 阶段 2 记忆模块 | `ChatMemory` 持久化 `%USERPROFILE%\.mc_agent\chat_memory.json`（本机实测文件存在），支持 记住/我叫/我是/你记得什么/忘掉，profile+facts(≤100)+recent(≤12) | **部分实现** | 缺：四状态模型（临时/待确认/已确认/已过期）、来源/确认人/有效期/冲突检测 |
| 阶段 3 WeKnora RAG | `ui/kb_adapter.py`：`/api/v1/knowledge-bases`＋`/api/v1/knowledge-search` 实测；混合检索→Ollama 离线降级关键词（本机 11434 未启动；且 MC 当前 kb_config 不存在，实际处于「未配置直接返回空」态，降级态仅在配了 Key 且向量检索失败时出现【WorkBuddy 审查 S1 修正】）→SQLite FTS5 只读兜底；回答标注来源 | **已闭环** | 剩余项：按权限检索过滤（现为单一 API Key、全库范围，见第七节第 6 条）；接口核实报告已随本节交付 |
| 阶段 4 工具调用 | 模型侧只有 `parse_command` 的 action 枚举（calculate/shortage/purchase/trace/word_report/chat/help）＋ `_send()` if-elif 分发；**无白名单注册表、无输入 Schema、无执行器、无审计、无多步循环、无 tool_calls 通道** | **结构性缺口（唯一）** | 对应阶段 1 四动作；注意第一节第 4 条口径修正 |
| 阶段 5 集成与发布 | PyInstaller 双 spec（`MC智能体.spec`/`MC智能体_console.spec`，hiddenimports 含 ui 五模块、datas 含 params.json）；`.verify/` 两验收脚本；TODO-011 环境项留痕；密钥与企业数据经 `.gitignore` 隔离 | **部分实现** | 缺：L0—L4 降级状态机、用户可读审计日志、提示词版本管理、计算快照与批次 ID |

### 两类工具方向专项核实（红线项）

- **mcp_server 9 工具**（`import_orders / import_bom / import_inventory / import_materials / calculate_mrp / get_shortage_list / get_purchase_suggestions / get_material_trace / get_stats`）：注册方式为 `@mcp.tool()` 装饰器，stdio 通道，供**外部 AI 客户端调用 MC**；全部纯转发到 `api/service.py`，业务零逻辑（逐行核实，属实）。
- **阶段 1 要建的工具注册中心**：**MC 内部大模型调用 MC 自身能力**（get_runtime_info / search_knowledge_base / get_conversation_context 起步），需要白名单、Schema、权限、审计。
- 结论：两者**方向不同、层次不同、不可互相替代**。mcp_server 的存在不能抵扣阶段 4 缺口；本审计确认 v0.7.1 中不存在任何「内部模型→自身能力」的注册与执行机制。

### 环境风险标注（不计入上表判定）

TRAE CN 4000009（模型工具调用循环/网关层错误）为**IDE 环境风险**，不是 MC 源码缺陷，不计入「结构性缺口」项；详见第十一节与第九节风险清单 R1。

---

## 三、模块地图与依赖关系（提示词 01 第①项）

**语言/框架/入口/构建**

| 项 | 事实 |
|---|---|
| 语言 | Python（requires-python ≥3.11，实跑 3.12.10） |
| 桌面框架 | PySide6（实测 6.12.1；`ui/main_window.py` 1600×900 F 规格工作台） |
| 服务框架 | FastAPI（0.168.3）＋ uvicorn（0.58.0）；MCP SDK mcp 2.4.0（走 2.x `MCPServer` 兼容分支） |
| 入口 | `main.py` 三入口：默认 GUI（`ui.main_window.run_gui`）；`--api`（uvicorn `api.server.app`，127.0.0.1:8000）；`--mcp`（`mcp_server.server.run_mcp_server`，stdio） |
| 构建/打包 | setuptools（pyproject）＋ PyInstaller 双 spec；`MC智能体.spec` datas 仅 `rules/params.json`，hiddenimports 显式含 `ui.chat_assistant/ui.kb_adapter/ui.llm_adapter/ui.export_word/ui.export_report`＋collect_all(PySide6) |
| 声明依赖 | PySide6≥6.6、fastapi≥0.110、uvicorn[standard]≥0.29、pandas≥2.2、mcp≥1.2、openpyxl≥3.1、requests≥2.31、python-docx≥1.1；dev：pytest≥8.0 |
| 依赖异常 | **pandas 声明但全库无一处 import**（未使用依赖，徒增包体）；版本字符串滞后（pyproject 0.6.1 / FastAPI(title,version=0.6.1)，实际 v0.7.1） |

**目录与模块地图（70 文件基线，核心 24 个 .py/.json）**

```
main.py ─┬─ ui/main_window.py ──── api/service.py ──── core/mrp_engine.py ─── core/models.py
         │        │  ├─ rules/config.py（load_rules）  │
         │        ├─ ui/llm_adapter.py（HTTP→天翼MaaS）│
         │        ├─ ui/chat_assistant.py ── ui/kb_adapter.py（HTTP→WeKnora / SQLite FTS5）
         │        ├─ ui/export_report.py（5-sheet Excel, openpyxl）
         │        └─ ui/export_word.py（Word 交涉报告, python-docx）
         ├─ api/server.py（11 REST 路由）→ api/service.py
         ├─ mcp_server/server.py（9 工具）→ api/service.py
         └─ 共用底层：database/db.py + repository.py（SQLite 5 表）；api/mom_adapter.py（四张中文母档解析）
             rules/rules.json（默认参数）· rules/params.json（交涉阈值）· database/samples/*.csv（回归样例）
             tests/（11 个测试文件 95 用例）· .verify/（mcp_verify.py、headless_export_verify.py）
```

**依赖方向（逐 import 核实，无环）**：`ui → api/service → {core, database, rules}`；`api/server → api/service`；`mcp_server → api/service`；`core → rules.config`；`api/mom_adapter → core.models + database.db`。**core 不 import 任何 ui/api/mcp 模块**——包裹式改造（A 方案）的边界条件在现状代码中已经成立。

---

## 四、模型 API 调用链与对话层（第②项）

**`ui/llm_adapter.py`（5.2KB，v0.5.0 新建、v0.7.0 加 history）**

- 配置：`rules/llm_config.json`（**当前工作区不存在该文件**，已 .gitignore）→ 回退环境变量 `MC_LLM_API_KEY`；默认值硬编码 `model="Xing4.1-Preview"`、`base_url="https://api-maas.teleai.com.cn/v1"`（可被配置覆盖）。
- 请求：`requests.post(url+"/chat/completions", json={model, messages, temperature})`，timeout 15s（parse）/20s（chat）；**非流式**；只取 `choices[0].message.content`。
- **无 tools/tool_calls 字段**：指令解析靠 `_SYSTEM_PARSE` 提示词约束输出 JSON，`_parse_json_response` 容错提取（裸 JSON→markdown 代码块→help 兜底）。
- 错误处理：`except Exception: return None`（静默吞异常，无日志无审计）→ 调用方回退 help/关键词。
- 系统提示词：`_SYSTEM_PARSE`（解析器，锁死「只理解不算数」）、`_SYSTEM_INTERPRET`（结果解读器）在 llm_adapter；对话 system（长期记忆/知识库/口径/引擎事实四段注入）在 `chat_assistant._chat_with_llm`。均硬编码在源码内，**无提示词版本管理**（阶段 2 缺口）。
- 消息历史：`history` 取 `ChatMemory.recent` 最近 6 轮，q≤400/a≤600 字符截断注入 messages。

**`ui/chat_assistant.py`（17.5KB）与 ChatMemory**

- `answer_chat` 五段路由：①记忆指令（本地确定性）→②日期（本机时钟）→③模型元信息（只读配置，密钥零回显）→④知识库状态（`health_check()` 实测＋探测 11434 判断检索模式）→⑤自由对话（先 `kb_adapter.retrieve`→失败 `retrieve_local_sqlite`，再带【长期记忆/知识库检索/本地口径规则/引擎事实】交 LLM；LLM 不可用回退知识库原文摘录/固定口径文本/兜底话术）。
- `_RULE_KB` 六组口径规则为固定文本 RAG 注入（滚存/需求日/呆滞/署名/计算假设/使用方式）。
- `ChatMemory`：JSON 持久化（profile/facts/recent），`save()` 静默吞 OSError。

**完整调用链（GUI 主路径）**

```
_send() → llm_adapter.parse_command() ─(HTTP)→ 天翼 MaaS
   ├ action∈{chat,help} → chat_assistant.answer_chat() →(HTTP) kb_adapter.retrieve→WeKnora / FTS5兜底 →(HTTP) _chat_with_llm
   ├ action=calculate/shortage/purchase → _run_menu → api/service → core/mrp_engine → SQLite → _refresh_viz/_interpret_and_say
   ├ action=trace → service.get_material_trace
   ├ action=word_report → ui/export_word（数值全部取自引擎 result）
   └ 未知 action → _send_keyword_fallback（旧关键词逻辑）
```

---

## 五、核心计算入口与调用链、core 稳定性（第③项）

**计算入口定位**

| 能力 | 入口 | 位置 |
|---|---|---|
| BOM 展开 | `explode_orders`（多层、环防护、MAX_BOM_DEPTH=10、按 物料×需求日 聚合） | [mrp_engine.py L33](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/core/mrp_engine.py#L33-L86) |
| 净需求/库存/在途扣减 | `lot_sizing`（每物料一次，需求日升序滚存） | [mrp_engine.py L100](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/core/mrp_engine.py#L100-L166) |
| MOQ/最小送货双轨取整 | `_round_qty`（max(缺口,MOQ,mindel) 再按 mult 向上取整；**每次下单一次，不按需求日重复适用**） | [mrp_engine.py L89](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/core/mrp_engine.py#L89-L97) |
| 需求日期口径 | `api/mom_adapter.parse_all`：优先 04-生产计划表「计划开工日期」，缺失回退交货日并**记警告不静默** | [mom_adapter.py L96](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/api/mom_adapter.py#L96-L116) |
| 提前期倒排/缺料判定 | `calculate_mrp`（order_date=需求日−lead；today>order_date+宽限→shortage） | [mrp_engine.py L142](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/core/mrp_engine.py#L142-L222) |
| 四项自检 | `verify_mrp`（净需求等式/结余平衡/抵扣合法性/逐期供给覆盖） | [mrp_engine.py L273](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/core/mrp_engine.py#L273-L299) |
| 双轨交涉判定 | `ui/export_word._judge_dual_track` 等（参数化阈值来自 `rules/params.json`） | [export_word.py L66](file:///D:/AI/MC-v1.0/10_TRAE工作区/MC-Agent/ui/export_word.py#L66-L217) |

**调用链**：`core/mrp_engine.calculate_mrp ← api/service.calculate_mrp（读 repository→引擎→save_history）← {api/server 11 路由 | mcp_server 9 工具 | ui/main_window}`。三层通道全部只转发，无第二套计算实现——核实属实。

**core 自 v0.2.0 是否未改（核实结论）**：`core/mrp_engine.py` 自 v0.2.0 批量结余滚存重写后，CHANGELOG v0.3.0/v0.4.0/v0.6.1/v0.6.2/v0.7.0 各轮均声明「一行未改」，且 v0.4.0 需求日 bug 修复明确落在 `api/mom_adapter.py`（改 `Order.due_date` 语义而非引擎）——与代码现状（引擎只消费 `order.due_date`）一致，**判定 mrp_engine.py 自 v0.2.0 未改成立**。但 `core/models.py` 在 v0.3.0 为 Material 增加 supplier/unit_price 两字段（CHANGELOG 明载）——**「core 未改」的准确口径是「core/mrp_engine.py 未改」**，标签说明文字建议后续修正（本阶段不改）。

---

## 六、密钥、日志、持久化与工具注册检查（第④项）

| 检查项 | 事实 | 判定 |
|---|---|---|
| API Key 保存位置 | LLM：`rules/llm_config.json`（明文 JSON，gitignore，当前不存在）→ 环境变量 `MC_LLM_API_KEY`；KB：`rules/kb_config.json`（gitignore）→ `MC_KB_API_KEY`；WeKnora 侧 JWT_SECRET/AES_KEY 在其 `.env.lite`（未读取值） | 设计正确（不入库不进包），**明文存储无加密**，建议目录级 ACL 控制 |
| 日志是否泄露密钥 | 全库无 logging/print（生产代码）；`metadata_answer`/`kb_status_answer`/`format_context` 均显式不回显密钥；tests 有「密钥零出现」断言 | 无泄露路径；同时**无任何审计日志**（阶段 1 audit.py 缺口） |
| 硬编码模型名称 | 有：`Xing4.1-Preview` 与 `https://api-maas.teleai.com.cn/v1` 作为代码默认值（llm_adapter L48-49、L86；chat_assistant L193-194 兜底文案同） | 可被配置覆盖，但换供应商需改代码——多模型 Provider 为阶段 2 缺口 |
| 数据库与会话持久化 | SQLite `database/mc_agent.db`（gitignore，当前工作区不存在=未导入过数据，首用自动建库+旧库列迁移）；5 表 schema 幂等 upsert；计算历史 result_json 全量落库；会话记忆 `~/.mc_agent/chat_memory.json`（本机存在） | 持久化机制完备；**无计算批次 ID**（仅 computed_at），字段标准第 13 项为缺口 |
| 工具注册机制 | 仅 `@mcp.tool()` 装饰器 9 个（外部方向）；无内部注册表/Schema/白名单/执行器 | 结构性缺口（第二节） |
| WeKnora 连接代码 | `ui/kb_adapter.py`（urllib 同步 HTTP＋sqlite3 只读兜底） | 见第七节 |

---

## 七、WeKnora 接口核实报告（第⑥项，全部实测，无臆造）

1. **本机部署版本**：WeKnora Lite **0.9.0**（`D:\AI\WeKnora\WeKnora-main\VERSION` 实读；Go 源码仓＋`WeKnora-lite.exe` 桌面部署，含启动 vbs 脚本组）。
2. **服务地址**：`http://127.0.0.1:8080`（与 `kb_adapter.DEFAULT_CONFIG` 一致）。实测：`GET /health` → `{"status":"ok"}`（端口在听）；向量依赖的 Ollama `127.0.0.1:11434` **未启动**——这意味着若发起检索，向量召回不可用、将走关键词降级；但 MC 当前实际处于**「未配置态」**而非降级态：`rules/kb_config.json` 不存在时 `retrieve()` 在入口即返回空列表（kb_adapter.py L169-170），关键词降级态只在已配置 Key 且向量检索失败时出现。【WorkBuddy 审查 S1 修正】
3. **认证方式**：swagger 全接口 `ApiKeyAuth`；实测无 Key 调 `GET /api/v1/knowledge-bases` → **HTTP 401** `{"error":"Unauthorized: missing authentication"}`。`kb_adapter._headers` 同时携带 `X-API-Key` 与 `Authorization: Bearer`，兼容两种取键方式。
4. **查询接口与返回字段**：`POST /api/v1/knowledge-bases`（列表，取 id/name）；`POST /api/v1/knowledge-search`，请求体字段 `query / knowledge_base_ids / match_count / disable_vector_match`（swagger 与 `client/session.go` 双源核实，MC 使用的四个字段全部真实存在）；响应 `data[]` 含 `content / knowledge_title / knowledge_base_id / score`，与 `_normalize_hits` 取用字段一致。
5. **是否支持按权限检索**：WeKnora 0.9.0 有工作区/知识库共享权限模型（viewer/editor，`my_permission = min(库权限, 组织角色)`），检索范围由 `knowledge_base_ids` 显式限定＋API Key 身份决定。**MC 现状为单一全局 API Key、启动时取全部库 id，无按用户/部门过滤**——「按权限检索」在 MC 侧是待建项（阶段 3 平台化），不是 WeKnora 能力缺失。
6. **连接失败异常返回**：401 为 JSON 错误体（非 HTML）；MC 侧 `health_check` 捕获 `URLError/OSError/ValueError/KeyError` → `connected=False, reason="连接失败（类型名）"`，不回显密钥；`retrieve` 失败逐级降级（混合→关键词→FTS5→空列表本地兜底话术）。行为与代码声明一致。
7. **本机知识库配置**：`rules/kb_config.json` 不存在 → MC 当前知识库检索实际处于「未配置 Key，直接返回空」状态；默认兜底库路径 `D:\AI\WeKnora\WeKnora-main\data\weknora.db`（存在性随 WeKnora 运行状态变化，阶段 1 配置时应实测）。

---

## 八、50 组黄金样本清单与十三字段验收标准（第⑦项）

数据源：`00_共享基线\03_业务口径\` 四张真实母档（只读，未改动）。实测规模：**30 订单**（SO-202611-002…SO-202701-029）、**10 个 BOM sheet×31 行=310 BOM 行**、**55 物料采购属性（03 表 56 非空行中剔除 1 行非物料行后为 55 真实物料，无「汇总」行）**、**56 库存行（55 真实物料＋1 行「汇总」）**、**30 行有效计划（32 非空行=30 有效＋1 行汇总＋1 行「AI生成」；口径判据=「对应订单号=SO-」，项目负责人已裁定按此 30 行严格口径【WorkBuddy 审查 B1 修正·终版】；mom_adapter 现状映射计数 plan_count=31（含 1 行「共 30 个订单排入」汇总伪键，非 SO- 键），阶段 1 补过滤后收敛为 30——严格口径 30 行有效计划的签认结论不变，30 订单全部命中计划开工日期，计算不受口径差影响（伪键不匹配任何订单号）【v2 原位更正】）**——后三处数字为【WorkBuddy 审查 B1/B2 修正】；「汇总」尾行同时确认存在于 02 表且 **mom_adapter 不过滤该行**（只过滤 AI 前缀），会以物料「汇总」（on_hand=0）进入库存表——登记为 R12 阶段 1 前置修正项【WorkBuddy 审查 B2 修正】。既有回归基准锚点：全量导入 822 明细行、最早需求日 2026-11-10、EL-4202/SO-202611-009 需求日 2026-11-14、AL-2005/SO-202611-025 需求日 2026-11-10。

> 口径：预期结果一律以 **v0.7.1 引擎实跑输出为黄金基线**，由项目负责人（业务产品负责人）逐组签认「允许差异」范围后冻结；下表样本 ID 即清单交付。

**A. 正常业务样本（20 组）**

| ID | 场景锚点（真实数据） | 关键断言字段 |
|---|---|---|
| N01 | 全量母档一键导入＋计算 | 30 订单/310 BOM/55 物料/**56 库存行（含 1 行「汇总」，按 55 真实物料口径签认，见 R12）**【WorkBuddy 审查 B1/B2 修正】、822 明细行、最早需求日 2026-11-10、四项自检全 0 |
| N02–N11 | 10 平台各取一单：SO-202611-011（DM-EPS-2601,2500 台,计划开工 2026-11-11）、SO-202611-002（2602,1500,11-19）、SO-202611-005（2605,300,11-19）、SO-202611-009（2609,2500,11-14）、SO-202611-019（2609,500,11-11）、SO-202611-020（2610,500,11-13）、SO-202611-024（2604,800,11-16）、SO-202612-016（2606,2000,12-08）、SO-202612-017（2607,1000,12-03）、SO-202701-028（2608,800,11-25） | 每单核心物料（AL-20xx/ST-30xx/EL-4003 等）毛需求=订单量×单台用量；需求日=计划开工日 |
| N12 | 共用件聚合：ST-3101 被 BOM-2601/02/03/07/10 共用（单台用量 1）、ST-3102 被 2604/05/06 共用、ST-3103 被 2608/09 共用（用量 2） | 同物料多订单按需求日分桶聚合，sources 列全订单号 |
| N13 | AL-2001：毛需求 2500（SO-202611-011）vs 在库 2462＋在途 307 | 本批净需求 0→「无需申购·库存与在途已覆盖」 |
| N14 | EL-4003（BOM-2609 单台用量 1，MOQ 10000/倍数 1，周期 40 天，在库 428/在途 1951）：11-11 批毛需求 500（SO-202611-019）先扣库存 428＋在途 72→本批净 0；11-14 批毛需求 2500（SO-202611-009） | 净需求 **621**（2500−0−1879，在途余量 1879 滚至本批）→下单 10000→order_date=2026-10-05 已过→缺料预警、shortage_days 正确【WorkBuddy 审查 B3 修正：原「121」为忽略跨需求日滚存的静态算法结果，恰是本项目滚存口径要防的错误；其余断言不变】 |
| N15 | AL-2001 三需求日（11-11/11-24/12-21，SO-011/021/202701-001） | 单批 10000 覆盖多日＋carry 滚存链逐行断言（v0.2.0 基准 6,969/7,269 口径复验） |
| N16 | 追溯 AL-2001 | consumed_by_orders 命中 SO-202611-011、SO-202611-021、SO-202701-001，bom_path 正确 |
| N17 | 缺料清单排序 | 按 shortage_days 降序、material_id 升序 |
| N18 | 采购建议排序 | 按最早 order_date 升序 |
| N19 | 四项自检 verify_mrp | 四键全 0 |
| N20 | 5-sheet Excel＋Word 交涉报告 | Sheet2=822 行；交涉清单/重点项（EL-4003、AL-2001、AL-2002）与 v0.7.1 基准一致；AUTHOR=制作者：WorkBuddy |

**B. 边界业务样本（20 组）**

| ID | 场景 | 断言要点 |
|---|---|---|
| B01 | 「不限量」MOQ 物料集（EL-4401/FA-6001/6002/6101/6102/OT-7001/7101/7201/7202/7301/RU-5102） | `num()` 文本占位→0，无下单下限，按缺口原量＋倍数 1 |
| B02 | MOQ=最小送货同值（AL-2001/EL-4003 均 10000/10000） | 双轨同值抬高量不叠加（v0.6.1 补丁口径） |
| B03 | MOQ≠最小送货（ST-3001 600/100、RU-5001 1000/500） | 两轨分别卡批、分别列示 |
| B04 | 倍数取整：AL-2001 mult=50、ST-3101 mult=100、AL-2004 mult=100 | ceil 到倍数；尾差滚存下期 |
| B05 | today==order_date 当天 | 不算缺料（overdue_grace_days=0，严格 `today > order_date`） |
| B06 | today==order_date+1 | shortage_days=1 |
| B07 | 库存行缺失物料 | stock=0、safety=rules 默认 10（无行才用全局默认，有行尊重显式 0） |
| B08 | 在途全额覆盖（EL-4003 二期需求 vs 在途 1951） | use_transit 全额、net=0 |
| B09 | 订单缺计划开工日期 | 回退交货日＋warnings 非空、plan_count 正确（构造：临时副本删 1 行计划，**不改母档原件**） |
| B10 | 同产品双订单同日（SO-202611-005/025 同为 DM-EPS-2605 但 11-19/11-10 异日） | 分日聚合不合并 |
| B11 | BOM 环状引用（构造 ST-A→ST-B→ST-A） | walk 跳过，无死循环 |
| B12 | BOM 深度 11 层（构造链） | MAX_BOM_DEPTH=10 截断 |
| B13 | 浮点尾差（qty_per=0.1×3 类） | `_r` 6 位修正、四项自检仍 0 |
| B14 | 根产品 MPS 行（DM-EPS-2601 出现在明细） | is_product=True、不进采购/汇总清单 |
| B15 | moq_display 格式 | 「10000→10000」类展示串 |
| B16 | 呆滞边界：AL-2006 期末结余 **53 件／12,985 元（53×单价 245）**；1.5% 为**数量比**（53/3447，3447 是净需求数量、非金额） | 不列第三章（carry_ratio_min=0.20）【WorkBuddy 审查 B4 修正：原「3447 元」为金额口径误写，会误导签认人】 |
| B17 | 相对规模门槛：ST-3302（MOQ500/200 vs 净需求 13704，3.6%） | 不入交涉清单（bind_ratio_min=0.10） |
| B18 | 重点交涉：EL-4003 结余金额 ≥200000 | 等级=重点 |
| B19 | MCP `calculate_mrp(today="2026-11-15")` 参数路径 | 与 GUI today 结果一致 |
| B20 | 零数量订单 qty=0 | 毛需求 0，无下单触发 |

**C. 异常业务样本（10 组）**

| ID | 场景 | 断言要点 |
|---|---|---|
| E01 | 订单编号非 SO- 前缀行（01 表内「AI生成」尾行） | 被过滤，不进 orders；**注意**：02 表「汇总」尾行不在此过滤范围——mom_adapter 只过滤 AI 前缀，该行会以物料「汇总」进库存表（R12，阶段 1 前置修正）【WorkBuddy 审查 B2 修正】 |
| E02 | 缺 04-生产计划表.xlsx | `_check_files` FileNotFoundError，提示含缺表名 |
| E03 | 表头行改动 | 解析空→ValueError「母档解析结果为空」 |
| E04 | 日期为文本/非法格式 | `to_date` 异常上抛或按行跳过（计划表行），不崩溃 |
| E05 | 负库存 on_hand<0 | available=max(0,…) 不为负 |
| E06 | 重复物料编码 | upsert 幂等，后写覆盖 |
| E07 | 物料无采购属性行 | 回退 rules 默认（lead 7 天、moq 0） |
| E08 | LLM 未配置/调用失败 | parse_command→help→关键词回退链路可用，计算不受影响 |
| E09 | WeKnora 停机/401 | retrieve→[]→FTS5 兜底→本地话术，不崩溃 |
| E10 | kb_config 关闭（enabled=False） | 直接跳过检索 |

**D. 专项批量规则（单独建立，按物料族）【WorkBuddy 审查 S4 修正：每族补关键断言】**

| 族 | 范围（真实物料） | 关键断言 |
|---|---|---|
| MOQ 跨需求日滚存链 | AL-2001 / EL-4003 / EL-4201 | AL-2001 单批 10000 覆盖三需求日（11-11/11-24/12-21），carry 7269→6969（v0.2.0 基准复验）；EL-4003 11-11 批净 0、11-14 批净 621→下单 10000、抬高 9379 滚存后续；EL-4201 在库 41644＋在途 186 全额覆盖 DM-EPS-2605 三单需求→各批净 0、全链「无需申购」 |
| 最小送货双轨判定 | ST-3xxx 全 20 种 | ST-3001（MOQ 600/最小送货 100）两轨独立：MOQ 卡批、最小送货不卡，分别列示；ST-3601（600/300）小额多批累计被 single_batch 阈值过滤（v0.6.1 补丁口径，不重现 27→9 收敛前误报） |
| 不限量族 | EL-4401、FA-6001/6002/6101/6102、OT-7001/7101/7201/7202/7301、RU-5102（11 种） | MOQ/最小送货文本「不限量」→num()=0，无下单下限；planned_order_qty=缺口原量（倍数 1） |
| 倍数 50/100 族 | AL-2001/2003/2008（50）、AL-2004/2006/2007（100）、ST-3101/3103（100）、ST-3002/3005/3006/3008/3202/3302/3401（50）等 | 所有下单行 planned_order_qty % mult == 0；取整尾差滚入下期 carry_before |
| 长周期加急族 | EL-4003（40 天）、EL-4201/4202（45 天） | order_date 早于 today→缺料预警＋交期风险=已过点/加急（EL-4202/SO-202611-009 需求日 2026-11-14 基准）；下单日倒排=需求日−提前期自然日 |

**《MC核心计算字段与算法验收标准》十三字段口径草案**

| # | 字段 | 口径（v0.7.1 权威定义） | 来源 |
|---|---|---|---|
| 1 | 物料编码 | 母档「物料编码」原值，大小写敏感，SO-/DM-/AL-… 前缀不转换 | mom_adapter |
| 2 | 毛需求数量 | Σ(订单量×单台用量×(1+行损耗率))，损耗率按规则 8=0；按 物料×需求日 聚合，不跨日合并。口径补充：母档行级损耗率恒为 0（mom_adapter 解析时硬编码 scrap_rate=0.0）；rules.json 的 default_scrap_rate=0.02 仅为参数层兜底口径，不参与母档毛需求放大【WorkBuddy 审查 S2 修正】 | explode_orders |
| 3 | 可用库存 | max(0, 在库−安全库存)；安全库存母档恒 0 | calculate_mrp |
| 4 | 在途数量 | 02 表「在途数量」原值；全额视为首期前到齐 | mom_adapter |
| 5 | 净需求数量 | 毛需求−扣库存−扣在途（≥0），满足净需求等式 | lot_sizing |
| 6 | MOQ 取整数量 | 触发下单批次内 max(缺口,MOQ,最小送货) 再按倍数向上取整；**每批一次，不按需求日重复** | _round_qty |
| 7 | 批量结余数量 | carry_after=carry_before+本批下单−本批净需求；滚存下期抵扣 | lot_sizing |
| 8 | 建议采购数量 | Σ各批 planned_order_qty；缺口=0 记 0 并标注覆盖原因 | MaterialSummary |
| 9 | 建议下单日期 | 需求日−提前期（自然日）；仅下单批有值；提前期缺失回退 rules 默认 7 | calculate_mrp |
| 10 | 需求日期 | 04 表计划开工日期（按对应订单号）；缺失回退交货日＋警告 | mom_adapter |
| 11 | 缺料状态 | today>order_date+宽限(0) → shortage=True＋shortage_days | calculate_mrp |
| 12 | 风险状态 | 双基准交期风险＋呆滞（结余占比≥20% 或金额≥5 万）＋交涉等级（params.json 阈值） | export_word/export_report |
| 13 | 计算批次 ID | **v0.7.1 现状仅有 computed_at 时间戳，无批次 ID——缺口**，挂「待阶段 1/2 快照机制」补齐后补定义；**签认时先冻结第 1–12 项，第 13 项随快照机制上线再冻结**【WorkBuddy 审查 S5 修正】 | 待建 |

**附：rules/params.json 交涉风险阈值快照（签认材料，实读自基线文件，MD5 `f1c0f73f…`）【WorkBuddy 审查 S3 修正】**

| 参数 | 值 | 用途 |
|---|---|---|
| single_batch_amount_min | 20000 | 单批最大抬高金额入清单门槛（元） |
| carry_amount_min | 50000 | 期末结余金额入清单门槛（元） |
| key_carry_amount_min | 200000 | 重点交涉结余金额门槛（元） |
| key_repeat_batches | 3 | 重点交涉重复卡批次数 |
| key_repeat_amount_min | 100000 | 重点交涉重复卡批抬高金额合计门槛（元） |
| capital_days_min | 30 | 提前占用资金天数门槛 |
| bind_ratio_min | 0.10 | 相对规模入清单门槛（卡点/净需求） |
| key_bind_ratio_min | 0.25 | 相对规模重点交涉门槛 |
| carry_ratio_min | 0.20 | 呆滞判定结余数量占比门槛（或金额 ≥50,000 元） |

自动差异报告七要素（原版本结果/新版本结果/差异字段/差异数值/是否允许差异/差异原因/审核结论）与「核心计算字段不允许出现未经解释的差异」判定标准，随样本集一并生效。

---

## 九、风险清单、建议改造点与回归测试清单（第⑧项）

### 9.1 风险清单

| # | 风险 | 等级 | 性质 | 控制措施 |
|---|---|---|---|---|
| R1 | **TRAE CN 4000009 工具调用循环（环境风险）** | 中 | **IDE/模型层，非 MC 源码缺陷，不计入结构性缺口** | 换模型续跑已验证正常（第十一节）；阶段 1 实施计划批准前由 TRAE CN 探测、DSH 复核关闭手册表 7.2 第 4 项 |
| R2 | 3 skipped 真实原因（硬编码母档路径）与 CHANGELOG/版本说明「离线 LLM 实调」表述不符 | 中 | 文档口径缺陷 | 阶段 1 起黄金样本回归须先把 `test_mom_adapter_demand_date.py` 的 MOM_DIR 指向 `00_共享基线\03_业务口径`（改动需走批准流程，本阶段未动） |
| R3 | `.verify/mcp_verify.py` 硬编码旧路径 `D:\AI\MC-Agent` | 低 | 环境滞后 | 阶段 1 验收前修正路径（同样走批准） |
| R4 | 版本字符串滞后（pyproject 0.6.1、server.py 0.6.1、README/智能体清单 v0.4.0） | 低 | 文档缺陷 | 阶段 1 提交时统一升 v0.7.1 口径 |
| R5 | 阶段 1 动作①表述与代码事实不符（无既有 tool_calls 解析处） | 高 | 方案口径风险 | 已列第一节第 4 条；实施计划编制时必须按「新增 tool_calls 通道」改写并重新评审 |
| R6 | API Key 明文 JSON 存储 | 低 | 安全基线可接受但不理想 | 保持 gitignore；建议目录权限收紧；日志面已核实无泄露路径 |
| R7 | 静默吞异常（_call_llm→None、_send→pass、save→pass） | 中 | 可观测性缺失 | 阶段 1 agent/audit.py 结构化留痕；本阶段不擅改（红线文件与 llm_adapter 均冻结） |
| R8 | pandas 未使用依赖 | 低 | 包体膨胀 | 阶段 1 评估后移除（需批准，不在禁改清单但属依赖变更） |
| R9 | WeKnora 无按用户权限过滤（单 Key 全库） | 中 | 平台化前置项 | 阶段 3 平台权限体系解决 |
| R10 | TODO-011 打包 GUI 间歇崩溃（0xc0000409 ucrtbase） | 中 | 既有环境项（未闭环留痕） | 维持原判据：新电脑解压验收 |
| R11 | 计算批次 ID 缺失 | 中 | 字段标准第 13 项无锚点 | 阶段 1/2 快照机制补齐前，差异报告以 computed_at＋母档哈希代位；签认先冻结第 1–12 项【S5】 |
| R12 | **mom_adapter 不过滤 02 表「汇总」尾行**：该行以 material_id=「汇总」（on_hand=0/on_order=0）进入库存表，污染物料清单与计数口径（56 库存行=55 真实物料＋1 汇总）【WorkBuddy 审查 B2 修正·新发现】 | 中 | 数据层代码缺陷（真实母档导入时显现；样例 CSV 无此行，92 项回归不覆盖） | **阶段 1 前置修正项**：`api/mom_adapter.py` 补汇总行过滤（走批准流程，本阶段不动）；修正前黄金样本 N01 按 55 真实物料口径签认 |

### 9.2 建议改造点（仅登记，不实施）

1. 阶段 1 四动作按《改造意见》表 5.1 执行，其中动作①按 R5 修正表述为「新增 tool_calls 请求/解析＋arguments 归一化」。
2. 测试环境两处路径（R2/R3）纳入阶段 1 首个可验收小任务。
3. `agent/` 层（tool_registry/executor/audit/degrade）＋`rules/tools.json` 全部新文件，不动既有调用链——与现状「core 零 import 上层」的边界条件兼容（第三节）。
4. 提示词四段 system 文本从源码外置到 `rules/prompts/` 并加版本表（阶段 2）。
5. `api/mom_adapter.py` 补「汇总」尾行过滤（R12），列为阶段 1 前置修正项——黄金样本计数口径与物料清单纯净度依赖此项；04 表「AI生成」行有效性口径**已由负责人裁定为 30 行严格口径（对应订单号=SO-）**，阶段 1 过滤逻辑按此实现即可。

### 9.3 回归测试清单（放行判据）

- 基线回归：`python -m pytest tests -q` → **92 passed / 3 skipped**（本次两轮实跑 10.36s/11.20s 复现，QT_QPA_PLATFORM=offscreen）。
- 3 skipped 处置：R2 路径修正后应转实跑（+3 项真实母档回归），修正前维持 skip 不判失败。
- MCP 通道：`.verify/mcp_verify.py` 九工具 ALL_9_TOOLS_OK（修正 R3 路径后复跑）。
- 导出核查：`.verify/headless_export_verify.py` 真实母档 5-sheet 核查（Sheet2=822 行、最早需求日 2026-11-10）。
- 阶段 1 起叠加：50 组黄金样本（第八节清单）＋五个验收问句（表 5.2）。

### 9.4 禁止修改清单（持续有效）

`core\mrp_engine.py`、`core\models.py`、`rules\rules.json`、`rules\params.json`、`database\` 全部、`ui\export_report.py`、`ui\export_word.py`；另加 `00_共享基线` 全部文件（含四张真实业务母档，只读）。本次审计全程零写入工作区源码（核验脚本与报告均存于工作区外临时目录）。

---

## 十、基线核验实证

| 核验项 | 结果 |
|---|---|
| Git 标签 | `v0.7.1-baseline` → 附注标签指向提交 `90d847f3459befc65042b70c93ab4cffc3c4c54b`，HEAD 同哈希；标签说明「v0.7.1 基线：92 passed / 3 skipped，core 自 v0.2.0 未改」；工作区 `git status` 干净 |
| 上游对应 | 提交说明载明 upstream `c13e282`（GitHub v0.7.1 确认版），与《版本与变更说明》一致 |
| MD5 清单 | `基线文件清单_MD5.csv` 70 行逐行重算：**TOTAL=70 OK=70 DIFF=0 MISSING=0**（含 core/models.py `32f15498…`、core/mrp_engine.py `adfd0e5b…`、ui/llm_adapter.py `bcb28b96…` 等关键件） |
| 回归实跑 | 95 用例收集 = 92 passed + 3 skipped；skipped 明细：`test_mom_adapter_demand_date.py` L117/L144/L156，原因「母档目录不存在：C:\Users\xiaod\Desktop\智能体测试档\WB测试」（见 R2） |
| 源码 zip | `MC智能体_完整源代码_v0.7.1.zip` 内 70 文件，与 MD5 清单行数一致 |

---

## 十一、模型工具调用链探测记录（4000009 实证补充）

1. **发生位置与上下文**：上一任务「MC物料需求计算智能体代码审计」执行提示词 01 第①项（识别语言/桌面框架/目录结构/入口/构建/依赖，输出模块地图与依赖关系）期间，进度 17% 处被 TRAE CN 停止，报「当前模型正在调用同一工具，任务已停止 (4000009)」，界面提示继续执行可能无法取得进展、建议更换模型；当时环境：模型「天翼星辰 Xing4.1」、审批模式「手动审批」、运行位置「本地」。模块地图未及产出。
2. **更换前模型**：天翼星辰 Xing4.1（`Xing4.1-Preview` 兼容接口）。**更换后模型**：本续跑任务运行于非天翼星辰的可用模型（当前会话模型为 **Qwen3.8-Flash**，与报错任务不同）。审批模式「手动审批」、运行位置「本地」、项目指向 `D:\AI\MC-v1.0\10_TRAE工作区\MC-Agent` 三项保持不变。
3. **「复制需求信息」错误现场**：错误码 4000009 及上下文已由项目负责人留存于 `00_共享基线\04_接口核实\阶段0_模型工具调用故障_4000009.txt`（该文件「五、错误现场」小节仍标注待填——本记录可作为其回填内容，但 00_共享基线 属只读区，**由项目负责人自行回填，TRAE CN 未写入**）。
4. **换模型后续跑实证**：本次任务自「识别语言/桌面框架」起步，连续执行了目录勘察、Git 核验、70 项 MD5 逐行重算、两轮 pytest 实跑、母档 xlsx 只读解析、WeKnora HTTP 探测、docx 提取等**多类型工具、数十次调用，未再出现同类工具循环或 4000009**，八项审计要求全部完成——续跑正常推进。
5. **定性（按项目负责人口径）**：① TRAE CN 自身 Agent 工具调用循环/网关层错误，非 MC 源码故障（阶段 0 未改任何代码，4000009 与 `ui\llm_adapter.py` 无关——该文件是 MC 调外部 MaaS 的适配层，与 IDE Agent 工具链分属两层）；② 非基线问题（标签/回归/MD5 三证完好，未重跑重建）；③ 非审批模式问题（手动审批正确，未改自动/完全访问）。
6. **手册表 7.2 第 4 项负向实证登记**：《MC_v0.8.0_分阶段提示词手册与AI协作资料区规范_V1.0》表 7.2 第 4 项「天翼 Xing4.1 兼容接口是否稳定支持 tool_calls｜TRAE CN 探测、DSH 复核｜阶段 1 实施计划批准前」——4000009 构成该项**负向实证**（该模型在 IDE Agent 工具调用链上出现重复调用同一工具的循环并被网关拦截）。**该项状态：已取证、未关闭；关闭路径：阶段 1 实施计划批准前由 TRAE CN 完成探测、DSH 复核确认后方可关闭。** 同时注意：此实证针对 IDE 层工具调用，不直接等同于 MC 内部 MaaS 兼容接口的 tool_calls 行为（MC 现状根本未使用 tool_calls，见 R5），两问句须分开探测，不得混用结论。
7. **边界重申**：TRAE CN 的 Agent 工具调用（IDE 层）≠ 阶段 1 要建的「MC 内部大模型→MC 自身能力」工具注册中心；阶段 1 四动作（llm_adapter arguments 归一化、tool_registry 与 tools.json、executor 与 audit、_send 改走执行器）本阶段一律未实施。更换模型属环境调整，不计入代码变更。

---

## 十二、审计结果说明（非程序员版）

这次检查可以打个比方：我们把这套「算物料」的软件当作一间已经装修好的车间做了一次全面盘点。**第一，车间没有被损坏**——我们给车间里 70 样东西逐一拍了「指纹」（文件校验码），和封存档案完全对得上；70 多项自动质检全部通过，和封存时的成绩一模一样。之前那次报错，是「检查用的手电筒」没电了（AI 助手软件自己卡住了），不是车间的问题，换了手电筒后这次一口气把活干完了。**第二，车间的分层是清楚的**——真正算数的那台机器（计算引擎）从 12 月 21 日定型后一行没动过，界面上的每个数字都来自它，聊天的大模型只负责「听懂人话、转述结果」，碰不到算数，这一点在代码里能逐行验证，很扎实。**第三，缺的东西只有一件**——目前 AI 助手想查什么只能靠几句固定台词，我们还没有给它建一本「能力菜单」让它按规矩自己点单（查库存、算需求、看知识库各是一条条登记在册的受控入口）。这正是下一步要补的唯一大洞，其余多是「已经做了但没登记造册」的管理活。**第四，本地知识库（WeKnora）已经核实清楚**——它真实装在本机、版本 0.9.0、开着门、认钥匙，怎么查、查不到怎么办都实测过，没有凭空编造。**第五，我们按厂里四张真实表（30 张订单、310 行 BOM、55 种物料）拟好了 50 组「考题」和 13 项「判分标准」的草稿**，等负责人确认后就能当以后每次改动的验收尺子。整个过程我们一个字都没改车间的代码，现在把报告交上来，等负责人点头，才会开始下一步。

**v2 补充说明**：这是经架构审查（WorkBuddy）退回后的修正稿。我们按原始表格重新数过并改正了几处数字——生产计划表和库存表的行数、一种电机（EL-4003）的缺料数量（原来按「每期各算各的」旧思路写成 121，正确滚存口径是 621，这个错恰好是这套软件专门要防的）、还有一种铝壳（AL-2006）呆滞判断里「件」和「元」混写的问题。同时新发现一个小毛病：库存表最底下的「汇总」行会被程序误当成一种物料记进去，已登记为下一步开工前必须先修的项目。以上修正都标了出处，方便复核。

---

*报告完（v2，含 WorkBuddy 审查 B1–B4/S1–S5 全部修正；B1 生产计划口径已由负责人裁定为 30 行严格口径，无遗留开放项）· 阶段 0 闸门：本报告 → 提示词 02（WorkBuddy 复核修正项）→ 提示词 03（DSH 独立复核）→ 三份齐签放行单。TRAE CN 已停止，不自行进入阶段 1。*
