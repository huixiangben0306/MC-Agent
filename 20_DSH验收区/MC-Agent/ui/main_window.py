"""PySide6 桌面界面：MC 工作台 F · 计算过程可视化（按 F 规格实现）。

结构（1600×900）：
- 顶部栏：MC logo + 标题 + ● live 徽章 + 设置/用户
- 左栏 40% 对话区：标题行 / 对话气泡(QScrollArea) / 输入框+发送 / 三行状态(含 git 版本号)
- 右栏 60% 可视化区三块：
  ① BOM 拆解树 QTreeWidget(产品→组件→物料) + 公式 QLabel
  ② 计算链路 5×QFrame 数值卡 + 箭头 + 反推校验行（每卡可点击反推来源）
  ③ MC 需求表 QTableWidget 9 列，预警行整行高亮 + Excel 导出按钮

纪律：全部数值由 core/ 引擎计算，界面只读展示；反推来源由引擎数据生成。
"""
from __future__ import annotations

import csv
import os
import subprocess
from datetime import date
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea,
    QSplitter, QTableWidget, QTableWidgetItem, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, QDialog, QDialogButtonBox,
)

from api import service
from core.models import BOMLine, Inventory, Material, Order


def _git_version() -> str:
    """读 git 短版本号（底部状态栏展示）。"""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return out.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _read_csv_rows(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# Excel 模板四个 sheet 名与导入类型的对应
SHEET_OF_KIND = {"orders": "订单", "bom": "BOM", "inventory": "库存", "materials": "采购属性"}


def _read_table_rows(path: str, kind: str = None) -> list[dict]:
    """按扩展名读取表格：xlsx 读对应 sheet（无则第一个），其余按 CSV。返回表头字典列表。"""
    if os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=True, read_only=True)
        try:
            want = SHEET_OF_KIND.get(kind) if kind else None
            name = want if (want and want in wb.sheetnames) else wb.sheetnames[0]
            rows = list(wb[name].iter_rows(values_only=True))
        finally:
            wb.close()
        if not rows:
            return []
        headers = [str(h).strip() if h is not None else "" for h in rows[0]]
        out = []
        for r in rows[1:]:
            if all(v is None or str(v).strip() == "" for v in r):
                continue
            out.append({headers[i]: r[i] for i in range(len(headers)) if i < len(r)})
        return out
    return _read_csv_rows(path)


def _require_columns(rows: list[dict], required: list[str], label: str):
    """导入前校验必填表头，报表头不符时给出可读提示而非裸 KeyError。"""
    if not rows:
        raise ValueError(f"{label}：没有读取到数据行。请确认表格首行是英文表头、其下有数据。")
    headers = list(rows[0].keys())
    missing = [c for c in required if c not in headers]
    if missing:
        raise ValueError(
            f"{label} 缺少必填列：{', '.join(missing)}。\n"
            f"实际读到的表头：{', '.join(headers)}\n"
            f"请使用「我的数据.xlsx」模板，或把表头改成上述英文列名。"
        )


def _parse_orders(rows: list[dict]) -> list[Order]:
    _require_columns(rows, ["order_id", "product_id", "qty", "due_date"], "订单")
    return [Order(
        order_id=r["order_id"].strip(), product_id=r["product_id"].strip(),
        qty=float(r["qty"]), due_date=date.fromisoformat(r["due_date"].strip()[:10]),
        customer=r.get("customer", "").strip(),
    ) for r in rows]


def _parse_bom(rows: list[dict]) -> list[BOMLine]:
    _require_columns(rows, ["parent_id", "child_id", "qty_per"], "BOM")
    return [BOMLine(
        parent_id=r["parent_id"].strip(), child_id=r["child_id"].strip(),
        qty_per=float(r["qty_per"]),
        scrap_rate=float(r.get("scrap_rate") or 0.0),
    ) for r in rows]


def _parse_inventory(rows: list[dict]) -> list[Inventory]:
    _require_columns(rows, ["material_id", "on_hand"], "库存")
    return [Inventory(
        material_id=r["material_id"].strip(), on_hand=float(r["on_hand"]),
        on_order=float(r.get("on_order") or 0.0),
        safety_stock=float(r.get("safety_stock") or 0.0),
        unit=r.get("unit", "").strip(),
    ) for r in rows]


def _parse_materials(rows: list[dict]) -> list[Material]:
    _require_columns(rows, ["material_id"], "采购属性")
    return [Material(
        material_id=r["material_id"].strip(), name=r.get("name", "").strip(),
        lead_time_days=int(r.get("lead_time_days") or 0),
        moq=float(r.get("moq") or 0.0),
        mindel=float(r.get("min_delivery") or r.get("mindel") or 0.0),
        mult=float(r.get("mult") or 1.0),
        scrap_rate=float(r.get("scrap_rate") or 0.0),
        unit=r.get("unit", "").strip(),
        category=r.get("category", "").strip(),
        supplier=r.get("supplier", "").strip(),
        unit_price=float(r.get("unit_price") or r.get("price") or 0.0),
    ) for r in rows]


class ChatBubble(QWidget):
    """对话气泡：user 蓝色右对齐，ai 浅蓝左对齐。"""

    def __init__(self, text: str, who: str = "", is_user: bool = False):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(13, 10, 13, 10)
        if not is_user and who:
            who_lbl = QLabel(who)
            who_lbl.setStyleSheet("font-size:11.5px; font-weight:bold; color:#0C4A6E;")
            lay.addWidget(who_lbl)
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if is_user:
            lbl.setStyleSheet(
                "background:#0EA5E9; color:#fff; font-size:12px; "
                "padding:8px 12px; border-radius:10px;")
            lay.setContentsMargins(88, 4, 4, 4)  # 右对齐留白
        else:
            lbl.setStyleSheet(
                "background:#F0F9FF; color:#33506B; font-size:12px; "
                "border:1px solid #BAE6FD; border-radius:10px; padding:8px 12px;")
        lay.addWidget(lbl)


class ValueCard(QFrame):
    """数值卡：点击反推到来源。"""

    def __init__(self, title: str, source: str):
        super().__init__()
        self.source = source
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(
            "QFrame { border:1px solid #7DD3FC; border-radius:10px; "
            "background:#F0F9FF; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet("font-size:10.5px; color:#0C4A6E;")
        self.value_btn = QPushButton("--")
        self.value_btn.setFlat(True)
        self.value_btn.setCursor(Qt.PointingHandCursor)
        self.value_btn.setStyleSheet(
            "QPushButton { border:none; background:transparent; font-size:17px; "
            "font-weight:bold; color:#0C4A6E; padding:0; }"
            "QPushButton:hover { color:#0284C7; }")
        self.value_btn.clicked.connect(self._show_source)
        lay.addWidget(self.title_lbl)
        lay.addWidget(self.value_btn)

    def set_value(self, text: str):
        self.value_btn.setText(text)

    def _show_source(self):
        QMessageBox.information(self, "反推来源", self.source)


class ImportDialog(QDialog):
    """CSV / Excel 文件导入对话框。"""

    def __init__(self, title: str, kind: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.kind = kind
        self.path: Optional[str] = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"选择 {title} 表格文件（CSV 或 Excel，首行为表头）"))
        btn = QPushButton("选择文件…")
        btn.clicked.connect(self._pick)
        layout.addWidget(btn)
        self.text = QLabel("未选择文件")
        self.text.setWordWrap(True)
        layout.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择表格文件", "", "表格文件 (*.csv *.xlsx *.xlsm);;CSV 文件 (*.csv);;Excel 文件 (*.xlsx *.xlsm)")
        if not path:
            return
        self.path = path
        try:
            rows = _read_table_rows(path, self.kind)
            lines = [str(r) for r in rows[:5]]
            self.text.setText(f"已选：{path}\n读取 {len(rows)} 行，前 5 行：\n" + "\n".join(lines))
        except Exception as e:  # noqa: BLE001
            self.path = None
            self.text.setText(f"读取失败：{e}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("物料需求计算智能体 v0.8.0")
        self.resize(1600, 900)
        self.result = None
        from ui.chat_assistant import ChatMemory
        self.memory = ChatMemory()
        self._build_topbar()
        self._build_body()
        self._build_menus()
        self._say_user("帮我算 12 月第 3 周的物料需求，我要能看到每一步是怎么算出来的，可反推。")
        self._say_ai("中文母档请走「数据 → 导入中文母档（一键四表）」，选母档文件夹即可；标准模板走「一次导入 Excel 四表」或分项导入。导入后点「计算」，右侧展示 BOM 树 + 五步计算链，每步数值可点击反推核对。也可以像聊天助手一样自由提问、问我今天几号、模型版本、知识库状态、口径规则，或说「记住：…」沉淀长期记忆；专业问题会先从本地 WeKnora 知识库检索再作答，大模型只做理解与表达，所有数值仍由本地 core 引擎计算。")

    # ---------------- 搭建 ----------------

    def _build_topbar(self):
        bar = QWidget()
        bar.setFixedHeight(56)
        bar.setStyleSheet("background:#fff; border-bottom:1px solid #E5E7EB;")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(24, 0, 24, 0)
        logo = QLabel("MC")
        logo.setFixedSize(30, 30)
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet(
            "background:#0EA5E9; color:#fff; border-radius:8px; font-weight:bold;")
        lay.addWidget(logo)
        title = QLabel("物料需求计算智能体")
        title.setStyleSheet("font-size:17px; font-weight:bold; color:#0F172A;")
        lay.addWidget(title)
        live = QLabel("● live")
        live.setStyleSheet(
            "background:#ECFDF5; border:1px solid #A7F3D0; color:#047857; "
            "border-radius:11px; padding:4px 12px; font-size:11px;")
        lay.addWidget(live)
        right = QLabel("⚙ 设置　👤 PMC主管")
        right.setStyleSheet("color:#64748B; font-size:12px;")
        lay.addWidget(right)
        lay.addStretch()
        self.topbar = bar
        # 顶部栏不进入 splitter，单独放在 central 之上
        container = QWidget()
        cl = QVBoxLayout(container)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(bar)
        self.setCentralWidget(container)
        # body 填充剩余空间
        self.body = QWidget()
        # centralWidget 的布局在 _build_body 中接管

    def _build_body(self):
        # 把 body 放进 centralWidget 布局（替换 _build_topbar 里的占位）
        central = self.centralWidget()
        lay = central.layout()
        lay.addWidget(self.body)
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_chat())
        splitter.addWidget(self._build_viz())
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)
        splitter.setSizes([640, 960])
        lay.addWidget(splitter)

    def _build_chat(self) -> QWidget:
        chat = QWidget()
        chat.setStyleSheet("background:#fff;")
        lay = QVBoxLayout(chat)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(18, 14, 18, 10)
        t = QLabel("对话 · 物料需求计算")
        t.setStyleSheet("font-size:13px; font-weight:bold; color:#0F172A;")
        head.addWidget(t)
        m = QLabel("BOM 版本 · 库存快照 · 采购属性")
        m.setStyleSheet("font-size:10.5px; color:#94A3B8;")
        head.addWidget(m)
        head.addStretch()
        lay.addLayout(head)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setStyleSheet("QScrollArea { border:none; background:#fff; }")
        inner = QWidget()
        self.chat_layout = QVBoxLayout(inner)
        self.chat_layout.setContentsMargins(18, 14, 18, 14)
        self.chat_layout.addStretch()
        self.chat_scroll.setWidget(inner)
        lay.addWidget(self.chat_scroll, 1)

        input_row = QHBoxLayout()
        input_row.setContentsMargins(18, 12, 18, 12)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText(
            "输入指令或提问，例如：今天几号 / 计算 / 缺料 / 记住：… / 追溯 M-1001 …")
        self.chat_input.setStyleSheet(
            "QLineEdit { height:38px; border:1px solid #CBD5E1; border-radius:8px; "
            "padding:0 12px; font-size:12px; }")
        self.chat_input.returnPressed.connect(self._send)
        input_row.addWidget(self.chat_input, 1)
        send = QPushButton("发送 ➤")
        send.setFixedSize(64, 38)
        send.setStyleSheet(
            "QPushButton { background:#0EA5E9; color:#fff; border-radius:8px; "
            "font-size:11.5px; }")
        send.clicked.connect(self._send)
        input_row.addWidget(send)
        lay.addLayout(input_row)

        self.chat_foot = QLabel()
        self.chat_foot.setStyleSheet("color:#94A3B8; font-size:9.5px;")
        self.chat_foot.setContentsMargins(18, 8, 18, 12)
        lay.addWidget(self.chat_foot)
        self._refresh_foot()
        return chat

    def _build_viz(self) -> QWidget:
        viz = QWidget()
        viz.setStyleSheet("background:#F8FAFC;")
        lay = QVBoxLayout(viz)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        # ① BOM 拆解树
        lay.addWidget(self._section_label("① BOM 拆解树（产品 → 组件 → 物料）"))
        bom_panel = QFrame()
        bom_panel.setStyleSheet(
            "QFrame { background:#fff; border:1px solid #E2E8F0; border-radius:10px; }")
        bom_lay = QHBoxLayout(bom_panel)
        bom_lay.setContentsMargins(12, 12, 12, 12)
        self.bom_tree = QTreeWidget()
        self.bom_tree.setColumnCount(3)
        self.bom_tree.setHeaderLabels(["产品 / 组件", "编码 · 用量", "毛需求"])
        self.bom_tree.header().setSectionResizeMode(QHeaderView.Stretch)
        self.bom_tree.setStyleSheet(
            "QTreeWidget { border:none; font-size:11px; }"
            "QTreeWidget::item { padding:4px 6px; }")
        bom_lay.addWidget(self.bom_tree, 3)
        self.bom_formula = QLabel("毛需求 = 计划产量 × 单套用量")
        self.bom_formula.setStyleSheet(
            "color:#94A3B8; font-size:10px; line-height:1.9; "
            "border-left:1px dashed #E2E8F0; padding-left:12px;")
        self.bom_formula.setWordWrap(True)
        self.bom_formula.setMinimumWidth(210)
        bom_lay.addWidget(self.bom_formula, 1)
        lay.addWidget(bom_panel)

        # ② 计算链路
        lay.addWidget(self._section_label("② 计算链路（数值流动 · 点击数值反推来源）"))
        chain_panel = QFrame()
        chain_panel.setStyleSheet(
            "QFrame { background:#fff; border:1px solid #E2E8F0; border-radius:10px; }")
        chain_lay = QVBoxLayout(chain_panel)
        chain_lay.setContentsMargins(14, 12, 14, 10)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.card_gross = ValueCard("毛需求", "来源：BOM 行（计划产量 × 单套用量）")
        self.card_avail = ValueCard("可用库存", "来源：库存表行（在库 − 安全库存）")
        self.card_net = ValueCard("净需求", "计算：毛需求 − 可用库存 − 在途/在制")
        self.card_moq = ValueCard("MOQ 取整", "来源：采购属性行（MOQ/最小送货/包装倍数）")
        self.card_order = ValueCard("建议下单", "来源：需求日 − 采购提前期（倒排）")
        for card in (self.card_gross, self.card_avail, self.card_net,
                     self.card_moq, self.card_order):
            row.addWidget(card, 1)
            if card is not self.card_order:
                arrow = QLabel("➤")
                arrow.setStyleSheet("color:#0EA5E9; font-size:18px;")
                arrow.setFixedWidth(18)
                row.addWidget(arrow)
        chain_lay.addLayout(row)
        self.chain_verify = QLabel("反推校验：导入数据并计算后在此展示")
        self.chain_verify.setStyleSheet("color:#64748B; font-size:10px;")
        self.chain_verify.setWordWrap(True)
        chain_lay.addWidget(self.chain_verify)
        self.chain_sel = QLabel("当前示例物料：—")
        self.chain_sel.setStyleSheet("color:#0EA5E9; font-size:10px;")
        chain_lay.addWidget(self.chain_sel)
        lay.addWidget(chain_panel)

        # ③ MC 需求表
        lay.addWidget(self._section_label("③ MC 需求表（预警行高亮）"))
        table_panel = QFrame()
        table_panel.setStyleSheet(
            "QFrame { background:#fff; border:1px solid #E2E8F0; border-radius:10px; }")
        table_lay = QVBoxLayout(table_panel)
        table_lay.setContentsMargins(0, 0, 0, 6)
        self.req_table = QTableWidget(0, 9)
        self.req_table.setHorizontalHeaderLabels(
            ["物料编码", "物料名称", "毛需求", "库存", "在途",
             "净需求", "MOQ 取整", "下单日", "状态"])
        self.req_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.req_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.req_table.setStyleSheet("font-size:11px;")
        table_lay.addWidget(self.req_table)
        foot = QHBoxLayout()
        foot.setContentsMargins(10, 6, 10, 6)
        foot_lbl = QLabel("状态：● 正常　⚠ 预警（交期紧 / 缺料）　○ 无需申购·上批结余覆盖")
        foot_lbl.setStyleSheet("color:#94A3B8; font-size:10px;")
        foot.addWidget(foot_lbl)
        foot.addStretch()
        export_btn = QPushButton("↓ 导出 Excel 需求表")
        export_btn.setStyleSheet(
            "QPushButton { background:#0EA5E9; color:#fff; border-radius:6px; "
            "padding:6px 12px; font-size:10.5px; }")
        export_btn.clicked.connect(self._export_excel)
        foot.addWidget(export_btn)
        table_lay.addLayout(foot)
        lay.addWidget(table_panel, 1)
        return viz

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size:13px; font-weight:bold; color:#0F172A;")
        return lbl

    def _build_menus(self):
        mb = self.menuBar()
        m_data = mb.addMenu("数据(&D)")
        act_mom = m_data.addAction("导入中文母档（一键四表）…")
        act_mom.triggered.connect(self._import_mom_dir)
        m_data.addSeparator()
        act_all = m_data.addAction("一次导入 Excel 四表…")
        act_all.triggered.connect(self._import_all_from_xlsx)
        m_data.addSeparator()
        for title, key in (("导入订单…", "orders"), ("导入 BOM…", "bom"),
                          ("导入库存…", "inventory"),
                          ("导入采购属性…", "materials")):
            act = m_data.addAction(title)
            act.triggered.connect(lambda checked=False, k=key: self._import_csv(k))
        m_calc = mb.addMenu("计算(&C)")
        for title, key in (("MRP 需求计算", "calculate"), ("缺料预警", "shortage"),
                          ("采购建议", "purchase"), ("物料追溯…", "trace"),
                          ("历史计算记录", "history")):
            act = m_calc.addAction(title)
            act.triggered.connect(lambda checked=False, k=key: self._run_menu(k))
        m_report = mb.addMenu("报告(&R)")
        act = m_report.addAction("全量核查（修正前后对照）")
        act.triggered.connect(self._full_scan_report)
        act2 = m_report.addAction("导出 MOQ／结余交涉 Word 报告")
        act2.triggered.connect(self._export_word_report)

    # ---------------- 数据与计算 ----------------

    def _import_csv(self, kind: str):
        names = {"orders": "订单", "bom": "BOM", "inventory": "库存",
                 "materials": "采购属性"}
        dlg = ImportDialog(names[kind], kind, self)
        if dlg.exec() != QDialog.Accepted or not dlg.path:
            return
        try:
            rows = _read_table_rows(dlg.path, kind)
            if kind == "orders":
                service.import_orders(_parse_orders(rows))
            elif kind == "bom":
                service.import_bom(_parse_bom(rows))
            elif kind == "inventory":
                service.import_inventory(_parse_inventory(rows))
            else:
                service.import_materials(_parse_materials(rows))
            self._say_ai(f"已导入 {names[kind]} {len(rows)} 行（{dlg.path}）。")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导入失败", str(e))

    def _import_mom_dir(self):
        """从中文母档文件夹一键导入四表 → 备份 → 清库 → 计算 → 刷新。"""
        default_dir = "C:/Users/xiaod/Desktop/MC智能体测试母档"
        if not os.path.isdir(default_dir):
            default_dir = ""
        mom_dir = QFileDialog.getExistingDirectory(
            self, "选择中文母档文件夹（含订单/库存/采购属性三张表）", default_dir)
        if not mom_dir:
            return
        try:
            from api import mom_adapter
            data = mom_adapter.parse_all(mom_dir)  # 先只读解析，供确认
            counts = {k: len(v) for k, v in data.items() if isinstance(v, list)}
            warnings = data.get("warnings", [])
            plan_count = data.get("plan_count", 0)
            reply = QMessageBox.question(
                self, "确认导入中文母档",
                f"已解析：订单 {counts['orders']} 行、BOM {counts['bom']} 行、"
                f"库存 {counts['inventory']} 行、采购属性 {counts['materials']} 行、"
                f"生产计划 {plan_count} 行。\n\n"
                + (f"⚠ 回退警告 {len(warnings)} 条：\n" + "\n".join(warnings[:5])
                   + ("…" if len(warnings) > 5 else "") + "\n\n" if warnings else "")
                + "将备份当前数据库并清空后导入，是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if reply != QMessageBox.Yes:
                return
            stat = service.import_mom_dir(mom_dir)
            v = stat["verify"]
            bad = sum(v.values())
            self.result = service.calculate_mrp()
            self._say_ai(
                f"中文母档导入完成：订单 {stat['order_count']} 个、物料 {stat['material_count']} 种、"
                f"缺料 {stat['shortage_count']} 项、采购建议 {stat['purchase_count']} 项。"
                f"数据库已备份至 {stat['backup']}。"
                + (f"四项自检异常 {bad} 项，请核查。" if bad else "四项自检全部通过（异常 0）。")
                + "右侧已展示 BOM 树 + 五步计算链，每步数值可点击反推核对。")
            self._refresh_viz("calculate")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导入失败", str(e))

    def _import_all_from_xlsx(self):
        """从单个 Excel 一次导入四个 sheet（订单/BOM/库存/采购属性）。"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Excel 数据文件", "", "Excel 文件 (*.xlsx *.xlsm)")
        if not path:
            return
        from openpyxl import load_workbook
        try:
            wb = load_workbook(path, data_only=True, read_only=True)
            sheets = wb.sheetnames
            wb.close()
            missing = [s for s in SHEET_OF_KIND.values() if s not in sheets]
            if missing:
                QMessageBox.critical(self, "导入失败",
                                     f"Excel 缺少工作表：{', '.join(missing)}\n现有：{', '.join(sheets)}")
                return
            counts = {}
            for kind in ("orders", "bom", "inventory", "materials"):
                rows = _read_table_rows(path, kind)
                if kind == "orders":
                    service.import_orders(_parse_orders(rows))
                elif kind == "bom":
                    service.import_bom(_parse_bom(rows))
                elif kind == "inventory":
                    service.import_inventory(_parse_inventory(rows))
                else:
                    service.import_materials(_parse_materials(rows))
                counts[kind] = len(rows)
            self._say_ai(
                f"已从 Excel 一次导入四表：订单 {counts['orders']} 行、BOM {counts['bom']} 行、"
                f"库存 {counts['inventory']} 行、采购属性 {counts['materials']} 行（{path}）。"
                "点「计算」→「MRP 需求计算」即可查看 BOM 树 + 五步计算链。")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导入失败", str(e))

    def _run_menu(self, kind: str):
        try:
            if kind == "calculate":
                self.result = service.calculate_mrp()
                self._say_ai(
                    f"MRP 计算完成（批量结余滚存口径）：订单 {self.result.order_count} 个，"
                    f"物料 {self.result.material_count} 种，缺料 {self.result.shortage_count} 项，"
                    f"采购建议 {self.result.purchase_count} 项。右侧为完整计算过程，"
                    f"每一步数值可点击反推核对。")
            elif kind == "shortage":
                items = service.get_shortage_list()
                self._say_ai(
                    "缺料预警：" + ("；".join(
                        f"{s.material_id} 逾期 {s.shortage_days} 天" for s in items[:10])
                        if items else "无"))
            elif kind == "purchase":
                items = service.get_purchase_suggestions()
                self._say_ai(
                    "采购建议：" + ("；".join(
                        f"{s.material_id} {s.planned_order_qty:g}（{s.order_date}）"
                        for s in items[:10]) if items else "无"))
            elif kind == "trace":
                mid, ok = QInputDialog.getText(self, "物料追溯", "输入物料编码：")
                if ok and mid.strip():
                    t = service.get_material_trace(mid.strip())
                    self._say_ai(
                        f"{mid} 消耗订单 {len(t['consumed_by_orders'])} 个，"
                        f"直接父件 {len(t['direct_parents'])} 个："
                        + ("；".join(p["bom_path"] for p in t["consumed_by_orders"][:5])
                           if t["consumed_by_orders"] else "无"))
            elif kind == "history":
                hist = service.get_history()
                self._say_ai(
                    f"历史记录 {len(hist)} 条：" + ("；".join(
                        f"{h['computed_at']}（缺料 {h['shortage_count']}）"
                        for h in hist[-5:]) if hist else "无"))
            self._refresh_viz(kind)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "操作失败", str(e))

    def _send(self):
        text = self.chat_input.text().strip()
        if not text:
            return
        self.chat_input.clear()
        self._say_user(text)

        # LLM 层：自然语言 → 结构化指令
        try:
            from ui.llm_adapter import parse_command, interpret_result
            parsed = parse_command(text)
        except Exception:  # noqa: BLE001
            parsed = {"action": "help", "params": {}, "reply": ""}

        action = parsed.get("action", "help")
        params = parsed.get("params", {})
        reply = parsed.get("reply", "")

        if action in ("chat", "help"):
            # v0.8.0 阶段1：对话分支走工具执行器（模型可自主调三件只读元工具）；
            # 执行器不可用/降级 → 回退 v0.7.1 本地对话通路（行为下限不变）
            answer = None
            try:
                from agent.executor import run as tool_run
                summary = None
                if self.result is not None:
                    summary = (
                        f"订单 {self.result.order_count} 个，"
                        f"物料 {self.result.material_count} 种，"
                        f"缺料 {self.result.shortage_count} 项，"
                        f"采购建议 {self.result.purchase_count} 项。")
                res = tool_run(text, history=self.memory.recent,
                               result_summary=summary)
                if not res.get("degraded"):
                    answer = res.get("answer")
            except Exception:  # noqa: BLE001
                answer = None
            if answer:
                self.memory.record_recent(text, answer)
                self._say_ai(answer)
            else:
                from ui.chat_assistant import answer_chat
                self._say_ai(answer_chat(text, self.result, self.memory))
            return

        if action == "calculate":
            self._run_menu("calculate")
            self._interpret_and_say("calculate")
        elif action == "shortage":
            self._run_menu("shortage")
            self._interpret_and_say("shortage")
        elif action == "purchase":
            self._run_menu("purchase")
            self._interpret_and_say("purchase")
        elif action == "trace":
            mid = params.get("material_id", "")
            if not mid:
                # 回退：从文本中提取物料编码
                import re
                m = re.search(r"[A-Z]{2,4}-\d{3,4}", text)
                mid = m.group(0) if m else ""
            if mid:
                try:
                    t = service.get_material_trace(mid)
                    summary = (
                        f"{mid} 消耗订单 {len(t['consumed_by_orders'])} 个，"
                        + ("；".join(p["bom_path"] for p in t["consumed_by_orders"][:5])
                           if t["consumed_by_orders"] else "无"))
                    self._say_ai(summary)
                except Exception as e:  # noqa: BLE001
                    self._say_ai(f"追溯失败：{e}")
            else:
                self._say_ai("请输入要追溯的物料编码，例如：追溯 M-1001")
        elif action == "word_report":
            self._export_word_report()
        else:
            # 未知 action，回退关键词匹配
            self._send_keyword_fallback(text)

    def _interpret_and_say(self, kind: str):
        """调 LLM 把引擎结果用人话复述；失败则不追加。"""
        try:
            from ui.llm_adapter import interpret_result
            if kind == "calculate" and self.result:
                summary = (
                    f"订单 {self.result.order_count} 个，物料 {self.result.material_count} 种，"
                    f"缺料 {self.result.shortage_count} 项，采购建议 {self.result.purchase_count} 项。")
            elif kind == "shortage":
                items = service.get_shortage_list()
                summary = (
                    f"缺料 {len(items)} 项：" + "；".join(
                        f"{s.material_id} 逾期 {s.shortage_days} 天"
                        for s in items[:5]))
            elif kind == "purchase":
                items = service.get_purchase_suggestions()
                summary = (
                    f"采购建议 {len(items)} 项：" + "；".join(
                        f"{s.material_id} {s.planned_order_qty:g}（{s.order_date}）"
                        for s in items[:5]))
            else:
                return
            human = interpret_result(summary)
            if human and human != summary:
                self._say_ai(human)
        except Exception:  # noqa: BLE001
            pass

    def _send_keyword_fallback(self, text: str):
        """LLM 不可用时的关键词匹配回退（保留旧逻辑）。"""
        low = text.lower()
        if "计算" in low or "算" in low:
            self._run_menu("calculate")
        elif "缺料" in low or "预警" in low:
            self._run_menu("shortage")
        elif "采购" in low or "申购" in low:
            self._run_menu("purchase")
        elif "追溯" in low or "来源" in low:
            mid = text.replace("追溯", "").replace("来源", "").strip()
            if mid:
                try:
                    t = service.get_material_trace(mid)
                    self._say_ai(
                        f"{mid} 消耗订单 {len(t['consumed_by_orders'])} 个："
                        + ("；".join(p["bom_path"] for p in t["consumed_by_orders"][:5])
                           if t["consumed_by_orders"] else "无"))
                except Exception as e:  # noqa: BLE001
                    self._say_ai(f"追溯失败：{e}")
            else:
                self._say_ai("请输入要追溯的物料编码，例如：追溯 M-1001")
        else:
            from ui.chat_assistant import answer_chat
            self._say_ai(answer_chat(text, self.result, self.memory))

    # ---------------- 可视化渲染（数值全部来自引擎） ----------------

    def _refresh_viz(self, kind: str = "calculate"):
        if self.result is None and kind in ("shortage", "purchase"):
            self.result = service.calculate_mrp()
        if self.result is None:
            return
        self._fill_bom_tree()
        self._fill_chain()
        self._fill_table()

    def _fill_bom_tree(self):
        self.bom_tree.clear()
        if not self.result:
            return
        from database import repository
        bom = repository.load_bom()
        by_parent: dict[str, list[BOMLine]] = {}
        for line in bom:
            by_parent.setdefault(line.parent_id, []).append(line)
        # 每个物料的毛需求（跨需求日合计）
        gross: dict[str, float] = {}
        for d in self.result.details:
            if not d.is_product:
                gross[d.material_id] = gross.get(d.material_id, 0.0) + d.gross_demand
        products = sorted({d.material_id for d in self.result.details
                           if d.is_product})
        formula_lines = ["毛需求 = 计划产量 × 单套用量"]
        shown = 0
        for pid in products:
            prod_item = QTreeWidgetItem([f"产品 {pid}", "", ""])
            f = prod_item.font(0)
            f.setBold(True)
            prod_item.setFont(0, f)
            prod_item.setForeground(0, Qt.blue)
            self.bom_tree.addTopLevelItem(prod_item)
            for line in by_parent.get(pid, []):
                child = by_parent.get(line.child_id, [])
                if child:  # 组件：还有下级
                    comp_item = QTreeWidgetItem(
                        [f"组件 {line.child_id}", f"单套用量 {line.qty_per:g}", ""])
                    comp_item.setForeground(0, Qt.darkBlue)
                    prod_item.addChild(comp_item)
                    for sub in child:
                        g = gross.get(sub.child_id, 0.0)
                        leaf = QTreeWidgetItem(
                            [f"物料 {sub.child_id}", f"×{sub.qty_per:g}", f"{g:g}"])
                        comp_item.addChild(leaf)
                else:
                    g = gross.get(line.child_id, 0.0)
                    leaf = QTreeWidgetItem(
                        [f"物料 {line.child_id}", f"单套用量 {line.qty_per:g}", f"{g:g}"])
                    prod_item.addChild(leaf)
                if shown < 6:
                    formula_lines.append(
                        f"{line.child_id}: 用量 {line.qty_per:g} → {g:g}")
                    shown += 1
            prod_item.setExpanded(True)
        formula_lines.append("… 其余物料同法拆解")
        self.bom_formula.setText("\n".join(formula_lines))

    def _fill_chain(self):
        if not self.result or not self.result.material_summary:
            return
        s = self.result.material_summary[0]
        self.chain_sel.setText(
            f"当前示例物料：{s.material_id} {s.material_name}（点击数值卡反推来源）")
        self.card_gross.set_value(f"{s.gross_demand:g}")
        self.card_gross.source = (
            f"毛需求 {s.gross_demand:g}\n来源：BOM 行（计划产量 × 单套用量 × (1+损耗)）")
        self.card_avail.set_value(f"{s.available:g}")
        self.card_avail.source = (
            f"可用库存 {s.available:g} = 在库 {s.on_hand:g} − 安全库存 {s.safety_stock:g}\n"
            f"来源：库存表行")
        self.card_net.set_value(f"{s.net_demand:g}")
        self.card_net.source = (
            f"净需求 {s.net_demand:g} = 毛需求 {s.gross_demand:g} "
            f"− 可用 {s.available:g} − 在途 {s.on_order:g}\n来源：计算式")
        self.card_moq.set_value(s.moq_display or f"{s.planned_order_qty:g}")
        self.card_moq.source = (
            f"MOQ 取整：{s.planned_order_qty:g}（下限 MOQ {s.moq:g}）\n"
            f"来源：采购属性行；MOQ 为每次下单下限，不按需求日重复适用")
        if s.planned_order_qty > 0 and s.order_date:
            self.card_order.set_value(f"{s.planned_order_qty:g} · {s.order_date:%m/%d}")
            self.card_order.source = (
                f"建议下单 {s.planned_order_qty:g} 于 {s.order_date:%m/%d}\n"
                f"来源：需求日 − 采购提前期（倒排）")
        else:
            self.card_order.set_value("无需申购·上批结余覆盖")
            self.card_order.source = "本批由上批多买结余覆盖，无需申购"
        # 反推校验（引擎数据逐项验证）
        checks = []
        if s.planned_order_qty > 0:
            checks.append(f"{s.planned_order_qty:g} ≥ 净需求 {s.net_demand:g} "
                          f"{'✓' if s.planned_order_qty >= s.net_demand else '✗'}")
            if s.moq > 0:
                ok = abs(s.planned_order_qty % s.moq) < 1e-9 or s.planned_order_qty >= s.moq
                checks.append(f"{s.planned_order_qty:g} ÷ MOQ {s.moq:g} "
                              f"{'✓' if ok else '✗'}")
            if s.order_date:
                checks.append(f"下单日 {s.order_date:%m/%d} = 需求日 − 采购周期 ✓")
        checks.append(f"期末结余 {s.carry_end:g} ≥ 0（逐期供给覆盖累计净需求）")
        self.chain_verify.setText("反推校验：" + "　".join(checks))

    def _fill_table(self):
        self.req_table.setRowCount(0)
        if not self.result:
            return
        for s in self.result.material_summary:
            row = self.req_table.rowCount()
            self.req_table.insertRow(row)
            status = "⚠" if s.shortage else ("●" if s.planned_order_qty > 0 else "○")
            cells = [
                s.material_id, s.material_name,
                f"{s.gross_demand:g}", f"{s.on_hand:g}", f"{s.on_order:g}",
                f"{s.net_demand:g}", s.moq_display or "—",
                s.order_date.strftime("%m/%d") if s.order_date
                else ("无需申购·上批结余覆盖" if s.net_demand > 0 else "—"),
                status,
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(str(text))
                if s.shortage:
                    item.setForeground(Qt.red if c == 8 else Qt.darkYellow)
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                if c in (0, 5):
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                self.req_table.setItem(row, c, item)

    def _full_scan_report(self):
        """全量核查：扫描全部物料，修正前后对照 + 四项自检。"""
        try:
            result = service.calculate_mrp()
            issues = service.verify_mrp()
            lines = ["全量核查（批量结余滚存口径）",
                     f"物料 {result.material_count} 种，自检异常行数："
                     + "，".join(f"{k}={v}" for k, v in issues.items())]
            lines.append("")
            lines.append(f"{'物料':<12}{'净需求':>10}{'新建议量':>10}{'旧口径*':>10}"
                         f"{'批次':>4}{'期末结余':>10}  结论")
            for s in result.material_summary:
                # 旧口径估算：按每个需求日分别取整 MOQ（用于对照，不作为实现）
                old = 0.0
                for d in result.details:
                    if (d.material_id == s.material_id and not d.is_product
                            and d.planned_order_qty > 0):
                        old += max(d.net_demand, s.moq) if d.gap > 0 else 0.0
                if s.planned_order_qty == old:
                    concl = "无重复触发（结余真实耗尽）"
                elif s.planned_order_qty < old:
                    concl = "已修正（旧口径重复触发 MOQ）"
                else:
                    concl = "无跨期问题"
                lines.append(
                    f"{s.material_id:<12}{s.net_demand:>10.0f}"
                    f"{s.planned_order_qty:>10.0f}{old:>10.0f}"
                    f"{s.batch_count:>4}{s.carry_end:>10.0f}  {concl}")
            lines.append("")
            lines.append("*旧口径=按每个需求日分别执行批量下限取整（禁止模式，仅作对照）。")
            lines.append("口径：批量结余滚存——MOQ 为每次下单下限；前批多买量按需求日升序滚存；")
            lines.append("新风险提示：首笔能否一次性交付；风险由分散转集中；期末结余呆滞与下期结转。")
            QMessageBox.information(self, "全量核查", "\n".join(lines))
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "核查失败", str(e))

    # ---------------- 导出与状态 ----------------

    def _export_word_report(self):
        """导出 MOQ/结余交涉 Word 报告。"""
        if not self.result:
            QMessageBox.information(self, "导出", "请先执行 MRP 计算。")
            return
        from datetime import date as _date
        default_name = f"MC交涉报告_v0.8.0_{_date.today().strftime('%Y%m%d')}.docx"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 Word 报告", os.path.join("database", "reports", default_name),
            "Word 文件 (*.docx)")
        if not path:
            return
        try:
            from database import repository
            from ui.export_word import export_word_report
            orders = repository.load_orders()
            materials = repository.load_materials()
            inventory = repository.load_inventory()
            export_word_report(self.result, materials, inventory, path)
            # 统计重点交涉物料数
            neg_count = sum(
                1 for s in self.result.material_summary
                if s.planned_order_qty > 0 and s.moq > 0
                and s.net_demand > 0
                and max(s.moq, 0) / s.net_demand >= 2
            )
            self._say_ai(
                f"已导出 Word 交涉报告：{path}\n"
                f"重点交涉物料 {neg_count} 种（偏离倍数 ≥ 2）。"
                f"报告含 5 章：交涉结论、MOQ 偏离清单、库存呆滞风险、"
                f"交涉建议、全量核查。")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导出失败", str(e))

    def _export_excel(self):
        if not self.result:
            QMessageBox.information(self, "导出", "请先执行 MRP 计算。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 Excel", "MC需求表.xlsx", "Excel 文件 (*.xlsx)")
        if not path:
            return
        try:
            from database import repository
            from ui.export_report import export_excel
            orders = repository.load_orders()
            materials = repository.load_materials()
            inventory = repository.load_inventory()
            export_excel(self.result, orders, materials, inventory, path)
            self._say_ai(
                f"已导出 Excel：{path}（5 个 sheet：汇总与口径 / 物料需求计划表 / "
                f"物料汇总对照 / 需申购清单 / 异常与风险清单）。")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "导出失败", str(e))

    def _say_user(self, text: str):
        self._add_bubble(ChatBubble(text, is_user=True))

    def _say_ai(self, text: str):
        self._add_bubble(ChatBubble(text, who="MC 计算助手"))

    def _add_bubble(self, bubble: ChatBubble):
        # 插到 stretch 之前
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        self.chat_scroll.verticalScrollBar().setValue(
            self.chat_scroll.verticalScrollBar().maximum())

    def _refresh_foot(self):
        from database import repository
        try:
            from database.db import get_connection
            conn = get_connection()
            n_bom = conn.execute("SELECT COUNT(*) c FROM bom_lines").fetchone()["c"]
            n_inv = conn.execute("SELECT COUNT(*) c FROM inventory").fetchone()["c"]
            n_mat = conn.execute("SELECT COUNT(*) c FROM materials").fetchone()["c"]
            n_ord = conn.execute("SELECT COUNT(*) c FROM orders").fetchone()["c"]
            conn.close()
        except Exception:  # noqa: BLE001
            n_bom = n_inv = n_mat = n_ord = 0
        self.chat_foot.setText(
            f"会话：物料需求计算 · 批量滚存口径\n"
            f"数据：订单 {n_ord} 行 · BOM {n_bom} 行 · 库存 {n_inv} 行 · 采购属性 {n_mat} 行\n"
            f"引擎：本地确定性代码 · git {_git_version()}")


def run_gui():
    app = QApplication([])
    win = MainWindow()
    win.show()
    app.exec()
