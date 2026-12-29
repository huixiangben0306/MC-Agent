# MC-CHANGE-001 打包 exe 启动崩溃修复

- 状态：已关闭（v0.2.0 打包轮）
- 登记：lead（2026-12-21）

## 五要素

| 要素 | 内容 |
|---|---|
| 问题说明 | 首版打包（`pyinstaller --onedir` 无 --windowed）产物 `MC智能体.exe` 双击即崩，退出码 0xC0000005（内存访问冲突），GUI 无法启动；源码 `python main.py` 运行正常 |
| 改善要求 | 安装包双击可启动；旧版保留可回滚 |
| 开发要求 | 不改业务代码；仅调整打包参数（加 --windowed 去控制台子系统 + --collect-all PySide6 防插件缺失） |
| 交付要求 | `MC智能体_v0.2.0.zip` 目录式安装包；旧包归档为 `MC智能体_v0.2.0_build1_console版.zip` |
| 验收 | lead：重建后 exe 进程存活（pid 18868/22848）冒烟通过；zip 286.7MB 生成成功；32 项回归不受影响 |

## 证据

- 崩溃码：EXITCODE=-1073740791（0xC0000005），前台运行捕获
- 修复后：`Get-Process MC智能体` → ALIVE
- 环境注记：PyInstaller 6.22.3 首装（预置清单外库，仅装一次）
