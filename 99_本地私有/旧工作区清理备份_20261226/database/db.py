"""SQLite 数据访问层（PostgreSQL 预留：仅替换连接串即可）。"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime
from typing import Optional

DEFAULT_DB_PATH = os.path.join(os.path.dirname(__file__), "mc_agent.db")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id   TEXT PRIMARY KEY,
    product_id TEXT NOT NULL,
    qty        REAL NOT NULL,
    due_date   TEXT NOT NULL,
    customer   TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS bom_lines (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id  TEXT NOT NULL,
    child_id   TEXT NOT NULL,
    qty_per    REAL NOT NULL,
    scrap_rate REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bom_parent ON bom_lines(parent_id);
CREATE INDEX IF NOT EXISTS idx_bom_child  ON bom_lines(child_id);

CREATE TABLE IF NOT EXISTS inventory (
    material_id   TEXT PRIMARY KEY,
    on_hand       REAL NOT NULL DEFAULT 0,
    on_order      REAL NOT NULL DEFAULT 0,
    safety_stock  REAL NOT NULL DEFAULT 0,
    unit          TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS materials (
    material_id    TEXT PRIMARY KEY,
    name           TEXT DEFAULT '',
    lead_time_days INTEGER NOT NULL DEFAULT 0,
    moq            REAL NOT NULL DEFAULT 0,
    mindel         REAL NOT NULL DEFAULT 0,
    mult          REAL NOT NULL DEFAULT 1,
    scrap_rate     REAL NOT NULL DEFAULT 0,
    unit           TEXT DEFAULT '',
    category       TEXT DEFAULT '',
    supplier       TEXT DEFAULT '',
    unit_price     REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS calculation_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    computed_at TEXT NOT NULL,
    order_count INTEGER NOT NULL,
    material_count INTEGER NOT NULL,
    shortage_count INTEGER NOT NULL,
    purchase_count INTEGER NOT NULL,
    result_json TEXT NOT NULL
);
"""


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """获取 SQLite 连接（Row 工厂，可直接按列名取值）。"""
    path = db_path or DEFAULT_DB_PATH
    # 打包健壮性：安装目录不含 database/（企业数据不进安装包），首次使用自动建目录
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """建表（幂等）+ 旧库列迁移（v0.1.0 → v0.2.0 物料表加列）。"""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        # 旧库迁移：materials 表补 moq/mindel/mult/supplier/unit_price 列
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(materials)")}
        for col, decl in (("moq", "REAL NOT NULL DEFAULT 0"),
                          ("mindel", "REAL NOT NULL DEFAULT 0"),
                          ("mult", "REAL NOT NULL DEFAULT 1"),
                          ("supplier", "TEXT DEFAULT ''"),
                          ("unit_price", "REAL NOT NULL DEFAULT 0")):
            if cols and col not in cols:
                conn.execute(f"ALTER TABLE materials ADD COLUMN {col} {decl}")
        conn.commit()
    finally:
        conn.close()


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
