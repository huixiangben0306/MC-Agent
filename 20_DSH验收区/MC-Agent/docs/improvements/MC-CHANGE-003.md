# MC-CHANGE-003：打包程序新机器首用崩溃（db 路径）——已修复关闭

- **编号**：MC-CHANGE-003
- **发现**：2026-12-21 lead 打包实机验证（接手方复核要求：进程活着≠功能可用）
- **问题说明**：`MC智能体.exe --api` 启动正常、端口 8000 监听，但全部 REST 请求 500；
  服务端日志 `sqlite3.OperationalError: unable to open database file`。
  根因：安装包按规格不含 `database/`（企业数据单独备份），而 `get_connection()`
  用相对路径 `database/mc_agent.db`，新机器目录不存在 → sqlite 无法建库。
- **改善要求**：新机器解压安装后首次使用即自动建库，不需要手工建目录。
- **开发要求**：`database/db.py get_connection()` 连接前对父目录 `os.makedirs(exist_ok=True)`；
  最小改动，不触碰业务算法。
- **交付要求**：重新打包 zip + 实机全链路复测通过。
- **验收（2026-12-21 lead）**：✅ 修复版解压到 D:\MC-Verify，exe --api 启动后
  导入 orders/bom/inventory/materials 全 200；MRP 计算 AL-2001/EL-4003 申购量
  均 10,000（滚存口径与 v0.2.0 基准一致）；shortages=4；verify 四等式全 0；
  trace 命中 3 单。CHANGELOG v0.2.1 已更新。**状态：关闭。**
