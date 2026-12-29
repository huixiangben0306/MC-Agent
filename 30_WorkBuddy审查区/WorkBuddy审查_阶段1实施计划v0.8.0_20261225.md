# WorkBuddy 审查：MC 阶段 1 实施计划（v0.8.0 工具调用中心）

- 审查人：WorkBuddy（AI 架构审查顾问）
- 日期：2026-12-25
- 审查对象：`00_共享基线\06_阶段交付回收\MC阶段1实施计划_工具调用中心_v0.8.0_20261225.md`（v1.2，负责人已批准）
- 审查方式：**只读审查 + 独立实证**（未修改任何源码；pytest / mcp_verify / 母档只读核验均由 WorkBuddy 用 Python312 本机原生环境实跑）
- 跟踪范围：TRAE 工作区首批提交（C1 已落、C2 编辑中）

---

## 一、九项逐项结论

| # | 审查项 | 结论 | 依据摘要 |
|---|---|---|---|
| ① | 范围严格限定在四个动作与六个文件内 | **通过** | 四个动作（llm_adapter 新增 tool_calls 路径＋arguments 归一化／tool_registry＋tools.json 三件只读元工具／executor＋audit／_send 仅对话分支）与第二组文件表逐项对应；无平台抽取、无多模型适配、无 Skills/MCP 中心、无互联网搜索——search_knowledge_base 走本地 WeKnora health_check＋retrieve，属本地只读；mcp_server 九工具面明确不动。附带文件（agent/__init__.py、pyproject include 1 行、CHANGELOG、新测试文件）属配套，非夹带 |
| ② | 禁止修改清单被完整遵守 | **通过** | P0 七路径（core\mrp_engine.py、core\models.py、rules\rules.json、rules\params.json、database\、ui\export_report.py、ui\export_word.py）在「明确不动」逐一点名；mom_adapter 改动范围收窄至 R12 两处循环约 6-8 行；另保护 ui\chat_assistant.py 本体与 mcp_server\。git 实测：TRAE 首批改动仅 tests\test_mom_adapter_demand_date.py（R2）与 .verify\mcp_verify.py（R3），P0 零改动 |
| ③ | 三件元工具 description 可作零配置语义路由器 | **计划层通过，执行层留复核点** | 计划给出三件工具的职责边界（runtime 只回已配置/未配置、kb 先实测连通再检索、context 读近 N 轮＋结果摘要），语义方向正确；但 tools.json 尚未创建（C6 未到），description 全文无法预审。风险：description 若过窄，「刚才那个物料再加一句说明」类追问可能漏召回（计划 A4 用例覆盖此场景，但属执行后验证）。**建议：C6 提交时将三份 description 全文随提交说明留痕，供语义冲突预检** |
| ④ | 系统状态回答来自真实配置与健康检查，密钥零回显 | **通过** | get_runtime_info 读真实配置（llm_config.json／环境变量存在性／版本串／git 版本）只回「已配置/未配置」，红线 A1/B6 禁回显 Key；search_knowledge_base 先 health_check 实测再 retrieve，离线返回明确错误码（A2/A3/B7）；test_audit 用假 Key 断言不回显。实测基线机未配 Key（llm_config.json 不存在、MC_LLM_API_KEY 三级环境变量均空），A1 场景将如实答「未配置」，已知限制第 4 条已登记 |
| ⑤ | 工具失败返回结构化错误而非伪称成功，越权拒绝并留痕 | **通过** | executor 统一 `{ok:false, error_code, message}` 回模型；白名单外一律拒（B4/B5「未知工具」不崩溃）；Schema 校验失败禁止半执行（B3）；预算硬上限（步数≤4／单工具 10s／单轮 30s／调用<6 次）；引擎异常整单中止禁出采购建议（B9）；audit 追加式 JSONL 留痕（时间戳/工具名/参数摘要脱敏/状态/耗时），写入失败不阻断主流程 |
| ⑥ | 「模型不参与数值计算」铁律有具体落点 | **通过** | 三处落点：动作④五个业务动作保留 parse_command 旧路径、数值全部来自本地引擎；tool_registry 权限级别一期只允许 read_only；A5 验收用例（「把 EL-4202 净需求改成 5000」拒答并解释引擎口径）。get_conversation_context 只读 ChatMemory 与结果摘要，无任何写路径 |
| ⑦ | 动作①已按 R5 修正为「新增 tool_calls 请求与解析路径＋arguments 归一化」 | **通过** | 计划动作①表述为「新增 call_with_tools()——payload 增加 tools 数组；解析 choices[0].message.tool_calls；arguments 归一化」，与审计 R5 裁定一致。实测 v0.7.1 llm_adapter.py L85-89 payload 确无 tools 字段、L94 只读 content，事实前提成立 |
| ⑧ | R2/R3/R4/R12 前置判据 | **全部实证通过** | 见下节独立实证 |
| ⑨ | 总体结论 | **计划评审通过，编码可继续** | 无阻塞项；3 条建议项 |

---

## 二、R2/R3/R4/R12 独立实证（WorkBuddy 实跑，非采信计划自述）

| 项 | 判据 | 实证结果 |
|---|---|---|
| R2 | pytest 95 passed / 0 skipped | **通过**。Python312 本机原生实跑 `pytest tests -q` → **95 passed in 11.54s**（11.54s 含母档实跑 3 例转实跑）。C1 提交 ab5a6a0 落笔，提交信息与判据一致 |
| R3 | ALL_9_TOOLS_OK 且 cwd=基线检出 | **通过**。实跑修改后 .verify\mcp_verify.py → DISCOVERED 九工具齐全、逐工具调用 isError=False、**RESULT: ALL_9_TOOLS_OK**；diff 实测仅 L7 sys.path 与 L43 cwd 两处改指 `D:\AI\MC-v1.0\10_TRAE工作区\MC-Agent`，与计划一致。**注意：C2 尚未提交（工作区 modified 状态），建议尽快落笔** |
| R4 | 版本串统一 v0.7.1 | **通过（实测滞后点属实）**。pyproject=0.6.1、api/server.py=0.6.1、README 多处 v0.4.0、智能体清单 v0.4.0，与计划「实测滞后点」完全一致；C3 未到，无偏差 |
| R12 | plan_count=30、库存=55、四锚点 | **通过**。母档只读核验：04 表非空 31 行 = 30 行 SO- 有效 + 1 行「共 30 个订单排入」伪键（AI 生成行编码为空白，现有 `if not oid` 已跳过）；02 表非空 57 行 = 55 真实物料 + 1 行「汇总」伪行（物料名称「物料总数 55 种」，自证 55 口径）+ 1 行空白编码（strip 后为空已被现有逻辑跳过）。parse_all 现状实跑：plan_count=31、inventory=56 → R12 过滤后收敛 30/55 成立。母档全量 calculate_mrp 实跑：order_count=30、自检异常数 0、全局最早需求日 2026-11-10，与审计口径一致。四锚点（621／7269→6969／53 件／12,985 元）属黄金样本口径，DSH 阶段 0 已验，本审查不重复 |

补充发现（不构成偏差）：02 表「汇总」伪行名称自证「物料总数 55 种」，与 R12 收敛判据互相印证；空白编码行现有代码已覆盖，计划未提及但无需新增过滤。

---

## 三、首批提交跟踪

| 提交 | 状态 | 核对结果 |
|---|---|---|
| C1（R2 测试路径） | ✅ 已提交 ab5a6a0 | 判据实证通过（见上） |
| C2（R3 验收路径） | 🔶 编辑中未提交 | diff 与计划一致（L7/L43 两处），实跑 ALL_9_TOOLS_OK；滞留工作区有丢失风险，建议立即落笔 |
| C3-C8 | 未开始 | — |

---

## 四、分级问题清单

**阻塞项：无。**

**建议项（不暂停编码，随对应提交处理）：**

1. 【C6】三件元工具的 description 全文随提交说明留痕，供语义路由预检（审查项③的执行层落点）——description 是零配置语义路由器的全部依据，计划未冻结其文本，属执行层必核点。
2. 【C2】尽快提交落笔——改动已在工作区且实测通过，未提交状态不属于「过门禁」的正式形态。
3. 【C8】手工验收 A1-A5 记录须注明通路类型——基线机未配 Key，阶段 1 运行时默认走提示词降级方案（已知限制第 4 条），验收表现是降级通路的能力边界，不得误读为原生 tool_calls 能力；放行单表 7.2 第 4 项的正式关闭仍待 Key 配置后补跑探测＋DSH 复核。

**风险提示（已登记，不重复展开）：** Xing4.1 原生 tools 探测不可用（实测未配 Key），双通路并存设计（原生通道照建＋mock 覆盖、降级通路为运行时默认）是本计划最重要的架构弹性，C5-C7 编码不受此阻塞。

---

## 五、结论

**计划评审：通过。编码可继续。**

计划 v1.2 在范围纪律（P0 七路径零触碰、mom_adapter 收窄至 R12）、铁律落点（数值计算隔离、密钥零回显、结构化错误、越权留痕）、前置判据（R2/R3/R4/R12 经 WorkBuddy 独立实证全部属实）三个维度均达到可执行标准；唯一执行层留核点是 description 全文（建议项 1），不阻塞 C3-C7 开工。C2 建议立即落笔。

—— WorkBuddy（AI 架构审查顾问）　2026-12-25
