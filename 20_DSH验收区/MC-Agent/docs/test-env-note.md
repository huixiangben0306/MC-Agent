# 测试环境结论说明（v0.2.0 测试复核补正）

登记：lead（2026-12-21，接手方验收复核补正轮）

## 两种环境结论（必须区分，不得混用）

| 环境 | 命令 | 结果 | 结论口径 |
|---|---|---|---|
| 带沙箱（DSH workspace-write） | `python -m pytest tests -q`（默认 tmp_path） | **21 passed, 11 errors**（2.32s） | 环境干扰结论：11 个 error 全部为 `tmp_path` fixture 触发 `PermissionError [WinError 5]`，pytest 临时目录句柄被沙箱拦截，**非代码缺陷** |
| 无沙箱（danger-full-access） | `python -m pytest tests -q` | **32 passed in 1.31s** | 代码质量结论：全绿 |

## 归因证据（环境干扰，非代码缺陷）

- 11 个 error 全部集中在 tests/test_api.py（3）、test_database.py（4）、test_mcp.py（4）——均为使用 `tmp_path` fixture 的用例；test_mrp_engine.py（15）与 test_samples.py（8）不依赖 tmp_path，沙箱下亦通过。
- 堆栈定位：`_pytest/tmpdir.py` → `make_numbered_dir` → `os.scandir` → `PermissionError: [WinError 5] 'C:\\Users\\xiaod\\AppData\\Local\\Temp\\dsh-mgyGHX\\pytest-of-xiaod'`（沙箱 Temp 拦截）；换工作区 basetemp 后又卡在 pytest 会话清理 `\\?\` 长路径句柄（`cleanup_dead_symlinks` → `os.listdir` → WinError 5），同样为沙箱对 Python 目录句柄的策略拦截。
- 判定依据：同一份代码、同一解释器（Python 3.12.10 + pytest 9.2.0），仅沙箱开关不同，32 vs 21+11 → 差异 100% 来自环境。

## 使用限制（强制口径）

- **不得**以「无沙箱 32 全绿」声称用户实际环境（带沙箱）全绿；实际带沙箱环境复跑应为 21 过 + 11 红（红因 tmp_path 权限）。
- 用户环境若复现 11 红：按本文件判定为环境干扰，可豁免代码判据；需彻底消除时，请以管理员身份运行或为本机 pytest Temp 目录授予当前用户完全控制权限（DSH 工作区亦有类似 ACL 修复流程先例：`D:\AI\acl-recovery\acl-report-779738a34c5845dbbdbde757626701ec.jsonl`）。
- 交付判据以「无沙箱 32 全绿」为代码质量基线，以「带沙箱 21+11 且归因明确」为环境事实，两者并列呈现。
