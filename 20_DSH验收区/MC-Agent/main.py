"""MC 物料需求智能体 - 入口。

用法：
  python main.py            # 启动 PySide6 桌面界面
  python main.py --api      # 启动 FastAPI 服务（默认 http://127.0.0.1:8000）
  python main.py --mcp      # 启动 MCP 服务（stdio 通道）
"""
from __future__ import annotations

import sys


def main():
    if "--api" in sys.argv:
        import uvicorn
        from api.server import app
        uvicorn.run(app, host="127.0.0.1", port=8000)
    elif "--mcp" in sys.argv:
        from mcp_server.server import run_mcp_server
        run_mcp_server()
    else:
        from ui.main_window import run_gui
        run_gui()


if __name__ == "__main__":
    main()
