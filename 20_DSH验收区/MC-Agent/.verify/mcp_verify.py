# -*- coding: utf-8 -*-
"""MCP 外部客户端验收：stdio 子进程起服务 → 外部 ClientSession 发现并调用全部九个工具。"""
import asyncio
import json
import sys

sys.path.insert(0, r"D:\AI\MC-v1.0\10_TRAE工作区\MC-Agent")

from mcp import ClientSession  # 2.x 顶层导出
from mcp.client.stdio import StdioServerParameters, stdio_client

REQUIRED = [
    "import_orders", "import_bom", "import_inventory", "import_materials",
    "calculate_mrp", "get_shortage_list",
    "get_purchase_suggestions", "get_material_trace", "get_stats",
]

ORDERS = [{"order_id": "SO-001", "product_id": "P-001", "qty": 100,
           "due_date": "2026-01-10", "customer": "ACME"}]
BOM = [{"parent_id": "P-001", "child_id": "M-001", "qty_per": 2, "scrap_rate": 0}]
INV = [{"material_id": "M-001", "on_hand": 10, "on_order": 0,
        "safety_stock": 5, "unit": "pcs"}]
MATS = [{"material_id": "M-001", "name": "物料A", "lead_time_days": 3,
         "moq": 100, "mindel": 0, "mult": 1, "scrap_rate": 0,
         "unit": "pcs", "category": "raw"}]


async def call(client, name, args):
    res = await client.call_tool(name, args)
    is_err = bool(getattr(res, "isError", False))
    texts = []
    content = getattr(res, "content", None)
    if content is None and isinstance(res, dict):
        content = res.get("content")
    for c in (content or []):
        texts.append(getattr(c, "text", str(c)))
    return is_err, "\n".join(texts)


async def main():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server.server"],
        cwd=r"D:\AI\MC-v1.0\10_TRAE工作区\MC-Agent",
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            tools = await client.list_tools()
            names = sorted(t.name for t in (tools.tools or []))
            print("DISCOVERED:", names)
            missing = [t for t in REQUIRED if t not in names]
            print("MISSING_9:", missing)
            if missing:
                return 1

            ok = True
            for name, payload in [
                ("import_orders", ORDERS), ("import_bom", BOM),
                ("import_inventory", INV), ("import_materials", MATS),
            ]:
                err, out = await call(client, name, {"payload": json.dumps(payload, ensure_ascii=False)})
                print(f"CALL {name}: isError={err} out={out[:120]}")
                ok = ok and not err
            for name in ["calculate_mrp", "get_shortage_list",
                         "get_purchase_suggestions"]:
                err, out = await call(client, name, {})
                print(f"CALL {name}: isError={err} out={out[:160]}")
                ok = ok and not err
            err, out = await call(client, "get_material_trace", {"material_id": "M-001"})
            print(f"CALL get_material_trace: isError={err} out={out[:160]}")
            ok = ok and not err
            err, out = await call(client, "get_stats", {})
            print(f"CALL get_stats: isError={err} out={out[:160]}")
            ok = ok and not err
            print("RESULT:", "ALL_9_TOOLS_OK" if ok else "CALL_FAILED")
            return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
