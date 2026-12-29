# MC 智能体 v0.9.0（阶段 2：记忆四状态 / 多模型 / 降级状态机 / 审计双视图 / 提示词版本 / 计算批次）实施计划

> 编制：TRAE CN（AI 编码工程师）｜ 日期：2026-12-25 ｜ 状态：**待批准后执行**
> 修订记录：v1.0 初稿（8 项待拍板）→ v1.1 落负责人八项裁定 → **v1.2 并入 DSH 阶段 2 复核报告 22 条补例（S1-S22）与机器化门禁判据（DSH复核_阶段2测试计划与提交门禁跟踪报告_20261225）**
> 依据：《制造业智能体开发计划与MC智能体改造意见_V1.0》（L0-L4 降级原则、字段 13 口径、可观测性 request_id 要求，已实读原文）、DSH 阶段 1 验收报告（放行 HEAD dd30d8a，差异 D1/D2/D3）、提示词 10
> 主线口径（方案文档原文）：阶段 2 多为「已实现但未纳入统一治理」——补缺口 + 纳管 + 抽公共平台，不重做。

**给非技术同事的一句话说明**：阶段 1 让模型"会查"了；阶段 2 让系统"管得住"——记忆分四种状态不再乱记乱用，模型坏了能自动换备用，任何模块故障按 L0-L4 分级处置不崩软件，工具调用日志用户在界面里能看，提示词集中管理带版本，每次计算有批次号支撑自动差异报告。核心计算引擎依旧一个字节不动。

**保护级别**：P0 禁区（core\mrp_engine.py、core\models.py、rules\rules.json、rules\params.json、ui\export_report.py、ui\export_word.py；database\ 既有表结构仅允许加列）；P1 高保护（最小 diff+全量回归）；P2 中保护（可结构性新增，既有行为不变）；P3 低保护（新建文件）。

---

## ① 文件变更计划

### 第〇组：阶段 1 收口项（D1/D2/D3，前置小任务，逐个独立验收）

| 文件 | 动作 | 改动要点 | 保护级别 |
|---|---|---|---|
| `agent\audit.py`、`agent\executor.py`、`tests\test_audit.py`、`tests\test_executor.py` | 修改（D1） | log_call 增 `request_id` 参数并写入 entry（第 7 字段）；executor.run 入口用 stdlib `uuid4().hex[:12]` 生成单轮请求 ID，贯穿该轮全部工具调用；测试断言同轮多条日志 request_id 一致 | P3/P2 |
| `tests\test_executor.py` | 追加（D2） | 标量畸形参数显式用例：`top_k="5000"`（字符串→E_SCHEMA）、`query=123`（int→E_SCHEMA）、`turns=1.5`（float→E_SCHEMA）；断言 handler 零执行 | P3 |
| `D:\AI\MC-v1.0\00_共享基线\06_阶段交付回收\Mc阶段1实施计划_工具调用中心_v0.8.0_20261225.md`、新建 `阶段1差异收口记录_20261225.md`、`.verify\headless_export_verify.py` | 文档级（D3） | ①C6 提交说明缺 description 引用、②C8 超范围（chat_assistant.VERSION 同步一行）——不改写 git 历史，登记入收口记录；③计划文档「B6 假 Key 断言在 test_audit」修正为实际归属（test_llm_adapter_tools/test_executor）；④核查脚本把四锚点显式化：补 N14 净需求=621、N15 carry 7269→6969、B16 期末结余 53 件/12,985 元三条断言（现仅自检全 0+10,000 基准间接覆盖）。**四锚点断言归属（DSH 未闭环项 3 落定）：headless 脚本（15→18 项），tests 不重复加** | P3 |

### 第一组：阶段 2 主体（按依赖序 ⑥→⑤→①→②→③→④）

| 文件 | 动作 | 改动要点 | 预计影响 | 保护级别 |
|---|---|---|---|---|
| `database\db.py` | 修改（⑥，仅加列） | calculation_history 增 `batch_id TEXT DEFAULT ''`：SCHEMA_SQL 加列（新库）+ 沿用 materials 表既有 `PRAGMA table_info → ALTER TABLE ADD COLUMN` 迁移模式（旧库）；**迁移前自动备份** mc_agent.db → `.bak_批次列迁移前`（可恢复性要求） | 企业数据表结构变更——本阶段唯一红线边缘动作，必须备份+回归 | **P1** |
| `database\repository.py`、`api\service.py` | 修改（⑥） | save_calculation 增 batch_id 形参入 INSERT；service.calculate_mrp 生成批次 ID（规则待拍板，建议 `MCB-YYYYMMDD-HHMMSS-三位序号`）并随返回值暴露；history 查询接口回传 batch_id。注意：MRPResult 在 core\models.py（P0）——**批次号不进 MRPResult**，走 service 层旁路 | 落库链路；引擎返回对象不动 | P1 |
| `.verify\diff_report.py` | 新建（⑥） | 自动差异报告：输入两个 batch_id → 读 result_json 逐字段比对 → 按 DSH 七项模板输出（原值/新值/差异字段/差异数值/是否允许差异/原因/结论）；核心计算字段非零差异即判失败 | 新脚本 | P3 |
| `rules\prompts\`（目录新建） | 新建（⑤） | 四段 system 文本外置：`parse_command.md`、`interpret_result.md`、`executor_fallback_contract.md`、`executor_native.md` + `manifest.json` 版本表（key/version/file/sha256/updated_at/生效说明）；内容逐字迁移自 v0.8.0 源码，不改一词 | 纯数据 | P3 |
| `agent\prompt_loader.py` | 新建（⑤） | `get_prompt(key)`：读 manifest+文件，sha256 校验；任何失败回退内置默认文本（内置文本保留为兜底常量，行为下限不变） | 新文件 | P3 |
| `ui\llm_adapter.py`、`agent\executor.py` | 修改（⑤） | 四段文本改经 prompt_loader 取用（各 2-3 行），内置原文降级为 `_DEFAULT_*` 常量 | 加载方式变、内容不变；127 项测试不减少 | P2 |
| `ui\chat_assistant.py` | 修改（①，分两笔） | ChatMemory.facts 每条增 4 字段：`status`（temp 临时/pending 待确认/confirmed 已确认/expired 已过期）、`source`（用户明说/对话推断/导入）、`confirmed_by`、`valid_until`（空=永久）；`add_fact` 冲突检测：同类别近义冲突（关键词重叠度）→ 旧条转 pending 复核、新条默认 pending 待用户确认；`_load` 兼容旧格式（缺字段→补默认，默认态待拍板）；save 增 `schema:"v2"`；`_memory_command` 增「确认那条/忘掉过期的/哪些还没确认」指令；answer_chat 注入上下文只取 confirmed 且未过期条目（temp/pending 可见但标注状态）。**answer_chat 主流程与既有精确匹配分支不动** | 对话记忆核心，test_chat_assistant 既有用例必须全过 | **P1** |
| `ui\llm_adapter.py` | 修改（②） | 配置 v2：providers 数组（id/model/base_url/api_key、capabilities{tool_calls,streaming}、enabled、priority）+ active 指针；`_load_config` 兼容旧单模型格式自动转 providers[0]；`probe_capabilities(provider_id)` 一次性探测（带 tools 请求验 tool_calls、stream=True 验 SSE），结果写回配置且允许人工覆盖——**探测通过才把 executor.NATIVE_TOOLS_VERIFIED 置 True（阶段 1 挂起项一并收口）**；调用失败自动按 priority 切备用（L1 通路，状态机事件上报） | 模型接入核心；`_call_llm`/`call_with_tools` 签名向后兼容 | **P1** |
| `rules\llm_config.json`（gitignore 内） | 格式升级说明 | 不进 git；提供 `rules\llm_config.example.json`（P3 新文件）示范 v2 结构 | 配置文档 | P3 |
| `api\server.py` | 修改（②） | 增 `POST /api/chat/stream`：SSE（`text/event-stream`，FastAPI StreamingResponse，stdlib 生成器 yield `data: {...}\n\n`）；仅转发对话通路，不碰计算接口 | REST 面新增，既有 11 接口不动 | P2 |
| `agent\degrade.py` | 新建（③） | L0-L4 状态机（方案文档原文口径）：L0 正常；L1 模型降级（切备用/停 AI 任务，计算继续）；L2 知识库降级（问答检索暂停，其他继续）；L3 工具降级（单工具失败不影响其他）；L4 引擎异常（立即停本次计算、保留输入快照与错误日志、可继续普通聊天、**禁止输出未经验证的采购建议**）。事件入口 `report(event, detail)`，含恢复探测；状态变化写审计日志（带 request_id） | 新文件，替代散落回退的"决策中枢" | P3 |
| `ui\main_window.py` | 修改（③+④，分笔） | ③：`_send`/`_interpret_and_say`/`_run_menu` 异常分支改经 degrade 上报并取分级处置（行为下限=v0.8.0：L1→关键词/本地通路、L4→中止+禁建议）；状态栏增 L0-L4 徽标（QLabel，降级红字）；④：菜单「工具→运行审计日志」只读对话框（表格：时间/request_id/工具/状态/错误码/耗时；无删除无导出；数据源 agent.audit.read_recent） | GUI 行为点，diff 分笔控制 | **P1** |
| `agent\audit.py` | 修改（④） | 增 `read_recent(limit=200, status=None, tool=None)`：只读解析 JSONL、容错坏行、截断展示；写入侧不动 | 读侧扩展 | P3 |
| `ui\chat_assistant.py` 或新建 `ui\memory_panel.py` | 待拍板（①） | 记忆管理界面（四状态列表+确认/过期操作）是否本阶段做——**默认不做**（界面承载归待确认项） | — | P3 |
| `CHANGELOG.md`、`pyproject.toml`、`api\server.py`、`README.md`、`智能体清单.md`、`ui\chat_assistant.py(VERSION)` | 收尾 | 版本统一 v0.9.0；CHANGELOG 记六动作+三收口；清单增记忆状态机/降级/审计视图模块行 | 文档 | P2 |

**明确不动**：P0 禁区；`agent\tool_registry.py`/`rules\tools.json`（三件元工具面不变，request_id 在 executor 层注入）；`mcp_server\`。

## ② 测试计划

**回归基线（每笔提交四项一票否决，机器化判据按 DSH 报告第四节固化）**：
1. 本机原生 `pytest tests -q`：**collected≥127 且 failed=0**（从输出解析计数；只增不减）；
2. 四锚点直算全中：N14 净需求=621、N15 carry 7269→6969、B16 期末结余 53 件/12,985 元、AL-2001/EL-4003 单批 10,000；
3. `ALL_9_TOOLS_OK` + `ALL_EXPORT_CHECKS_OK`（D3 后 18 项）；
4. 红线命令口径：`git diff --name-only dd30d8a..HEAD -- core/mrp_engine.py core/models.py rules/rules.json rules/params.json ui/export_report.py ui/export_word.py` **输出为空** + database 既有列零改动（PRAGMA 比对）。
任一项不过即 revert 该笔。

**DSH 补例并入（S1-S22，随归属提交带入，不新增提交笔；硬指标原文见 DSH 报告第三节）**

| # | 补例 | 归属 | 判定硬指标 |
|---|---|---|---|
| S1 | 旧记忆迁移默认态=已确认（**点名项**） | C4 | 旧格式 mem.json 加载后每条 status=="confirmed"、source=="v0.8.0 迁移"、migrated_at 非空、facts 条数无损 |
| S2 | 非法状态迁移负例 | C4 | expired→confirmed、confirmed→temp 被拒（明确文案，状态不变） |
| S3 | confirmed_by 边界（裁定②） | C4 | 有 profile「称呼」自动取该值；无则留空且输出标「未确认」，不编造 |
| S4 | 冲突检测负例（防误伤） | C4 | 同类别关键词零重叠两条并存，第一条仍 temp 不误转 |
| S5 | 「哪些还没确认」指令口径 | C5 | 清单仅含 temp/pending，confirmed/expired 不出现 |
| S6 | schema v2 幂等 | C5 | save 写 schema=="v2"；二次加载条数不变、无重复迁移 |
| S7 | 无 Key 探测不触发（**点名项**） | C6 | api_key 空→probe 返回 E_LLM_NOT_CONFIGURED 前置拒绝；配置未写回；审计无探测留痕 |
| S8 | 配 Key 手动触发留痕（**点名项**） | C6 | 探测成功→capabilities 写回配置；审计留痕带 request_id；**NATIVE_TOOLS_VERIFIED 仍为 False（仅人工置位）** |
| S9 | priority 全失败终态 | C6 | 主备均 mock 失败→degrade 上报 L1；executor.run degraded==True |
| S10 | L4 快照 10 份滚动清理（**点名项**，裁定⑦） | C8 | 连续 11 次 L4 快照后 `Logs\snapshots\` 恰留 10 份、最旧被清 |
| S11 | L3/L2 处置动作断言 | C8 | L3 单工具失败另一工具同轮仍成功；L2 检索返回降级文案而计算菜单可用 |
| S12 | v0.8.0 降级通路兼容复跑 | C8 | test_llm_unavailable_degrades、test_chat_llm_failure_falls_back_without_crash 等既有降级用例全过 |
| S13 | request_id 格式与跨轮唯一 | P1 | 匹配 `^[0-9a-f]{12}$`；同轮一致；相邻两轮不同 |
| S14 | request_id 向后兼容 | P1 | 直接 log_call 不传 request_id 不抛异常，字段为 None/缺省 |
| S15 | D2 错误可定位 | P2 | 三畸形用例 E_SCHEMA 信息含字段名与期望类型（"top_k"+"integer"） |
| S16 | D2 bool 边界 | P2 | top_k=True 被拒 E_SCHEMA、handler 零执行（防 bool 混入 integer） |
| S17 | batch_id 格式正则（**点名项**） | C1 | 落库值匹配 `^batch_\d{14}_[0-9a-f]{8}$` |
| S18 | 短哈希溯源（**点名项**） | C1 | 同母档两次计算短哈希相同；任一母档副本改动后短哈希变化 |
| S19 | 无母档通路批次号不为空 | C1 | 英文样例/直接库路径 batch_id 非空，短哈希取库内四表内容摘要 |
| S20 | 迁移备份存在性 | C1 | `.bak_批次列迁移前` 存在；迁移前后 calculation_history 行数一致 |
| S21 | 批次号不进 MRPResult | C1 | MRPResult 无 batch_id 属性（P0 保护断言）；经 service 旁路暴露 |
| S22 | 红线机器化门禁 | 每笔 | 上文回归基线第 4 条命令口径 + collected≥127/failed=0 解析判据 |

四项点名缺口闭合对照：迁移默认态→S1；无 Key 探测不触发+配 Key 留痕+不自动置位→S7/S8；L4 快照滚动清理→S10；batch_id 格式与溯源→S17/S18。

| 新文件/追加 | 来源用例 | 断言要点 |
|---|---|---|
| `tests\test_audit.py` 追加 | D1 | 同轮多工具 request_id 一致；entry 7 字段齐全；read_recent 过滤/坏行容错 |
| `tests\test_executor.py` 追加 | D2 | "5000"→E_SCHEMA、query=123→E_SCHEMA、turns=1.5→E_SCHEMA，handler 零执行 |
| `tests\test_memory_states.py` | 阶段 2① | 四态迁移合法路径（temp→pending→confirmed→expired）；冲突检测触发转 pending；旧格式 JSON 兼容加载补默认；answer_chat 只注入 confirmed 未过期；valid_until 过期判定 |
| `tests\test_llm_providers.py` | 阶段 2② | 旧单模型配置自动迁移；active 切换生效；主 provider 失败自动切备用（mock）；probe_capabilities 三态（支持/不支持/不可达）mock；**Key 零回显**（B6 口径延续） |
| `tests\test_llm_stream.py` | 阶段 2② | mock SSE 行流→回调增量正确；中断/坏行不崩溃；REST /api/chat/stream 返回 text/event-stream（fastapi TestClient） |
| `tests\test_degrade.py` | 阶段 2③ | 各事件→级别映射；L4 后采购建议输出被禁（B9 口径复验）；恢复探测回 L0；状态变化落审计（带 request_id）；**LLM/KB 故障时计算通路仍可用**（L1/L2 语义） |
| `tests\test_prompt_loader.py` | 阶段 2⑤ | manifest 校验、sha256 不符回退内置、四段文本与 v0.8.0 逐字一致（防漂移断言） |
| `tests\test_batch_snapshot.py` | 阶段 2⑥ | 旧库文件迁移加列不丢数据；batch_id 落库可查；diff_report 对同批次零差异、构造差异正确判"不允许差异" |
| 手工验收 | DSH A1-A5 复验 + 阶段 2 新增 | 五问句回归；审计视图打开/过滤；状态栏徽标随断网变化；配 Key 后流式与真实工具链路（含 NATIVE_TOOLS_VERIFIED 切换复验） |

## ③ 依赖评估

**不新增任何依赖**（硬约束）。现有面已够：uuid/json/re（stdlib，request_id、SSE 解析）；requests `stream=True`（SSE 客户端）；FastAPI `StreamingResponse`（REST SSE，fastapi 已在列）；sqlite `ALTER TABLE ADD COLUMN`（db.py 已有先例模式）；PySide6 表格/对话框（审计视图、状态栏）。流式在 GUI 若走 QTimer 增量刷新亦为 PySide6 原生。阶段 1 已知限制「手写三档 Schema 校验」如需升级轻量校验库——属本计划禁止项，继续留档阶段 3 评估。

## ④ 风险与回退

| 风险 | 概率/影响 | 缓解 | 回退 |
|---|---|---|---|
| DB 加列迁移损坏企业库 mc_agent.db | 低/高 | 迁移前自动备份 `.bak_批次列迁移前`；迁移逻辑幂等（PRAGMA 判列再 ALTER）；test_batch_snapshot 用旧库副本实跑 | 恢复备份文件；revert 该笔 |
| chat_assistant 四状态改造引发对话回归 | 中/中 | 存储层向后兼容读、主流程不动、分两笔（存储层→指令接线）；既有 test_chat_assistant 全过为闸 | 单笔 revert，回 v0.8.0 记忆格式 |
| Xing4.1 不支持 SSE / 流式界面体验差 | 中/中 | capabilities 探测先行（同 tool_calls 流程）；不支持则 streaming=false，REST 端点保留、GUI 不启用；承载方式待拍板 | 流式独立一笔 revert |
| 降级状态机接线面广引入 GUI 回归 | 中/中 | 状态机只做"决策记录+分级建议"，各调用点保留 v0.8.0 原回退为下限；分笔接线（先旁路上报不改行为，再切处置） | 旁路阶段可直接 revert 不损功能 |
| 多 provider 配置迁移破坏现网单模型配置 | 低/高 | `_load_config` 双格式兼容 + 专项用例；llm_config.json 本就不入库 | revert |
| 提示词外置后内容漂移 | 低/中 | 逐字迁移+sha256+「与 v0.8.0 一致」防漂移断言；加载失败回退内置 | revert（内置文本始终在） |
| **总回退** | — | 标签 `v0.8.0`（dd30d8a）为回退锚点；每笔独立可 revert；阶段 2 完成打 `v0.9.0` | — |

## ⑤ 提交拆分（11 笔，顺序即依赖序）

| # | 内容 | 可验收判据 | 提交说明示例 |
|---|---|---|---|
| P1 | D1 request_id | pytest 129+；同轮 ID 一致断言；**S13/S14** | `fix(D1): audit 补 request_id（调用方生成，阶段1验收差异④收口）` |
| P2 | D2 标量畸形用例 | 新用例全过；**S15/S16** | `test(D2): executor 补 int/float/字符串标量与 bool 畸形参数显式用例（E_SCHEMA 零执行）` |
| P3 | D3 文档收口+四锚点显式化 | headless **18 项** PASS（四锚点断言归属=headless 脚本，tests 不重复） | `docs(D3): 阶段1差异收口记录+计划文档修正+核查脚本显式化四锚点断言` |
| C1 | ⑥ 批次 ID+加列迁移+备份 | 旧库副本迁移无损；batch_id 可查 | `feat(v0.9.0): calculation_history 加 batch_id 列（迁移前自动备份，字段13口径）` |
| C2 | ⑥ diff_report 脚本 | 同批次零差异/构造差异判对 | `feat(v0.9.0): 新增 .verify/diff_report 按批次自动差异报告（DSH 七项模板）` |
| C3 | ⑤ 提示词外置 | 四段逐字一致断言+回退用例 | `refactor(v0.9.0): 四段 system 文本外置 rules/prompts 并建版本表（sha256 校验，内置兜底）` |
| C4 | ① 记忆四状态存储层 | 迁移/冲突/兼容用例 | `feat(v0.9.0): ChatMemory 四状态+来源/确认人/有效期+冲突检测（旧格式兼容）` |
| C5 | ① 记忆指令接线 | 确认/过期指令用例；A4 回归 | `feat(v0.9.0): 记忆确认指令与上下文注入按状态过滤` |
| C6 | ② 多 provider+**手动探测按钮（裁定⑥）** | 迁移/切换/探测用例；按钮留痕；NATIVE 仅人工置位 | `feat(v0.9.0): llm_adapter 多模型 providers+手动 capabilities 探测按钮（表7.2第4项关闭同批）` |
| C7 | ② 流式：**REST SSE + 界面伪流式打字机（裁定④）** | mock 流+REST 用例；真流式不承诺 | `feat(v0.9.0): 流式输出 REST /api/chat/stream（requests stream）+ GUI 伪流式动画，真流式列后续版本` |
| C8 | ③ 降级状态机+接线 | test_degrade；L4 禁建议；状态栏徽标 | `feat(v0.9.0): L0-L4 降级状态机统一回退通路（散落 try/except 收编，行为下限 v0.8.0）` |
| C9 | ④ 审计双视图 | read_recent+GUI 手工核查 | `feat(v0.9.0): 审计日志只读界面视图（request_id 列，无删除无导出）` |
| C10 | 收尾 | 全量门禁+版本 v0.9.0 四处+CHANGELOG | `chore(v0.9.0): 版本串统一 v0.9.0+CHANGELOG+清单登记，打标签 v0.9.0` |

## 六、已知限制（延续登记）

1. Schema 校验仍为手写三档（阶段 3 评估轻量方案，需另行批准）。
2. 阶段 1 预算参数沿用（步数 4/10s/30s/<6），本阶段按真实调用数据评估调整。
3. 记忆管理独立界面默认不做（待确认项 5）。

## 〇、负责人八项裁定落点（2026-12-25，待确认项清零）

| # | 裁定 | 计划落点 |
|---|---|---|
| ① | 批次 ID **含母档指纹短哈希（8 位）**，格式 `batch_YYYYMMDDHHMMSS_<8位短哈希>`，支撑差异报告「哪一步、哪张母档、哪个规则」溯源 | C1 按此固化：短哈希=四张母档文件按文件名排序后的合并 MD5 前 8 位；无母档通路（英文样例/直接库计算）取库内四表内容合并摘要前 8 位，不留空 |
| ② | 确认人自动取 profile「称呼」；无 profile 留空并标「未确认」，不编造 | C4/C5 实现按此 |
| ③ | 旧记忆迁移视为**已确认**（历史已生效事实），逐条标注迁移时间与来源，不静默丢弃 | C4 迁移逻辑：status=confirmed、source="v0.8.0 迁移"、migrated_at 时间戳；用例断言条数无损 |
| ④ | 流式：后端先做 REST SSE（requests stream 能力），界面 **c 伪流式（打字机动画）起步**；真流式增量渲染列后续版本，本阶段不承诺 | C7 范围收窄为：REST /api/chat/stream + main_window 打字机动画（零协议风险）；PySide6 真流式移出阶段 2 |
| ⑤ | 记忆管理独立面板不做，列 v1.0 平台化阶段 | 已从本计划剔除（原「待拍板」行删除）；本阶段记忆仅对话指令管理 |
| ⑥ | capabilities 探测**手动按钮起步**（不启动自动探测）；配 Key 后手动触发并留痕，与表 7.2 第 4 项关闭同批 | C6 增 main_window 小改：设置菜单「检测模型能力」按钮→probe_capabilities→结果写配置+审计留痕；NATIVE_TOOLS_VERIFIED 仅探测通过后人工置位 |
| ⑦ | L4 快照 `Logs\snapshots\` 保留 10 份，超出滚动清理 | C8 实现按此；用例断言第 11 份触发清理最旧 |
| ⑧ | 配 Key 后 A1-A5 复验与真实链路归档**不排本阶段编码计划**——配 Key 后 30 分钟内执行（与 ⑥ 同批） | 计划内保持挂起登记，不产生提交 |

**执行注意（裁定 ⑥ 衍生）**：探测按钮（C6）、打字机动画（C7）、降级状态栏（C8）、审计视图（C9）均触 `ui\main_window.py`——遵守「禁止并行修改同一核心文件」，四笔严格串行、每笔独立 revert。

**本计划待批准后执行。**

