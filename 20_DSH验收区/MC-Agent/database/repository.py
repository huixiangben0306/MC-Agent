"""仓储层：把 core 数据模型在 SQLite 表之间搬运（纯 CRUD，不含 MRP 业务逻辑）。"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from typing import Optional

from core.models import BOMLine, Inventory, Material, Order
from database.db import get_connection, init_db, now_str


def _parse_date(value) -> date:
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


# ---------------- 订单 ----------------

def upsert_orders(orders: list[Order], db_path: Optional[str] = None) -> int:
    conn = get_connection(db_path)
    try:
        for o in orders:
            conn.execute(
                "INSERT INTO orders(order_id, product_id, qty, due_date, customer) "
                "VALUES(?,?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET "
                "product_id=excluded.product_id, qty=excluded.qty, "
                "due_date=excluded.due_date, customer=excluded.customer",
                (o.order_id, o.product_id, o.qty, o.due_date.isoformat(), o.customer),
            )
        conn.commit()
        return len(orders)
    finally:
        conn.close()


def load_orders(db_path: Optional[str] = None) -> list[Order]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("SELECT * FROM orders ORDER BY due_date, order_id").fetchall()
        return [Order(
            order_id=r["order_id"], product_id=r["product_id"], qty=r["qty"],
            due_date=_parse_date(r["due_date"]), customer=r["customer"] or "",
        ) for r in rows]
    finally:
        conn.close()


def clear_orders(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("DELETE FROM orders")
        conn.commit()
    finally:
        conn.close()


# ---------------- BOM ----------------

def upsert_bom(lines: list[BOMLine], db_path: Optional[str] = None) -> int:
    conn = get_connection(db_path)
    try:
        for line in lines:
            conn.execute(
                "INSERT INTO bom_lines(parent_id, child_id, qty_per, scrap_rate) "
                "VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "parent_id=excluded.parent_id, child_id=excluded.child_id, "
                "qty_per=excluded.qty_per, scrap_rate=excluded.scrap_rate",
                (line.parent_id, line.child_id, line.qty_per, line.scrap_rate),
            )
        conn.commit()
        return len(lines)
    finally:
        conn.close()


def load_bom(db_path: Optional[str] = None) -> list[BOMLine]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("SELECT * FROM bom_lines ORDER BY parent_id, child_id").fetchall()
        return [BOMLine(parent_id=r["parent_id"], child_id=r["child_id"],
                        qty_per=r["qty_per"], scrap_rate=r["scrap_rate"]) for r in rows]
    finally:
        conn.close()


# ---------------- 库存 ----------------

def upsert_inventory(items: list[Inventory], db_path: Optional[str] = None) -> int:
    conn = get_connection(db_path)
    try:
        for inv in items:
            conn.execute(
                "INSERT INTO inventory(material_id, on_hand, on_order, safety_stock, unit) "
                "VALUES(?,?,?,?,?) ON CONFLICT(material_id) DO UPDATE SET "
                "on_hand=excluded.on_hand, on_order=excluded.on_order, "
                "safety_stock=excluded.safety_stock, unit=excluded.unit",
                (inv.material_id, inv.on_hand, inv.on_order, inv.safety_stock, inv.unit),
            )
        conn.commit()
        return len(items)
    finally:
        conn.close()


def load_inventory(db_path: Optional[str] = None) -> list[Inventory]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("SELECT * FROM inventory ORDER BY material_id").fetchall()
        return [Inventory(material_id=r["material_id"], on_hand=r["on_hand"],
                          on_order=r["on_order"], safety_stock=r["safety_stock"],
                          unit=r["unit"] or "") for r in rows]
    finally:
        conn.close()


# ---------------- 物料主数据 ----------------

def upsert_materials(items: list[Material], db_path: Optional[str] = None) -> int:
    conn = get_connection(db_path)
    try:
        for m in items:
            conn.execute(
                "INSERT INTO materials(material_id, name, lead_time_days, moq, "
                "mindel, mult, scrap_rate, unit, category, supplier, unit_price) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(material_id) DO UPDATE SET name=excluded.name, "
                "lead_time_days=excluded.lead_time_days, moq=excluded.moq, "
                "mindel=excluded.mindel, mult=excluded.mult, "
                "scrap_rate=excluded.scrap_rate, unit=excluded.unit, "
                "category=excluded.category, supplier=excluded.supplier, "
                "unit_price=excluded.unit_price",
                (m.material_id, m.name, m.lead_time_days, m.moq, m.mindel,
                 m.mult, m.scrap_rate, m.unit, m.category, m.supplier,
                 m.unit_price),
            )
        conn.commit()
        return len(items)
    finally:
        conn.close()


def load_materials(db_path: Optional[str] = None) -> list[Material]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute("SELECT * FROM materials ORDER BY material_id").fetchall()
        return [Material(material_id=r["material_id"], name=r["name"] or "",
                        lead_time_days=r["lead_time_days"], moq=r["moq"],
                        mindel=r["mindel"], mult=r["mult"],
                        scrap_rate=r["scrap_rate"], unit=r["unit"] or "",
                        category=r["category"] or "",
                        supplier=r["supplier"] or "",
                        unit_price=r["unit_price"]) for r in rows]
    finally:
        conn.close()


# ---------------- 计算历史 ----------------

def save_history(result, db_path: Optional[str] = None) -> int:
    """把一次 MRP 计算结果落库（result_json 全量存档，可回溯）。"""
    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO calculation_history(computed_at, order_count, material_count, "
            "shortage_count, purchase_count, result_json) VALUES(?,?,?,?,?,?)",
            (result.computed_at or now_str(), result.order_count, result.material_count,
             result.shortage_count, result.purchase_count,
             json.dumps(result.to_dict(), ensure_ascii=False)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def load_history(limit: int = 50, db_path: Optional[str] = None) -> list[dict]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM calculation_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
