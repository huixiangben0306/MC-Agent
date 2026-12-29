# CHANGELOG - MC 物料需求智能体

## [0.8.0] - 2026-12-25

### 新增（阶段 1：模型侧工具调用中心——消除「答非所问」架构根因）
- **ui/llm_adapter.py**：新增 `call_with_tools` 工具调用通道（payload 增 `tools`/`tool_choice`，解析 `choices[0].message.tool_calls`，`arguments` 归一化 dict/list→JSON 字符串、None→`{}`，支持 `prior_messages` 多轮循环）；既有 `parse_command`/`interpret_result` 零改动（审计 R5：v0.7.1 全文本无 tool_calls 解析处，本项为**新增**而非修复）
- **agent/tool_registry.py + rules/tools.json**：只读元工具注册表——`get_runtime_info`（读真实配置与 `health_check()` 实测，只报 Key 有无、绝不回显）、`search_knowledge_base`（WeKnora 实测连通→FTS5 只读兜底→如实 none）、`get_conversation_context`（复用近期轮次与引擎结果摘要，禁重算）；每项含 description/输入输出 Schema/权限级别（一期仅 read_only）/超时 10s/错误码
- **agent/executor.py**：白名单校验（B4/B5）→ 手写三档 Schema 校验（type/required/enum，B3 拒绝零执行）→ 结构化错误回模型 → 预算收口（最大步数 4、单工具 10s、单轮总时长 30s、单轮调用 <6 次，负责人裁定值）；默认提示词降级通路（Xing4.1 原生 tools 探测待 Key 配置后补跑，放行单表 7.2 第 4 项），原生通路代码就绪、`NATIVE_TOOLS_VERIFIED` 开关切换
- **agent/audit.py**：追加式 JSONL 审计（`Logs/tool_audit.jsonl`，gitignore、不分发、写失败不阻断、参数摘要截断脱敏）；界面查看入口归 v0.9.0
- **ui/main_window.py**：`_send()` 对话分支（chat/help）改走执行器，异常/降级回退 v0.7.1 本地通路；五个业务动作（calculate/shortage/purchase/trace/word_report）保留 `parse_command` 旧路径（负责人裁定保守方案，数值仍全部来自本地引擎）
- 红线保持：LLM 不参与任何数值计算；模型身份/知识库状态一律读真实配置与实测，禁猜测

### 修正（阶段 0 放行单前置项）
- **R2**：`tests/test_mom_adapter_demand_date.py` `MOM_DIR` 改指 `00_共享基线\03_业务口径`，3 skip 转实跑
- **R3**：`.verify/mcp_verify.py` 路径改指基线检出，实跑 `ALL_9_TOOLS_OK`
- **R4**：版本串统一（收尾随本版升 v0.8.0）
- **R12**：`api/mom_adapter.py` 过滤 04 表「汇总」伪键行（对应订单号=「共 30 个订单排入」）与「AI生成」尾注行、02 表「汇总」伪行；严格口径 plan_count=30、库存=55；四锚点回归全中（621 / 10000 / 7269→6969 / 53 件 / 12,985 元 / 自检全 0）

### 测试
- 127 项全绿（0 skipped）：新增 `test_llm_adapter_tools.py`（10）、`test_tool_registry.py`（6）、`test_executor.py`（11）、`test_audit.py`（3）、R12 回归（2）
- DSH 阶段 0 用例覆盖：B1-B6、B9 自动化；A1-A5、B7、B8 需实环境（LLM/WeKnora）手工验收

## [0.7.1] - 2026-12-24

### 修正（作者署名改为实际制作者 WorkBuddy）
- 用户明确「制作者不是智能体本身，是 WorkBuddy」，并要求所有输出表格或 Word 均备注制作者，列入长期记忆
- **ui/export_report.py**：`AUTHOR` 改为「制作者：WorkBuddy」；Sheet1 作者行、5 个 sheet 打印页脚、工作簿属性 `creator` 全部同步
- **ui/export_word.py**：新增统一 `AUTHOR` 常量，封面署名与文件属性 `author` 均为「制作者：WorkBuddy」；`_VERSION` 同步 v0.7.1
- **ui/chat_assistant.py**：口径知识库「作者署名规范」同步为 WorkBuddy；`VERSION` 同步 v0.7.1
- **ui/main_window.py**：窗口标题与 Word 默认文件名同步 v0.7.1
- **tests/**：更新署名断言并新增「Word 与 Excel 作者常量一致性」「文件属性作者」确定性校验

### 测试
- 92 项全绿（含新增一致性断言），3 skipped 为离线 LLM 实调用例

## [0.7.0] - 2026-12-24

### 新增（自由对话 + 本地 WeKnora 知识库检索）
- **ui/chat_assistant.py 重构**：从「本地关键词抢答」改为「精确本地确定性 + 大模型自由对话」
  - 收窄日期、模型元信息与知识库状态的匹配模式，消除「连接」这类宽泛词吞掉所有问句的问题；截图中的「你连接了本地的 weknora 知识库吗？」实测如实回答 7 个知识库与检索模式
  - 口径规则知识库从固定抢答改为 RAG 上下文注入，回答由大模型自然组织；大模型不可用时回退固定规则文本
  - 引入多轮对话历史（`ChatMemory.recent` 最近 6 轮进入 OpenAI messages），对话具备上下文连贯性
  - 知识库连接状态由 `health_check()` 实测后回答，并检测 Ollama 是否在线以说明当前检索模式
- **ui/kb_adapter.py 新建**：本地 WeKnora Lite 知识库检索适配器
  - 实测接口 `POST /api/v1/knowledge-search`，只取检索片段、不调用 WeKnora 的 LLM 生成，不参与数值计算
  - 混合检索优先，Ollama 不可用时自动降级关键词检索，并加业务词相关性门槛过滤噪声；服务离线时只读 SQLite FTS5 兜底
  - 检索片段作为【知识库检索】注入对话大模型，回答标注「（来源：库名 / 文档标题）」
  - 配置 `rules/kb_config.json` 已加入 `.gitignore`，密钥不入库、不进安装包、不回显
- **ui/llm_adapter.py**：`_call_llm` 支持 `history` 多轮消息，temperature 随历史放宽至 0.2
- **ui/main_window.py**：版本升 v0.7.0，初始引导语与输入提示更新；`MC智能体.spec` 显式纳入 `ui.kb_adapter`
- **tests/test_kb_adapter.py 新建、tests/test_chat_assistant.py 扩充**：+6 项知识库适配器测试与多轮/检索上下文断言，单测与本机 WeKnora 服务隔离
- **分层铁律不变**：大模型不参与任何数值计算、不修改或编造 MRP 数值；`core/mrp_engine.py` 一行未改

### 测试
- 83 → 92 项全绿（3 skipped 为离线 LLM 实调用例）

## [0.6.2] - 2026-12-24

### 新增（对话智能与长期记忆——分层铁律不变）
- **ui/chat_assistant.py 新建**：本地确定性优先的对话层
  - 日期时间：由本机时钟给出「今天几号／星期几／当前时间」，绝不让大模型猜测
  - 模型元信息：只读 `rules/llm_config.json` 的 model 与 base_url，只回答密钥「已配置／未配置」，绝不回显密钥
  - 口径规则知识库：滚存链、双轨判定、需求日口径、呆滞阈值、作者署名、计算假设、使用方式、自我介绍，均为固定文本
  - 长期记忆 `ChatMemory`：持久化到 `%USERPROFILE%\.mc_agent\chat_memory.json`，跨启动保留；支持「记住：xxx」「我叫xxx」「你记得什么？」「忘掉：xxx」，并把用户画像与事实条目注入 LLM 对话上下文
  - 结果解读：`result_facts()` 只从 core 引擎结果提取事实串，LLM system prompt 锁死「只能逐字引用事实数字，不得新增或改写」
  - 自由对话：`_chat_with_llm()` 带记忆上下文理解与表达，失败回退本地帮助提示，不崩溃
- **ui/llm_adapter.py**：`_SYSTEM_PARSE` 动作枚举扩展 `chat`，元信息／日期／口径／记忆／解读／寒暄一律归 `chat`，不再拒答或落回 `help`
- **ui/main_window.py**：版本升 v0.6.2，初始化 `ChatMemory`，`_send()` 的 `chat`／`help` 分支与关键词回退统一接入 `answer_chat()`；输入框提示语与初始引导语更新
- **tests/test_chat_assistant.py**：+8 项确定性测试（日期本地化、密钥零回显、口径固定文本、记忆增删查与持久化、结果事实来源、LLM 失败回退、chat 动作解析、不触发引擎计算）

### 分层铁律
- 大模型仍不参与任何数值计算、不修改数值、不编造业务规则；core/mrp_engine.py 一行未改
- 长期记忆按用户目录隔离，不随安装包分发，不参与数值运算

### 测试
- 75 → 83 项全绿（3 skipped 为离线 LLM 实调用例）

## [0.6.1] - 2026-12-24

### 修改（交涉判定口径重写——MOQ 与最小送货量双轨并行）
- **ui/export_word.py 重写交涉判定逻辑**：
  - 废除 `max(MOQ, 最小送货量)` 合并口径，改为双轨独立判定
  - `_judge_dual_track()`：分别统计 moq_bind_count（MOQ > gap 的批次数）和 mindel_bind_count（最小送货量 > gap 的批次数），分别计算各自的抬高量
  - 两项任一 bind_count > 0 才进入代价评估；两项都为 0 一律不进交涉清单
  - 入清单条件：moq_lift_amt ≥ 20000 或 mindel_lift_amt ≥ 20000 或 期末结余金额 ≥ 50000 或 提前占用天数 ≥ 30
  - 重点交涉：期末结余金额 ≥ 200000 或 (moq_bind + mindel_bind ≥ 3 且 抬高金额合计 ≥ 100000)
- **第二章表格列调整**：物料号|品名规格|供应商|净需求|MOQ|最小送货量|批量倍数|建议采购量|MOQ卡批数|最小送货卡批数|卡点条款|MOQ抬高金额(元)|最小送货抬高金额(元)|结余金额(元)|交涉等级
  - 「卡点条款」列填「MOQ卡／最小送货量卡／两者均卡」
- **第四章交涉动作分两条独立展开**：① 谈 MOQ（下单门槛）② 谈最小送货量（收货下限），明写「两项须同时写入供应商协议」
- **rules/params.json**：新建 negotiation_thresholds 参数化配置
- **tests/test_export_word.py**：+4 项双轨判定用例（两者均卡/仅最小送货卡/均不卡/参数加载）

### 为什么
- v0.6.0 用 max(MOQ, 最小送货量) 合并为单一门槛，掩盖了「MOQ 不卡但最小送货量卡」的情况
- 两条是独立商务条款，须分别判定、分别列示、分别提出交涉主张

### 测试
- 63 → 67 项全绿（+4 项双轨判定）

### 补丁（2026-12-24 真实母档验收）
- **api/mom_adapter.py**：补 03 表「供应商」「含税单价(元)」字段映射，修复交涉报告供应商空白、金额恒为 0
- **ui/export_word.py**：
  - 资金占用抬高量 `total_lift_qty` 按每批 `max(max(MOQ, 最小送货量) − gap, 0)` 去重，消除双轨同卡时重复计入
  - `single_batch_amount_min` 按参数语义改为「单批最大抬高金额」判定，过滤 ST-3601 类多批小额累计噪声
  - 重点交涉重复卡批条件取单轨较高抬高金额，避免两轨相加虚增
- **tests**：+2 项双轨去重/单批阈值回归，+1 项 03 表字段映射断言；69 passed / 3 skipped
- **真实母档验收**：交涉清单从 27 条收敛至 9 条（不含 ST-3601），重点交涉 4 种（EL-4003、AL-2001、AL-2002、ST-3302）
- **ui/main_window.py**：顶栏标题与窗口标题精简为「物料需求计算智能体」（去掉「· 计算过程可视化」后缀）
- **所有报告与表格输出统一备注作者「制作者：物料需求计算智能体」**：
  - `ui/export_word.py`：封面版本行下方加作者行（11pt 常规黑居中）
  - `ui/export_report.py`：Sheet1「汇总与口径」末尾加作者行（A57），5 个 sheet 打印页脚与工作簿属性 creator 同步署名，不破坏《希望格式》行列与筛选结构
  - 测试 69 → 71 项全绿
- **报告红字分级与风险量化修正（2026-12-24）**：
  - 第一章结论段由暗红改为深藏青加粗，补注「交涉清单 9 种物料合计」统计范围与「MOQ 与最小送货量同值时两轨不叠加」
  - 第四章谈判纪律段取消暗红加粗，改常规正文
  - 暗红仅留给两项真风险：`风险一｜首笔大额卡点交付` 以 `_max_single_batch_lift()` 按「较严门槛 − 单批缺口」量化（不再误用建议采购量 13,850 件，实际为 EL-4003 缺口 621 件、门槛 10,000 件、被迫多采 9,379 件）；`风险二｜资金占压` 单列 EL-4003 3,493,920 元 + AL-2001 1,254,420 元 = 4,748,340 元、占交涉清单结余 95.2%
  - 测试 71 → 73 项全绿
- **相对规模门槛与呆滞风险过滤（2026-12-24 真实母档复核）**：
  - 用户质疑 ST-3302（MOQ 500 / 最小送货量 200 对周期净需求 13,704 仅 3.6%）被列重点交涉、AL-2006（期末结余 53 件 / 3,447 仅 1.5%）被列呆滞风险，复核成立
  - `rules/params.json` 新增 `bind_ratio_min=0.10`、`key_bind_ratio_min=0.25`、`carry_ratio_min=0.20`
  - `_should_enter_list()` / `_determine_negotiation_level()` 增加相对规模门槛，消除「按需求日拆批细 → 小额门槛累计抬高擦边过 10 万」的假重点交涉
  - 新增纯函数 `_is_slow_moving()`：期末结余占比 ≥ 20% 或金额 ≥ 50,000 元才列第三章，风险说明动态写出实际占比；批量倍数取整尾差在下期期初自动抵扣
  - 真实母档收敛：交涉清单 9→8 条（ST-3302 排除），重点交涉 4→3 种（EL-4003、AL-2001、AL-2002）；第三章 27→5 行（AL-2006 排除）
  - 测试 73 → 75 项全绿

## [0.6.0] - 2026-12-24

### 新增（Word 交涉报告 + LLM word_report 指令）
- **ui/export_word.py**：新建 MOQ/结余交涉 Word 报告生成模块（python-docx）：
  - 封面：主标题「MC 物料需求与采购批量交涉报告」+ 副标题 + 版本行
  - 第一章｜交涉结论与口径：核心结果段（深红加粗）+ 口径规则
  - 第二章｜起订量与最小送货量偏离清单：12 列表格，按偏离倍数降序，重点交涉行浅色标注
  - 第三章｜库存偏大与呆滞风险：8 列表格，按结余金额降序
  - 第四章｜交涉建议与动作清单：4 条可执行动作 + 伴随风险
  - 第五章｜口径自检与全量核查结论：四项自检 + 全量扫描 + 待确认假设
  - 排版：A4 横向、微软雅黑、冷色商务风、表格居中、表头深蓝底白字
- **ui/llm_adapter.py**：system prompt action 枚举加 `word_report`，触发语义「出 Word/报告/交涉报告/起订量离谱/库存太大/需要交涉」
- **ui/main_window.py**：报告菜单加「导出 MOQ／结余交涉 Word 报告」；_send 加 word_report 分支
- **pyproject.toml**：加 python-docx>=1.1
- **tests/test_export_word.py**：7 项（页面横向/字体/封面章节/表头/数值一致/无示例残留）
- **tests/test_llm_adapter.py**：+1 项 word_report 解析

### 分层铁律
- 数据全部来自 core 计算结果，报告生成层不重算 MRP 数量
- LLM 只做理解（解析 word_report 指令），不参与任何数值

### 测试
- 56 → 63 项全绿（+7 项 Word 报告 + 1 项 LLM word_report）

## [0.5.0] - 2026-12-24

### 新增（LLM 理解层——对话区从关键词匹配升级为自然语言理解）
- **ui/llm_adapter.py**：新建 LLM 指令解析层（天翼 Xing4.1），薄 HTTP 封装：
  - `parse_command(user_text)` → 调 OpenAI 兼容接口，system prompt 锁死"只做理解不算数"，返回 `{action, params, reply}`
  - `interpret_result(engine_summary)` → 把引擎结果用人话复述，不修改任何数值
  - API Key 从 rules/llm_config.json 读，回退环境变量 MC_LLM_API_KEY，都无则回退 help
  - 超时 15 秒，失败不崩溃，回退关键词匹配
- **rules/llm_config.json**：新建配置模板（api_key 留空由用户填入），加入 .gitignore
- **ui/main_window.py `_send()`**：改为 LLM 优先——先调 parse_command 拿结构化指令，再调本地引擎计算，最后调 interpret_result 用人话复述；LLM 不可用时回退旧 if-elif 关键词匹配
- **pyproject.toml**：加 requests>=2.31

### 分层铁律（锁死）
- LLM 层只做"理解"（自然语言 → JSON），绝不做"计算"
- 本地引擎（core/ + service.py）做"计算"，不调用大模型
- LLM 解读层只做"语言转换"，不修改任何数值

### 测试
- 49 → 56 项全绿（+10 项 LLM 适配测试：JSON 解析/markdown 提取/非 JSON 回退/无 Key 回退/网络失败回退/数值不变/trace 提取/配置读取/环境变量回退）

## [0.4.0] - 2026-12-22

### 修复（重大业务口径 bug：需求日期取错）
- **根因**：api/mom_adapter.py 第 92 行取订单「需求交货日期」当 demand_date，
  正确应为生产计划表「计划开工日期」。全量 493 组物料×订单系统性偏晚 20–95 天，
  导致加急信号被完全掩盖、缺料风险被系统性掩盖。
- **api/mom_adapter.py**：
  - 新增 F_PLAN = "04-生产计划表.xlsx" 常量，加入 _check_files 校验清单
  - 解析生产计划表建立 {对应订单号: 计划开工日期} 映射（sheet「生产计划」，表头第 3 行）
  - 第 92 行改为：优先取 plan_by_order.get(oid)，查不到才回退交货日期
  - 回退时收集到 warnings 列表（禁止静默回退），随 parse_all 返回值一起返回
  - 返回值增加 "warnings": list[str] 和 "plan_count": int
- **api/service.py**：import_mom_dir 用 .get() 接收新字段，向后兼容
- **ui/main_window.py**：导入确认框显示生产计划行数 + 回退警告（前 5 条）
- **core/mrp_engine.py**：一行不改（Order.due_date 语义从交货日变为计划开工日，引擎无需改动）
- **tests/test_mom_adapter_demand_date.py**：新增 5 项回归测试

### 回归基准（真实母档实测）
- EL-4202 / SO-202611-009：需求日 2026-12-29 → **2026-11-14**；下单日 → **2026-09-30**；交期风险「正常」→ **「已过点/加急」**
- AL-2005 / SO-202611-025：需求日 2026-12-04 → **2026-11-10**
- 全量：30 订单、822 明细、最早需求日 = 2026-11-10；过点/当日行数（11/13）0 → **49**；RK-02 库存时点错配 0 行 → **68 行 / 41 种物料**

### 测试
- 44 → 49 项全绿（新增 5 项：缺表报错 / 回退警告 / EL-4202 回归 / AL-2005 回归 / 全量扫描）

### lead 复核记录（2026-12-22）
- 全量回归 49 passed（lead 复跑一致）；MCP 九工具外部客户端验收复跑 ALL_9_TOOLS_OK（9/9 isError=False）。
- 5-sheet Excel 无头验收（`.verify/headless_export_verify.py`）：真实母档导入（30 订单/310 BOM/56 库存/55 物料，四项自检全 0）→ 导出五表核查通过（Sheet2=822 明细行、最早需求日 2026-11-10、EL-4202 含 2026-11-14 需求行），与用户实核基准一致。
- 打包 `dist/MC智能体_v0.4.0.zip`（286.7MB/4732 项，无企业数据泄漏）；本机 GUI 实机启动间歇崩溃（0xc0000409 ucrtbase，旧版同症非回归）记为 TODO-011 未闭环环境项，判据=新电脑解压双击启动+跑母档出五表。
- 需求日 bug 登记关闭：docs/improvements/MC-CHANGE-004.md；README/智能体清单/TODO 已同步 v0.4.0 口径。

## [0.3.1] - 2026-12-22

### 修改（仅样式层，不动数据逻辑）
- **ui/export_report.py**：补全《希望格式》样式规格——
  - 表头行：填充 FF4472C4、等线 12pt 粗体白字、居中（5 个 sheet 全部）
  - 标题行：Sheet1 A1 与 Sheet5 A1 填充 FF2F5597、等线 16pt 粗体白字
  - 冻结窗格：Sheet1=A2、Sheet2=O2、Sheet3=C2、Sheet4=D2、Sheet5=A3
  - 自动筛选：Sheet2=A1:AA末行、Sheet3=A1:Z末行、Sheet4=A1:U末行、Sheet5=A2:F末行（按实际行数）
  - 列宽：Sheet1(A=41.6/B=17.6/C=39.6/D=58.6)；Sheet2(A=6.6/B=10.6/C=39.6/D=34.6/E=11.6/F=12.6/G=11.6/J=10.6/K=12.6/M=14.6/N=12.6/O=10.6)；
    Sheet3(A=6.6/B=10.6/C=39.6/D=7.6/E=6.6/F=24.6/G=11.6/I=12.6/K=14.6/M=11.6/N=12.6/P=14.6)；
    Sheet4(A=6.6/B=13.6/C=10.6/D=39.6/E=13.6/F=34.6/G=11.6/I=12.6/K=13.6/L=11.6/M=9.6/N=11.6)；
    Sheet5(A=9.6/B=22.6/C=9.6/D=28.6/E=68.6/F=51.6)
  - 数据行：等线 10.5pt；首列居中、数值右对齐、文本左对齐；无斑马纹
  - 高亮：需申购或已过点/加急 → 浅色 FFFBEB；校验非 0 → 标红 FFFFC7CE
- **tests/test_export_report.py**：新增 4 项样式断言（冻结+筛选、表头字体填充、列宽、数据行字体）

### 为什么
- v0.3.0 数据层验收通过但样式层未达标：冻结窗格与筛选全为 None、表头填充色 00F1F5F9 而非 FF4472C4、字体非等线 12pt、列宽大多未设导致长列折行

### 测试
- 40 → 44 项全绿（新增 4 项样式测试）

## [0.3.0] - 2026-12-22

### 新增（5-sheet Excel 交付规范）
- **ui/export_report.py**：新建 5-sheet Excel 报告生成模块（希望格式）：
  - Sheet 1「汇总与口径」：4 列（指标|数值|单位|口径说明），四区块——
    一、核心结果 21 行（公式联动 Sheet2/3：SUM/COUNTA/COUNTIF/SUMIF）；
    二、计算口径 R1-R9；三、待确认假设 A1-A11；四、四项自检 + 全量修正对照
  - Sheet 2「物料需求计划表」：27 列，按（物料×需求日）逐行，含净需求/结余/缺口/
    建议采购/下单日/提前期/MOQ/供应商/双基准交期风险(10/10 + 11/13)/校验公式
  - Sheet 3「物料汇总对照」：26 列，按物料汇总，含修正前(每期各买) vs 修正后(滚存)
    对照、减少量、批量超额、期末结余、含税单价、采购金额公式、核查结论
  - Sheet 4「需申购清单」：21 列，仅 sug>0 的行，按建议下单日排序，含预估金额公式
  - Sheet 5「异常与风险清单」：6 列 16 条风险（RK-01~RK-16），含严重度高亮
- **core/models.py**：Material 增加 supplier + unit_price 字段（供应商、含税单价）
- **database/db.py**：materials 表加 supplier/unit_price 列 + 旧库自动迁移
- **database/repository.py**：upsert/load 适配新字段
- **api/server.py + mcp_server/server.py**：Material 解析补 supplier/unit_price
- **ui/main_window.py**：_parse_materials 读 supplier/unit_price；_export_excel
  改为调用 export_report（选路径 + 调用，生成逻辑全在 export_report.py）
- **database/samples/materials.csv**：加 supplier + unit_price 列
- **tests/test_export_report.py**：8 项新测试（5-sheet 结构/核心结果/列数/
  修正前后对照/仅申购行/16 条风险/旧算法 20000 vs 50000/风险评估函数）

### 为什么
- v0.2.0 导出仅 2 个 sheet（MC需求表 + 滚存明细），不满足《希望格式》5-sheet
  交付规范（汇总与口径 / 需求计划表 / 汇总对照 / 需申购清单 / 异常风险）
- 交付物须含公式联动（Sheet1 的 SUM/COUNTA/COUNTIF 引用 Sheet2/3）、
  修正前后对照、双基准交期风险、16 条风险清单

### 测试
- 32 → 40 项全绿（新增 8 项导出测试）

## [0.2.1] - 2026-12-21

验收人：lead（打包实机验证发现并修复）

### 修复（打包侧健壮性，非业务算法）
- **database/db.py `get_connection()`**：连接前自动 `os.makedirs` 数据目录。
  现象：安装包不含 `database/`（企业数据不进安装包），打包程序默认 db 相对路径
  `database/mc_agent.db` 在新机器首用时 sqlite 无法建库 → REST 全 500。
  修复后新机器解压即用，首次调用自动建库。

### 打包（目录式安装包）
- `dist/MC智能体_v0.2.0.zip`（287MB，4732 项）：`MC智能体.exe` + 依赖运行时；
  内容核查通过——无 `.pkgdist/.pkgwork` 混入、无 `database/` 企业数据泄漏。
- 实机验证（解压 D:\MC-Verify → exe --api → REST 全链路）：
  导入四表 200；AL-2001/EL-4003 申购行 planned_order_qty 均 10,000、
  期末滚存结余 7,269/9,379、batch=1；shortages=4；verify 四等式全 0；
  trace AL-2001 命中 3 张订单。与 v0.2.0 回归基准一致。
- 旧版回滚：console 首版归档 `dist/MC智能体_v0.2.0_build1_console版.zip`。

## [0.2.0] - 2026-12-21

验收人：Trae CN（开发）／lead（测试复核：32 项全绿、MCP 七工具验收通过、打包冒烟通过）

### 修改（业务硬规则：批量滚存）
- **core/mrp_engine.py 重写为批量结余滚存口径**：
  - 毛需求按（物料 × 需求日期）聚合，不再跨日期合并（v0.1.0 的聚合会覆盖 demand_date）
  - 每个物料只调用一次 lot_sizing（传入全部需求），按需求日期升序滚存：
    ① 先扣可用库存与在途/在制 → 本批净需求；② 上批结余抵扣 → 本批新增缺口；
    ③ 缺口>0 才触发一次下单（max(缺口, MOQ, 最小送货) 再按包装倍数取整）；
    ④ 多买量滚存到后续批次
  - MOQ/批量下限是「每次下单」的下限，绝不按需求日期重复适用
  - 明细按需求日列示（列示批次），采购按物料汇总（一张采购单覆盖多个需求日）
  - 建议采购量为 0 的行标注「无需申购·上批结余覆盖」，不显示建议下单日
  - 新增 verify_mrp 四项自检（净需求等式/结余平衡/抵扣合法性/逐期供给覆盖）
- **core/models.py**：MRPDetail 改为按日滚存明细行（cover/gap/carry/batch_no/buy_flag）；
  Material 采购属性改为 moq/mindel/mult（原 batch_size 移除）；新增 MaterialSummary
- **rules/**：新增 default_moq/default_mindel/default_mult 默认参数
- **database/**：materials 表加 moq/mindel/mult 列 + 旧库自动迁移；仓储同步适配
- **api/**：新增 /mrp/verify 自检接口；缺料/采购清单改按物料汇总
- **ui/**：按 F 规格重写为「计算过程可视化」工作台——左 40% 对话区（气泡/输入/三行状态含
  git 版本号）+ 右 60% 三块（BOM 拆解树 QTreeWidget / 5×QFrame 计算链路数值卡可点击反推 /
  9 列需求表预警高亮 + Excel 导出）；数值全部来自 core 引擎，界面只读
- **tests/**：26 → 32 项。新增回归基准（AL-2001/EL-4003 逐行断言）、滚存场景、
  反例自检（按日重复取整的旧口径）、全量核查、样例数据测试

### 为什么
- v0.1.0 把多需求日聚合成一个 detail 再 ceil(net/batch)×batch，MOQ 被每个需求日重复适用
  （AL-2001 算出 20,000、EL-4003 算出 50,000），且掩盖了分批下单节奏
- 滚存口径让「每次下单」的下限只触发一次，前批多买量真实滚存抵扣后续批次

### 全量核查结论（样例数据，today=2026-12-20）
- AL-2001：已修正（旧口径 20,000 → 新 10,000，1 笔采购单覆盖 3 个需求日，期末结余 6,969）
- EL-4003：已修正（旧口径 50,000 → 新 10,000，1 笔覆盖 6 个需求日，期末结余 7,279）
- M-1001：无重复触发（净 7,500，MOQ 5,000/倍数 5,000 → 10,000）
- M-1004：无跨期问题（净 5,200，MOQ 2,000/倍数 2,000 → 6,000）
- 四项自检全部 0 异常行
- 新风险提示：首笔 10,000 能否一次性交付；风险由分散转集中；期末结余呆滞与下期结转

## [0.1.0] - 2026-12-21

### 新增
- **项目骨架**：按锁死目录结构建仓（ui/ core/ rules/ database/ api/ mcp_server/ tests/ main.py pyproject.toml）
- **core/mrp_engine.py**：确定性 MRP 计算引擎，五步计算链：
  - BOM 多层展开 → 毛需求（含行级损耗放大、环状引用防护）
  - 扣库存：可用 = 在库 + 在途 - 安全库存 → 净需求
  - 批量放大：按 batch_size 向上取整 → 计划下单量（*已被 v0.2.0 批量结余滚存取代*）
  - 按提前期倒排：下单日期 = 需求日期 - lead_time_days
  - 缺料判定：净需求>0 且下单日期已过 → shortage + 逾期天数
- **core/models.py**：Order / BOMLine / Inventory / Material / MRPDetail / MRPResult 数据模型
- **rules/config.py + rules.json**：业务规则参数化（安全库存/提前期/批量/损耗率/逾期宽限），改参数不改 core 源码
- **database/**：SQLite 建表（orders/bom_lines/inventory/materials/calculation_history）+ 仓储 CRUD（幂等 upsert）
- **api/**：FastAPI 标准接口 import_orders / import_bom / import_inventory / calculate_mrp / get_shortage_list / get_purchase_suggestions / get_material_trace（+ materials/history/stats 辅助接口）
- **mcp_server/**：MCP 工具通道，10 个工具全部转发到 api/service，业务零逻辑
- **ui/**：PySide6 桌面 GUI，八大菜单（订单导入/BOM 管理/库存导入/MRP 需求计算/缺料预警/采购建议/异常分析/历史计算记录）+ 四项统计看板（待计算订单数/物料种类/缺料物料数/建议采购项目数）
- **main.py**：三入口（桌面 GUI / FastAPI / MCP stdio）

### 为什么
- 初版交付：跑通"导入数据 → MRP 计算 → 缺料预警 → 采购建议 → 物料追溯"全链路
- 业务规则全部参数化，为后续调参（安全库存、提前期、批量）留好入口，避免改计算核心

### 测试
- tests/ 共 20 项全绿：
  - MRP 引擎 9 项（毛需求/净需求/批量放大/提前期倒排/缺料判定/默认规则回退/环状BOM防护/物料追溯/清单排序）
  - 数据库 4 项（订单/BOM/库存物料 CRUD + 计算历史落库）
  - FastAPI 3 项（导入四接口 + 计算/缺料/采购/追溯/历史/统计）
  - MCP 4 项（通道转发正确性，业务不在 MCP 层）

### 修复（首轮测试暴露）
- api/service.py：`_ensure_db` 未对传入 db_path 建表 → 改为 init_db(db_path)
- core/mrp_engine.py：BOM 展开把根产品预置于 path 导致 walk 立即返回、子件零展开 → 改为空 path 进入
- core/mrp_engine.py：安全库存回退语义——库存行存在即尊重显式 0，仅无行才用全局默认
- core/mrp_engine.py：缺料/采购清单排除订单根产品（MPS 层成品不进采购建议）
- mcp_server/server.py：兼容 mcp 1.x FastMCP 与 2.x MCPServer 双导入路径
