# WorkBuddy 架构审查｜v0.9.6（cb4fbc6）

- 审查日期：2026-12-26
- 审查对象：`10_TRAE工作区/MC-Agent` HEAD `cb4fbc6`，以及第 0 批收口改动（重复测试定义清理、CHANGELOG 口径统一、`智能体清单.md` 升 v0.9.6、A06 验收脚本）
- 审查依据：《制造业智能体开发计划与MC智能体改造意见_V1.0》表 7/表 10/表 16、《MC_五条业务规则冻结需求单_V1.0.md》、《MC_版本路线变更单_V1.1_全量改造授权_20261226.md》

## 一、边界与红线核查

| 项 | 结果 |
| :--- | :--- |
| 计算隔离 | 通过。大模型只做理解/规划/解释；MRP 精确计算在 `core/mrp_engine.py`，数值只绑工具结果；`rules/prompts/` 与 `agent/executor.py` 铁律未松动 |
| 红线核心三文件 | `core/mrp_engine.py`、`core/models.py`、`rules/rules.json` MD5 与阶段 0 基线一致 |
| 批准例外 | `rules/params.json`（五规则阈值）、`database/db.py` + `repository.py`（batch_id 列）、`ui/export_report.py` + `export_word.py`（月均列与两节预警）、`api/mom_adapter.py`（表头归一化）均有对应放行依据 |
| 五规则口径冻结 | 通过。Word 两节预警与 Excel US-/IV- 条目、第 9 列月均真值一一对应，本批未增删 |

## 二、架构评审意见

1. 第 0 批收口仅触及 `tests/test_risk_extra.py`、`CHANGELOG.md`、`智能体清单.md` 与新增 `.verify/a06_memory_acceptance.py`，无计算路径改动，风险等级低。
2. 测试计数口径已统一为 216，消除了「CHANGELOG 与实跑不一致」的门禁噪声；后续每批提交须以实跑收集数为唯一真值。
3. `智能体清单.md` 已同步至 v0.9.6，并明示 MCP 9 工具服务端与待建客户端层的方向差异，避免第 3 批误复用。
4. 版本路线变更单 V1.1 已把 C 类 6 项书面提前并解除蓝图 8.3 限制；第 2 批平台抽取须保持 MC 业务计算留在 MC 侧，不得随公共能力包一起重写引擎。

## 三、结论与对下一批的约束

v0.9.6 架构审查通过。进入第 1 批的前置约束：① 工具从 3 补到 10 时 `update_business_data` 默认关闭，写操作纳入权限白名单与审计；② 50 组黄金样本须由确定性引擎实算生成，不得由大模型推断数值；③ WeKnora 接口核实报告须与 `ui/kb_adapter.py` 实码一致，不得臆造接口字段；④ 每批红线比对不得出现未批准变更。
