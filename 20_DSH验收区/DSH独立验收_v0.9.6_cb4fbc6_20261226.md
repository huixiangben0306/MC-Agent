# DSH 独立验收报告｜v0.9.6（cb4fbc6）

- 验收日期：2026-12-26
- 验收对象：`10_TRAE工作区/MC-Agent` HEAD `cb4fbc62ecd42942969252bba72c8bb5b640a5b1`（v0.9.6）
- 验收依据：提示词 12 判据 1–6、表 16 A01–A12（本批相关项）、《MC_五条业务规则冻结需求单_V1.0.md》
- 执行方式：独立实跑，不采信 TRAE 提交说明自述

## 一、判据逐项结果

| 判据 | 要求 | 实跑结果 | 结论 |
| :--- | :--- | :--- | :--- |
| 1 | usage_avg=55 条，含 6 项锚值 | `usage_avg=55 条`、`usage_avg 锚值 6 项` 全 PASS | PASS |
| 2 | Excel 第 9 列 55 行纯数字、全文无「历史不足/无历史用量」 | `n=55 types=['int']`、禁用字样 `[]` | PASS |
| 3 | a/b 恰好 2 条且均「重点交涉预警」 | EL-4003、AL-2001 各 1 条，均「重点交涉预警」 | PASS |
| 4 | d/e 恰好 2 条且均「库存管理预警」 | EL-4003、AL-2001 各 1 条，均「库存管理预警」 | PASS |
| 5 | Word 含两节预警、条目与 3/4 一致、红字段 0、蓝色主清单保留 | 四项全 PASS，Word 42434 bytes | PASS |
| 6 | pytest 只增不减、红线 diff 空、四锚点全中、四项自检全 0、Sheet2=822 行、plan_count=30、ALL_EXPORT_CHECKS_OK | 见下节 | PASS（口径已统一，见备注） |

## 二、独立实跑证据

- `.verify/headless_export_verify.py` → `ALL_EXPORT_CHECKS_OK`。四锚点：N14 净需求 621、N15 结余链 `7269→6969`、B16 期末结余 53 件 / 12,985 元、Sheet2 = 822 行；四项自检全 0；plan_count=30、库存=55；AL-2001/EL-4003 单批各 10,000；SO-202611-009 需求日 2026-11-14；最早需求日 2026-11-10。
- `pytest -q` → **216 passed**（清理重复定义前后一致，门禁未减）。
- `.verify/a06_memory_acceptance.py` → **A06_ACCEPTANCE_OK**，12 项断言全过：新增四状态落盘、只注入已确认、重启后状态与 profile 无损、重启后注入一致、pending→confirmed 编辑生效、confirmed→temp 非法迁移被拒且状态不变、confirmed→expired 后退出注入、forget 删除与 purge_expired 清理后重启持久化。
- 红线四文件 MD5 与阶段 0 基线比对：`core/mrp_engine.py`、`core/models.py`、`rules/rules.json` **逐字节一致**；`rules/params.json` 为五规则阈值参数化批准例外。

## 三、216 vs 218 差异裁决（G16）

根因定位：`tests/test_risk_extra.py` 中 `test_usage_map_authoritative_with_fallback` 被定义两次（v0.9.5 旧断言与 v0.9.6 新断言同名），Python 后者覆盖前者；CHANGELOG 按 213+5 记为 218，实际收集与通过数均为 **216**。处理：删除被覆盖的旧定义，CHANGELOG 修正为「216 项全绿（213→216）」并写明成因。真值唯一：216。

## 四、结论

v0.9.6 判据 1–6 与 A06 全部通过，准予进入第 1 批（阶段 3 硬前置）。本批仅补齐验收记录与口径统一，未改动任何计算引擎与业务规则。
