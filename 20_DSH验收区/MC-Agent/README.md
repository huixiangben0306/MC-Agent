# MC 物料需求智能体

制造业 MRP（物料需求计划）桌面智能体：导入订单/BOM/库存 → 批量结余滚存计算 → 缺料预警 → 采购建议 → 物料追溯。

- 技术底座：Python 3.12 + PySide6 + SQLite + Pandas + FastAPI + MCP + PyInstaller
- 计算引擎：`core/mrp_engine.py`（确定性五步计算链 + 批量结余滚存口径）
- 界面：`ui/main_window.py`（F 规格：计算过程可视化工作台）
- 通道：`api/`（REST）+ `mcp_server/`（MCP 工具，业务零逻辑）

## 一、安装（目录式安装包）

1. 解压 `MC智能体_v0.4.0.zip`（最近一次打包件；v0.7.1 为当前源码基线，打包随后续发布）到任意目录（例如 `D:\MC智能体`）。
2. 进入解压出的 `MC智能体` 文件夹，双击 `MC智能体.exe` 启动。
3. 首次启动稍慢（解包运行时），之后秒开。无需安装 Python，程序自带运行时。

> 数据说明：安装包**不含**企业数据。BOM/库存/历史计算/改善记录属企业数据，单独备份（见第四节）。

## 二、三种运行方式

| 方式 | 命令 | 用途 |
|---|---|---|
| 桌面界面 | 双击 `MC智能体.exe` 或 `python main.py` | 日常计算、缺料预警、采购建议、追溯 |
| REST 服务 | `python main.py --api` | 外部系统调用（http://127.0.0.1:8000，文档见 /docs） |
| MCP 服务 | `python main.py --mcp` | AI 客户端接入（stdio 通道，9 个工具） |

## 三、跑样例（新电脑验证）

界面内「导入中文母档」可直接导入真实业务四张 Excel（放在同一文件夹）：`01-订单总表.xlsx`（含多个 BOM-xxxx sheet）、`02-实时原材料库存总表.xlsx`、`03-物料采购交易属性表.xlsx`、`04-生产计划表.xlsx`。导入时自动备份并清库，随后计算。

**v0.4.0 需求日口径**：订单需求日期取 `04-生产计划表.xlsx` 的**计划开工日期**（按「对应订单号」匹配）；查不到计划开工日期的订单回退交货日期并在导入确认时提示警告。

也可导入四张英文样例 CSV（`database/samples/`）：orders / bom_lines / inventory / materials。样例回归基准：AL-2001、EL-4003 各 10,000（批量结余滚存口径）。

**导出**：点「导出 Excel 需求表」生成 **5 个 sheet** 的交付工作簿（《希望格式》）：①汇总与口径 ②物料需求计划表（物料×需求日逐行）③物料汇总对照（含修正前后对照）④需申购清单 ⑤异常与风险清单。

命令行验证：

```bash
python -m pytest tests -q        # 127 项回归，应 127 passed
python .verify\mcp_verify.py     # MCP 九工具外部客户端验收
```

## 四、企业数据备份（升级前必做）

数据库文件：`database/mc_agent.db`（订单/BOM/库存/物料/计算历史）。升级安装包只换程序，数据不动；**升级前请单独备份 mc_agent.db**，回滚时连同旧版 zip 一起恢复。

## 五、版本

- v0.8.0（当前）：阶段 1 模型侧工具调用中心——对话分支接入只读元工具执行器（get_runtime_info / search_knowledge_base / get_conversation_context），白名单+Schema 校验+预算+审计；R2/R3/R4/R12 前置修正收口
- v0.7.1：全部报告与表格署名统一为实际制作者 WorkBuddy；版本串四处（pyproject / api/server / README / 清单）对齐
- v0.4.0：需求日期改取生产计划表计划开工日期 + 5-sheet Excel 交付（希望格式）
- v0.3.1：5-sheet Excel 样式补齐（表头填充/标题/冻结/列宽）
- v0.3.0：5-sheet Excel 交付规范
- v0.2.0：批量结余滚存口径 + F 规格界面
- v0.1.0：初版（整批取整口径，已被 v0.2.0 取代）
- 历史与验收记录见 [CHANGELOG.md](CHANGELOG.md)、[智能体清单.md](智能体清单.md)、[docs/improvements/](docs/improvements/)
