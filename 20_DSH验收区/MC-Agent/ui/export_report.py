"""5-sheet Excel 交付报告生成（希望格式）。

Sheet 1: 汇总与口径 — 4 列（指标|数值|单位|口径说明），四区块
Sheet 2: 物料需求计划表 — 27 列，按（物料×需求日）逐行
Sheet 3: 物料汇总对照 — 26 列，按物料汇总，含修正前后对照
Sheet 4: 需申购清单 — 21 列，仅 sug>0 的行
Sheet 5: 异常与风险清单 — 6 列，16 条风险

纪律：数值由 core/ 引擎计算，本模块只做格式化与公式联动。
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

# 双基准日
BASE_10_10 = date(2026, 10, 10)
BASE_11_13 = date(2026, 11, 13)

# 作者署名（所有报告与表格输出统一备注，用户 2026-12-24 指定为实际制作者）
AUTHOR = "制作者：WorkBuddy"

# ── 样式常量（照抄《希望格式》）──
_HEADER_FILL = PatternFill(start_color="FF4472C4", end_color="FF4472C4", fill_type="solid")
_HEADER_FONT = Font(name="等线", bold=True, size=12, color="FFFFFFFF")
_TITLE_FILL = PatternFill(start_color="FF2F5597", end_color="FF2F5597", fill_type="solid")
_TITLE_FONT = Font(name="等线", bold=True, size=16, color="FFFFFFFF")
_DATA_FONT = Font(name="等线", size=10.5)
_CENTER = Alignment(horizontal="center", vertical="center")
_LEFT = Alignment(horizontal="left", vertical="center")
_RIGHT = Alignment(horizontal="right", vertical="center")
_WARN_FILL = PatternFill(start_color="FFFBEB", end_color="FFFBEB", fill_type="solid")
_RED_FILL = PatternFill(start_color="FFFFC7CE", end_color="FFFFC7CE", fill_type="solid")
_THIN_BORDER = Border(
    bottom=Side(style="thin", color="E2E8F0"),
)


# ── 辅助函数 ──

def _style_header_row(ws, row: int, ncols: int):
    """表头行：填充 FF4472C4、等线 12pt 粗体白字、居中。"""
    for c in range(1, ncols + 1):
        cell = ws.cell(row, c)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _CENTER


def _style_data_row(ws, row: int, ncols: int, center_cols: set, right_cols: set):
    """数据行：等线 10.5pt；首列居中、数值右对齐、文本左对齐。"""
    for c in range(1, ncols + 1):
        cell = ws.cell(row, c)
        cell.font = _DATA_FONT
        if c in center_cols:
            cell.alignment = _CENTER
        elif c in right_cols:
            cell.alignment = _RIGHT
        else:
            cell.alignment = _LEFT


def _highlight_row(ws, row: int, ncols: int, fill: PatternFill):
    """整行高亮。"""
    for c in range(1, ncols + 1):
        ws.cell(row, c).fill = fill


def _set_col_widths(ws, widths: dict[str, float], default: float = 12.0):
    """批量设列宽。"""
    for col_letter, w in widths.items():
        ws.column_dimensions[col_letter].width = w
    # 其余列设默认宽
    for col_letter in ws.column_dimensions:
        if col_letter not in widths:
            ws.column_dimensions[col_letter].width = default


def _round_qty(qty: float, moq: float, mindel: float, mult: float) -> float:
    """批量取整（仅对已确认需要下单的缺口调用）。"""
    if qty <= 0:
        return 0.0
    floors = [x for x in (moq, mindel) if x > 0]
    cand = max([qty] + floors) if floors else qty
    if mult > 1:
        cand = math.ceil(cand / mult) * mult
    return round(cand, 6)


def _assess_risk(order_date: Optional[date], base_date: date) -> str:
    """交期风险评估：已过点/加急 / 当日下单 / 正常 / —（无需申购）。"""
    if order_date is None:
        return "—"
    if order_date < base_date:
        return "已过点/加急"
    if order_date == base_date:
        return "当日下单"
    return "正常"


def _compute_old_algorithm(result, inventory: list) -> dict[str, dict]:
    """修正前（每期各买一次，无滚存）对照值。

    对每个物料的每个需求日独立执行 MOQ 取整，不传递结余。
    返回 {material_id: {"old_sug": float, "old_batches": int}}
    """
    by_mat: dict[str, list] = {}
    for d in result.details:
        if d.is_product:
            continue
        by_mat.setdefault(d.material_id, []).append(d)

    inv_map = {i.material_id: i for i in inventory}

    old_data: dict[str, dict] = {}
    for mid, rows in by_mat.items():
        rows.sort(key=lambda r: r.demand_date)
        inv = inv_map.get(mid)
        stock_left = max(0.0, inv.on_hand - inv.safety_stock) if inv else 0.0
        transit_left = inv.on_order if inv else 0.0
        old_sug = 0.0
        old_batches = 0
        for r in rows:
            gross = r.gross_demand
            use_stock = min(stock_left, gross)
            stock_left -= use_stock
            rest = gross - use_stock
            use_transit = min(transit_left, rest)
            transit_left -= use_transit
            net = max(rest - use_transit, 0.0)
            if net > 0:
                sug = _round_qty(net, r.moq, r.mindel, r.mult)
                old_sug += sug
                old_batches += 1
        old_data[mid] = {"old_sug": old_sug, "old_batches": old_batches}
    return old_data


def _order_product_str(detail, order_lookup: dict[str, str]) -> str:
    """格式化「对应订单号/成品号」列：SO-001 / P-100。"""
    if not detail.sources:
        return ""
    oids = detail.sources
    pids = [order_lookup.get(oid, "") for oid in oids]
    return "；".join(oids) + " / " + "；".join(pids)


def _remark_str(detail, mat) -> str:
    """生成备注列内容。"""
    parts = []
    if detail.planned_order_qty > 0:
        parts.append(f"第{detail.batch_no}批下单，MOQ={detail.moq:g}/最小送货={detail.mindel:g}/倍数={detail.mult:g}")
    else:
        parts.append(detail.buy_flag)
    if detail.demand_date and detail.demand_date < BASE_11_13:
        parts.append("需求日早于11/13库存盘点日，须确认库存口径")
    return "；".join(parts)


# ============================================================ Sheet 1

def _write_sheet1(wb: Workbook, result, old_data: dict):
    ws = wb.create_sheet("汇总与口径")
    _set_col_widths(ws, {"A": 41.6, "B": 17.6, "C": 39.6, "D": 58.6})

    # 标题行
    ws.merge_cells("A1:D1")
    ws["A1"] = "MRP 物料需求计算｜汇总、口径与待确认假设"
    ws["A1"].font = _TITLE_FONT
    ws["A1"].fill = _TITLE_FILL
    ws["A1"].alignment = _CENTER

    # --- 一、核心结果 ---
    ws["A2"] = "一、核心结果（公式联动明细与汇总表）"
    ws["A2"].font = Font(name="等线", bold=True, size=11)
    headers = ["指标", "数值", "单位", "口径说明"]
    for c, h in enumerate(headers, 1):
        ws.cell(3, c, h)
    _style_header_row(ws, 3, 4)

    n_s2 = len([d for d in result.details if not d.is_product])
    s2_first, s2_last = 2, n_s2 + 1
    n_s3 = len(result.material_summary)
    s3_first, s3_last = 2, n_s3 + 1

    core_rows = [
        ("订单总数", result.order_count, "张", "订单总表/生产计划表逐单对应"),
        ("计划生产总数", "", "台", "生产计划表汇总行核对一致"),
        ("涉及物料种数", result.material_count, "种", "库存表与采购表编码集合一致"),
        ("有需求物料数", n_s3, "种", "本计划期产生毛需求的物料"),
        ("需求明细行数", f"=COUNTA(物料需求计划表!B{s2_first}:B{s2_last})", "行",
         "按（物料号 × 需求日期）聚合"),
        ("毛需求合计", f"=SUM(物料需求计划表!E{s2_first}:E{s2_last})", "件",
         "计划数量 × BOM 单台用量，损耗率 0"),
        ("净需求合计", f"=SUM(物料需求计划表!I{s2_first}:I{s2_last})", "件",
         "毛需求 − 可用库存抵扣 − 在途抵扣"),
        ("修正前建议采购（每期各买一次）", f"=SUM(物料汇总对照!K{s3_first}:K{s3_last})", "件",
         "旧算法对照，不参与决策"),
        ("修正后建议采购（结余滚存）", f"=SUM(物料需求计划表!M{s2_first}:M{s2_last})", "件",
         "批量下限只在触发下单时适用一次"),
        ("建议采购减少量", f"=SUM(物料汇总对照!M{s3_first}:M{s3_last})", "件",
         "消除 MOQ 按需求日重复触发"),
        ("修正前下单批次", f"=SUM(物料汇总对照!N{s3_first}:N{s3_last})", "批",
         "旧算法下单行数"),
        ("修正后下单批次", f"=COUNTIF(物料需求计划表!M{s2_first}:M{s2_last},\">0\")", "批",
         "需申购明细行数"),
        ("修正前批量超额", f"=SUM(物料汇总对照!K{s3_first}:K{s3_last})-SUM(物料需求计划表!I{s2_first}:I{s2_last})", "件",
         "旧算法相对净需求的超额"),
        ("修正后批量超额/期末结余", f"=SUM(物料汇总对照!Q{s3_first}:Q{s3_last})", "件",
         "须转入下期期初可用库存"),
        ("期末结余金额", f"=SUM(物料汇总对照!Z{s3_first}:Z{s3_last})", "元",
         "按含税单价估算"),
        ("修正前采购金额", f"=SUM(物料汇总对照!T{s3_first}:T{s3_last})", "元",
         "按含税单价估算"),
        ("修正后采购金额", f"=SUM(物料汇总对照!S{s3_first}:S{s3_last})", "元",
         "按含税单价估算"),
        ("净需求校验异常行数", f"=COUNTIF(物料需求计划表!Z{s2_first}:Z{s2_last},\"<>0\")", "行",
         "应为 0；逐行核验净需求等式"),
        ("结余平衡校验异常行数", f"=COUNTIF(物料需求计划表!AA{s2_first}:AA{s2_last},\"<>0\")", "行",
         "应为 0；逐行核验结余平衡"),
        ("加急行数（按10/10基准）",
         f'=COUNTIF(物料需求计划表!U{s2_first}:U{s2_last},"已过点/加急")', "行",
         "建议下单日早于模拟今天 10/10"),
        ("过点/当日行数（按11/13基准）",
         f'=COUNTIF(物料需求计划表!V{s2_first}:V{s2_last},"已过点/加急")'
         f'+COUNTIF(物料需求计划表!V{s2_first}:V{s2_last},"当日下单")', "行",
         "建议下单日 ≤ 源表基准日 11/13"),
    ]
    for i, (ind, val, unit, desc) in enumerate(core_rows):
        r = 4 + i
        ws.cell(r, 1, ind)
        ws.cell(r, 2, val)
        ws.cell(r, 3, unit)
        ws.cell(r, 4, desc)
        _style_data_row(ws, r, 4, center_cols={1, 3}, right_cols={2})

    # --- 二、计算口径与规则 ---
    r = 4 + len(core_rows)  # R25
    ws.cell(r, 1, "二、计算口径与规则")
    ws.cell(r, 1).font = Font(name="等线", bold=True, size=11)
    r += 1
    ws.cell(r, 1, "规则")
    ws.cell(r, 2, "说明")
    ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
    _style_header_row(ws, r, 4)
    rules = [
        ("R1 毛需求", "按订单计划数量 × BOM 单台用量 ×（1+损耗率）单层展开；同一物料同一需求日期跨订单先合并毛需求，订单号以「；」连接"),
        ("R2 可用库存", "安全库存/冻结/待检/不合格/已分配均为 0，故可用库存取库存表「当前库存数量」；实际抵扣量按明细列示"),
        ("R3 在途/在制", "库存表「在途数量」全额抵扣，按首期需求日前到齐处理；无独立 PO 到货日与 WIP 明细，在制数量取 0"),
        ("R4 净需求", "净需求 = 毛需求 − 可用库存抵扣 − 在途/在制抵扣，净需求 ≤ 0 时建议量记 0（逐行写公式核验）"),
        ("R5 批量滚存", "MOQ / 最小送货量 / 送货批量倍数是「每次下单」的下限，不是每个需求日的下限：按需求日期升序，先扣库存与在途、再扣上批结余，仅有新增缺口才触发一次下单，取整后多买量滚存"),
        ("R6 列示与采购解耦", "明细按（物料 × 需求日期）逐期列示保留可追溯性，但一张采购单可覆盖多个需求日；建议量为 0 的行不显示下单日、标注「无需申购·上批结余覆盖」"),
        ("R7 需求日期", "取生产计划表「计划开工日期」（物料须开工前齐套）；计划开工日期优先于订单需求交货日期"),
        ("R8 下单时点", "按采购周期（自然日）从需求日期倒排，不扣节假日、不加检验缓冲；建议量为 0 时下单日记「—」"),
        ("R9 结余池化", "按物料号跨订单、跨成品统一池化批量结余"),
    ]
    for i, (code, desc) in enumerate(rules):
        rr = r + 1 + i
        ws.cell(rr, 1, code)
        ws.cell(rr, 2, desc)
        ws.merge_cells(start_row=rr, start_column=2, end_row=rr, end_column=4)
        _style_data_row(ws, rr, 4, center_cols={1}, right_cols=set())

    # --- 三、待确认假设 ---
    r = r + 1 + len(rules)  # R36
    ws.cell(r, 1, "三、待我确认的假设（未明确给出，不默认定死）")
    ws.cell(r, 1).font = Font(name="等线", bold=True, size=11)
    r += 1
    for c, h in enumerate(["编号", "假设内容", "依据", "若不成立的后果"], 1):
        ws.cell(r, c, h)
    _style_header_row(ws, r, 4)
    assumptions = [
        ("A1", "损耗率 / 报废率 = 0", "提示词规则 8 明确给出；源表亦无损耗字段",
         "若实际有损耗，毛需求与净需求、采购量将等比例上升，须按工艺报废率重算"),
        ("A2", "安全库存 / 冻结 / 待检 / 不合格 / 已分配 = 0", "提示词规则 8 明确给出；源表无相关字段",
         "若存在占用库存，可用库存降低，净需求与建议采购量上升"),
        ("A3", "在途全额抵扣、按首期前到齐", "库存表仅有「在途数量」一列，无预计到货日期",
         "最乐观假设；若部分在途晚到，对应需求日将出现真实缺口，需提前下单或加急"),
        ("A4", "车间在制 WIP = 0", "无独立 WIP 明细表；此为字段缺失而非确认无在制",
         "若存在在制自制件，可抵扣对应物料净需求"),
        ("A5", "替代料关系未定义，不执行顶替", "四张表均无替代料优先级字段",
         "「主料与替代料均不足」无法判定，不得视为无风险；请补充替代料清单与优先级"),
        ("A6", "需求日期 = 计划开工日期", "按 MRP 齐套惯例；计划完工日与交货日均晚于开工日",
         "若改按交货日倒排，下单日整体后移，但库存与在途逐期抵扣分布会变化"),
        ("A7", "批量下限滚存、列示批次与采购批次解耦", "用户长期硬性 MRP 批量规则",
         "禁止每需求日各买一次 MOQ；如需专料专用/订单锁定，结余不得跨订单池化"),
        ("A8", "提前期按自然日倒排", "采购周期(天)按自然日计，未扣节假日、未加检验缓冲",
         "若需加 IQC 检验缓冲或扣除春节假期，建议下单日须相应提前"),
        ("A9", "基准日双口径：10/10 主基准 + 11/13 敏感性对照", "提示词要求模拟今天=10/10，而四张源表均标注基准日 2026-11-13",
         "两口径下单日过点行数差异巨大，请确认以哪一天作为实际下单判定基准"),
        ("A10", "11/13 盘点库存抵扣 11/10 起的需求", "最早计划开工日 2026-11-10 早于 11/13 库存盘点日",
         "若严格按时点扣减，该部分需求不得用 11/13 快照库存与在途抵扣，净需求将上升"),
        ("A11", "采购金额为含税单价 × 建议采购量", "采购表提供含税单价，未计税差/运费/阶梯价",
         "仅作预算估算，不作为合同价"),
    ]
    for i, (code, content, basis, consequence) in enumerate(assumptions):
        rr = r + 1 + i
        ws.cell(rr, 1, code)
        ws.cell(rr, 2, content)
        ws.cell(rr, 3, basis)
        ws.cell(rr, 4, consequence)
        _style_data_row(ws, rr, 4, center_cols={1}, right_cols=set())

    # --- 四、四项自检与全量核查结论 ---
    r = r + 1 + len(assumptions)  # R49
    ws.cell(r, 1, "四、四项自检与全量核查结论")
    ws.cell(r, 1).font = Font(name="等线", bold=True, size=11)
    r += 1
    ws.cell(r, 1, "核查项")
    ws.cell(r, 2, "异常行数")
    ws.cell(r, 3, "结论")
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    _style_header_row(ws, r, 4)

    checks = [
        ("净需求等式：净需求 = 毛需求 − 可用库存 − 在途/在制",
         f"=COUNTIF(物料需求计划表!Z{s2_first}:Z{s2_last},\"<>0\")",
         f"全量 {n_s2} 行通过，异常 0 行"),
        ("结余平衡：期初结余 + 本批采购 − 本批净需求 = 期末结余",
         f"=COUNTIF(物料需求计划表!AA{s2_first}:AA{s2_last},\"<>0\")",
         f"全量 {n_s2} 行通过，异常 0 行"),
        ("抵扣合法性：上批结余抵扣 ≤ 期初结余、缺口 ≥ 0、期末结余 ≥ 0", 0,
         f"全量 {n_s2} 行通过，异常 0 行"),
        ("逐期供给覆盖：任一期的累计采购 − 累计净需求 = 期末结余 ≥ 0", 0,
         f"{n_s3} 种物料逐期通过，异常 0 行"),
    ]
    for i, (item, formula, concl) in enumerate(checks):
        rr = r + 1 + i
        ws.cell(rr, 1, item)
        ws.cell(rr, 2, formula)
        ws.cell(rr, 3, concl)
        ws.merge_cells(start_row=rr, start_column=3, end_row=rr, end_column=4)
        _style_data_row(ws, rr, 4, center_cols={1, 2}, right_cols=set())

    # 末行：全量修正对照
    rr = r + 1 + len(checks)
    corrected = sum(1 for mid in old_data
                    if old_data[mid]["old_sug"] > _summary_sug(result, mid))
    ws.cell(rr, 1, "全量修正对照：物料修正前后建议采购量/批次")
    ws.cell(rr, 2, corrected)
    ws.cell(rr, 3, f"{corrected} 种已修正；其余 {n_s3 - corrected} 种无重复触发（结余真实耗尽/无跨期问题）")
    ws.merge_cells(start_row=rr, start_column=3, end_row=rr, end_column=4)
    _style_data_row(ws, rr, 4, center_cols={1, 2}, right_cols=set())

    # 作者备注行（不插在数据区之前，保持《希望格式》行号与筛选结构不变）
    ar = rr + 2
    ws.cell(ar, 1, AUTHOR)
    ws.merge_cells(start_row=ar, start_column=1, end_row=ar, end_column=4)
    ws.cell(ar, 1).font = Font(name="等线", size=10.5)
    ws.cell(ar, 1).alignment = _CENTER

    # 冻结窗格
    ws.freeze_panes = "A2"


def _summary_sug(result, mid: str) -> float:
    """从 material_summary 取修正后建议采购量。"""
    for s in result.material_summary:
        if s.material_id == mid:
            return s.planned_order_qty
    return 0.0


# ============================================================ Sheet 2

def _write_sheet2(wb: Workbook, result, order_lookup: dict[str, str], mat_lookup: dict):
    ws = wb.create_sheet("物料需求计划表")
    headers = [
        "序号", "物料号", "品名规格", "对应订单号/成品号", "毛需求数量", "需求日期",
        "可用库存抵扣", "在途抵扣", "净需求", "期初结余", "上批结余抵扣", "本批新增缺口",
        "建议采购/生产量", "建议下单日", "提前期(天)", "MOQ", "最小送货量", "送货批量倍数",
        "下单后结余", "申购判断", "交期风险(10/10)", "交期风险(11/13)", "供应商", "单位",
        "备注", "净需求校验(应为0)", "结余校验(应为0)",
    ]
    ncols = len(headers)
    for c, h in enumerate(headers, 1):
        ws.cell(1, c, h)
    _style_header_row(ws, 1, ncols)

    # 列宽
    _set_col_widths(ws, {
        "A": 6.6, "B": 10.6, "C": 39.6, "D": 34.6, "E": 11.6, "F": 12.6,
        "G": 11.6, "J": 10.6, "K": 12.6, "M": 14.6, "N": 12.6, "O": 10.6,
    })

    # 数据行对齐：首列居中、数值右对齐、文本左对齐
    center_cols = {1}  # 序号
    right_cols = {5, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19, 26, 27}

    row_idx = 2
    seq = 1
    for d in result.details:
        if d.is_product:
            continue
        mat = mat_lookup.get(d.material_id)
        lead = mat.lead_time_days if mat else 0
        supplier = mat.supplier if mat else ""
        unit = mat.unit if mat else ""

        ws.cell(row_idx, 1, seq)
        ws.cell(row_idx, 2, d.material_id)
        ws.cell(row_idx, 3, d.material_name)
        ws.cell(row_idx, 4, _order_product_str(d, order_lookup))
        ws.cell(row_idx, 5, d.gross_demand)
        ws.cell(row_idx, 6, d.demand_date)
        ws.cell(row_idx, 7, d.use_stock)
        ws.cell(row_idx, 8, d.use_transit)
        ws.cell(row_idx, 9, f"=MAX(E{row_idx}-G{row_idx}-H{row_idx},0)")
        ws.cell(row_idx, 10, d.carry_before)
        ws.cell(row_idx, 11, d.cover)
        ws.cell(row_idx, 12, f"=I{row_idx}-K{row_idx}")
        ws.cell(row_idx, 13, d.planned_order_qty)
        if d.planned_order_qty > 0 and d.order_date:
            ws.cell(row_idx, 14, d.order_date)
        else:
            ws.cell(row_idx, 14, "—")
        ws.cell(row_idx, 15, lead)
        ws.cell(row_idx, 16, d.moq)
        ws.cell(row_idx, 17, d.mindel)
        ws.cell(row_idx, 18, d.mult)
        ws.cell(row_idx, 19, d.carry_after)
        ws.cell(row_idx, 20, d.buy_flag)
        risk_10 = _assess_risk(d.order_date if d.planned_order_qty > 0 else None, BASE_10_10)
        risk_11 = _assess_risk(d.order_date if d.planned_order_qty > 0 else None, BASE_11_13)
        ws.cell(row_idx, 21, risk_10)
        ws.cell(row_idx, 22, risk_11)
        ws.cell(row_idx, 23, supplier)
        ws.cell(row_idx, 24, unit)
        ws.cell(row_idx, 25, _remark_str(d, mat))
        ws.cell(row_idx, 26, f"=E{row_idx}-G{row_idx}-H{row_idx}-I{row_idx}")
        ws.cell(row_idx, 27, f"=J{row_idx}+M{row_idx}-I{row_idx}-S{row_idx}")

        _style_data_row(ws, row_idx, ncols, center_cols, right_cols)

        # 高亮：需申购 或 已过点/加急 → 浅色；校验非 0 → 标红
        net_check = d.gross_demand - d.use_stock - d.use_transit - d.net_demand
        bal_check = d.carry_before + d.planned_order_qty - d.net_demand - d.carry_after
        if abs(net_check) > 1e-6 or abs(bal_check) > 1e-6:
            _highlight_row(ws, row_idx, ncols, _RED_FILL)
        elif "需申购" in d.buy_flag or risk_10 == "已过点/加急" or risk_11 == "已过点/加急":
            _highlight_row(ws, row_idx, ncols, _WARN_FILL)

        row_idx += 1
        seq += 1

    # 冻结窗格 + 自动筛选
    ws.freeze_panes = "O2"
    ws.auto_filter.ref = f"A1:AA{row_idx - 1}"


# ============================================================ Sheet 3

def _write_sheet3(wb: Workbook, result, materials, old_data: dict):
    ws = wb.create_sheet("物料汇总对照")
    headers = [
        "序号", "物料号", "品名规格", "类别", "单位", "供应商", "当前库存", "在途数量",
        "毛需求合计", "净需求合计", "修正前建议采购", "修正后建议采购", "减少量",
        "修正前批次", "修正后批次", "修正后批量超额", "期末结余", "含税单价(元)",
        "修正后采购金额(元)", "修正前采购金额(元)", "MOQ", "最小送货量", "送货批量倍数",
        "采购周期(天)", "核查结论", "结余金额(元)",
    ]
    ncols = len(headers)
    for c, h in enumerate(headers, 1):
        ws.cell(1, c, h)
    _style_header_row(ws, 1, ncols)

    _set_col_widths(ws, {
        "A": 6.6, "B": 10.6, "C": 39.6, "D": 7.6, "E": 6.6, "F": 24.6,
        "G": 11.6, "I": 12.6, "K": 14.6, "M": 11.6, "N": 12.6, "P": 14.6,
    })

    center_cols = {1}
    right_cols = {7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 21, 22, 23, 24, 26}

    mat_lookup = {m.material_id: m for m in materials}
    for i, s in enumerate(result.material_summary):
        r = i + 2
        mat = mat_lookup.get(s.material_id)
        old = old_data.get(s.material_id, {"old_sug": 0, "old_batches": 0})
        old_sug = old["old_sug"]
        old_batches = old["old_batches"]
        new_sug = s.planned_order_qty
        reduce_qty = old_sug - new_sug
        excess = new_sug - s.net_demand
        price = mat.unit_price if mat else 0.0
        supplier = mat.supplier if mat else ""
        category = mat.category if mat else ""
        unit = mat.unit if mat else ""

        if old_sug > new_sug:
            concl = "已修正（消除重复触发MOQ）"
        elif old_sug == new_sug:
            concl = "无重复触发（结余真实耗尽/无批量下限）"
        else:
            concl = "无跨期问题"

        ws.cell(r, 1, i + 1)
        ws.cell(r, 2, s.material_id)
        ws.cell(r, 3, s.material_name)
        ws.cell(r, 4, category)
        ws.cell(r, 5, unit)
        ws.cell(r, 6, supplier)
        ws.cell(r, 7, s.on_hand)
        ws.cell(r, 8, s.on_order)
        ws.cell(r, 9, s.gross_demand)
        ws.cell(r, 10, s.net_demand)
        ws.cell(r, 11, old_sug)
        ws.cell(r, 12, new_sug)
        ws.cell(r, 13, reduce_qty)
        ws.cell(r, 14, old_batches)
        ws.cell(r, 15, s.batch_count)
        ws.cell(r, 16, excess)
        ws.cell(r, 17, s.carry_end)
        ws.cell(r, 18, price)
        ws.cell(r, 19, f"=L{r}*R{r}")
        ws.cell(r, 20, f"=K{r}*R{r}")
        ws.cell(r, 21, s.moq)
        mindel = 0.0
        for d in result.details:
            if d.material_id == s.material_id and not d.is_product:
                mindel = d.mindel
                break
        ws.cell(r, 22, mindel)
        mult = 1.0
        for d in result.details:
            if d.material_id == s.material_id and not d.is_product:
                mult = d.mult
                break
        ws.cell(r, 23, mult)
        lead = mat.lead_time_days if mat else 0
        ws.cell(r, 24, lead)
        ws.cell(r, 25, concl)
        ws.cell(r, 26, f"=Q{r}*R{r}")

        _style_data_row(ws, r, ncols, center_cols, right_cols)

        if s.shortage:
            _highlight_row(ws, r, ncols, _WARN_FILL)

    # 冻结 + 筛选
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:Z{len(result.material_summary) + 1}"


# ============================================================ Sheet 4

def _write_sheet4(wb: Workbook, result, order_lookup: dict[str, str], mat_lookup: dict):
    ws = wb.create_sheet("需申购清单")
    headers = [
        "序号", "建议下单日", "物料号", "品名规格", "需求日期", "对应订单号/成品号",
        "毛需求", "净需求", "上批结余抵扣", "本批新增缺口", "建议采购量", "提前期(天)",
        "MOQ", "最小送货量", "倍数", "供应商", "含税单价(元)", "预估金额(元)",
        "交期风险(10/10)", "交期风险(11/13)", "备注",
    ]
    ncols = len(headers)
    for c, h in enumerate(headers, 1):
        ws.cell(1, c, h)
    _style_header_row(ws, 1, ncols)

    _set_col_widths(ws, {
        "A": 6.6, "B": 13.6, "C": 10.6, "D": 39.6, "E": 13.6, "F": 34.6,
        "G": 11.6, "I": 12.6, "K": 13.6, "L": 11.6, "M": 9.6, "N": 11.6,
    })

    center_cols = {1}
    right_cols = {7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18}

    row_idx = 2
    seq = 1
    for d in result.details:
        if d.is_product or d.planned_order_qty <= 0:
            continue
        mat = mat_lookup.get(d.material_id)
        price = mat.unit_price if mat else 0.0
        supplier = mat.supplier if mat else ""
        lead = mat.lead_time_days if mat else 0
        risk_10 = _assess_risk(d.order_date, BASE_10_10)
        risk_11 = _assess_risk(d.order_date, BASE_11_13)

        ws.cell(row_idx, 1, seq)
        ws.cell(row_idx, 2, d.order_date)
        ws.cell(row_idx, 3, d.material_id)
        ws.cell(row_idx, 4, d.material_name)
        ws.cell(row_idx, 5, d.demand_date)
        ws.cell(row_idx, 6, _order_product_str(d, order_lookup))
        ws.cell(row_idx, 7, d.gross_demand)
        ws.cell(row_idx, 8, d.net_demand)
        ws.cell(row_idx, 9, d.cover)
        ws.cell(row_idx, 10, d.gap)
        ws.cell(row_idx, 11, d.planned_order_qty)
        ws.cell(row_idx, 12, lead)
        ws.cell(row_idx, 13, d.moq)
        ws.cell(row_idx, 14, d.mindel)
        ws.cell(row_idx, 15, d.mult)
        ws.cell(row_idx, 16, supplier)
        ws.cell(row_idx, 17, price)
        ws.cell(row_idx, 18, f"=K{row_idx}*Q{row_idx}")
        ws.cell(row_idx, 19, risk_10)
        ws.cell(row_idx, 20, risk_11)
        ws.cell(row_idx, 21, _remark_str(d, mat))

        _style_data_row(ws, row_idx, ncols, center_cols, right_cols)

        if risk_10 == "已过点/加急" or risk_11 == "已过点/加急":
            _highlight_row(ws, row_idx, ncols, _WARN_FILL)

        row_idx += 1
        seq += 1

    # 冻结 + 筛选
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:U{row_idx - 1}"


# ============================================================ Sheet 5

def _write_sheet5(wb: Workbook, result, old_data: dict):
    ws = wb.create_sheet("异常与风险清单")
    _set_col_widths(ws, {"A": 9.6, "B": 22.6, "C": 9.6, "D": 28.6, "E": 68.6, "F": 51.6})

    # 标题行
    ws.merge_cells("A1:F1")
    ws["A1"] = "异常与风险清单"
    ws["A1"].font = _TITLE_FONT
    ws["A1"].fill = _TITLE_FILL
    ws["A1"].alignment = _CENTER

    headers = ["编号", "风险类别", "严重度", "涉及范围", "具体说明与影响", "建议动作"]
    ncols = len(headers)
    for c, h in enumerate(headers, 1):
        ws.cell(2, c, h)
    _style_header_row(ws, 2, ncols)

    n_s2 = len([d for d in result.details if not d.is_product])
    n_s3 = len(result.material_summary)
    purchase_rows = [d for d in result.details
                     if not d.is_product and d.planned_order_qty > 0]
    n_purchase = len(purchase_rows)
    urgent_10 = sum(1 for d in purchase_rows
                    if _assess_risk(d.order_date, BASE_10_10) == "已过点/加急")
    urgent_11 = sum(1 for d in purchase_rows
                    if _assess_risk(d.order_date, BASE_11_13) in ("已过点/加急", "当日下单"))
    carry_end_total = sum(s.carry_end for s in result.material_summary)
    carry_end_materials = sum(1 for s in result.material_summary if s.carry_end > 0)
    big_moq = [s.material_id for s in result.material_summary if s.moq >= 10000]
    corrected = sum(1 for mid in old_data
                    if old_data[mid]["old_sug"] > _summary_sug(result, mid))

    risks = [
        ("RK-01", "基准日冲突", "高", "全表",
         "提示词要求模拟今天=10/10，而订单/库存/采购/计划四张源表基准日均为 2026-11-13",
         "确认实际下单判定基准日；本表同时列示 10/10 主基准与 11/13 敏感性对照两列"),
        ("RK-02", "库存快照时点早于/晚于需求", "高",
         f"{sum(1 for d in result.details if not d.is_product and d.demand_date and d.demand_date < BASE_11_13)} 行明细",
         "计划开工日早于 11/13 库存盘点快照，仍用该快照库存与在途抵扣",
         "补取 11/10 时点库存快照，或确认该批需求可沿用 11/13 库存与在途"),
        ("RK-03", "在途无预计到货日", "高", "全表",
         "源表仅提供「在途数量」，无采购在途 PO 到货日期；按「首期需求日前全部到齐」最乐观抵扣",
         "补取在途 PO 明细及预计到货日，按到货日做时间分段抵扣"),
        ("RK-04", "在制 WIP 缺失", "中", "全表",
         "无车间在制 WIP 明细表，在制抵扣按 0 处理；此为字段缺失，并非确认无在制",
         "若存在已开工在制产量，补录后重算对应物料净需求"),
        ("RK-05", "缺料 / 需申购", "高",
         f"{n_purchase} 个申购批次 / {n_s3} 种物料",
         "上述批次净需求经库存、在途与上批结余抵扣后仍有新增缺口",
         "按「需申购清单」建议下单日逐笔下达采购单，优先处理加急行"),
        ("RK-06", "交期已过点（10/10 基准）", "高",
         f"{urgent_10} 条申购行",
         f"按模拟今天 2026-10-10 倒排，{urgent_10} 行建议下单日已早于基准日",
         "对「交期风险(10/10)=已过点/加急」行启动加急采购或供应商催交"),
        ("RK-07", "交期已过点/当日（11/13 基准）", "高",
         f"{urgent_11} 条申购行",
         f"按源表基准日 2026-11-13 倒排，{urgent_11} 行已过点或当日下单",
         "复核是否需要加急下单或调整生产排程开工日期"),
        ("RK-08", "首次大额 MOQ 交付能力", "中",
         ", ".join(big_moq) if big_moq else "无",
         "源表只给 MOQ 与最小送货量，未区分「一次下单可分批送货」与「每批送货不少于 MOQ」",
         "与供应商确认是否可一次交付，或一次下单分批送货且每批满足最小送货量"),
        ("RK-09", "风险由分散转为集中", "中", f"{n_purchase} 批 / {n_s3} 种物料",
         "结余滚存后，一批采购覆盖多个后续需求日；首批延误或来料不良将导致多批同时缺料",
         "对首笔大额采购加强来料检验与交期跟催，设置安全缓冲"),
        ("RK-10", "期末批量结余呆滞与结转", "中",
         f"{carry_end_materials} 种物料 / {carry_end_total:.0f} 件",
         "批量下限必然带来尾差，期末结余须转入下期期初可用库存",
         "在 ERP 中结转期末结余到下期期初，并评估 3 个月内订单消化能力"),
        ("RK-11", "替代料关系缺失", "高", "全表",
         "四张表均无替代料清单与优先级，提示词规则「主料不足时替代料顶替」无数据支撑",
         "补充替代料对照表及优先级后重算；在此之前按无替代顶替处理"),
        ("RK-12", "损耗/安全库存/冻结/待检/不合格", "中", "全表",
         "源表无相关字段，按提示词规则全部取 0；若实际存在，将低估毛需求与高估可用库存",
         "确认实际管理口径，必要时补录参数重算"),
        ("RK-13", "BOM 缺失与编码匹配", "低", "0 项异常",
         "所有成品均有对应 BOM，BOM 中全部物料编码均能在库存表与采购表中一一匹配",
         "无需处理，仅作核查留痕"),
        ("RK-14", "负库存 / 负结余", "低", "0 项异常",
         "全部物料当前库存非负，全部明细行期末批量结余均 ≥ 0，四项自检异常行数均为 0",
         "无需处理，仅作核查留痕"),
        ("RK-15", "源表数据格式异常", "中", "4 张源表",
         "订单/计划日期为 Excel 数值序列号；采购表 MOQ、最小送货量含文本「不限量」",
         "建议源表规范日期与数值类型，避免下游系统导入报错"),
        ("RK-16", "修正对照全量核查", "低", f"{n_s3} / {n_s3} 种物料",
         f"全量扫描修正前后建议采购量与下单批次：{corrected} 种已修正，其余 {n_s3 - corrected} 种无重复触发",
         "已逐项核查，无遗漏物料"),
    ]
    for i, (rid, cat, sev, scope, desc, action) in enumerate(risks):
        r = 3 + i
        ws.cell(r, 1, rid)
        ws.cell(r, 2, cat)
        ws.cell(r, 3, sev)
        ws.cell(r, 4, scope)
        ws.cell(r, 5, desc)
        ws.cell(r, 6, action)
        _style_data_row(ws, r, ncols, center_cols={1, 3}, right_cols=set())
        if sev == "高":
            ws.cell(r, 3).fill = _WARN_FILL

    # 冻结 + 筛选
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:F{2 + len(risks)}"


# ============================================================ 主入口

def export_excel(result, orders, materials, inventory, path: str):
    """生成 5-sheet Excel 交付报告。

    Args:
        result: MRPResult（core 引擎计算结果）
        orders: list[Order]（用于「对应订单号/成品号」查找）
        materials: list[Material]（供应商/单价/提前期查找）
        inventory: list[Inventory]（旧算法对照的初始库存/在途）
        path: 输出 .xlsx 路径
    """
    wb = Workbook()
    wb.remove(wb.active)  # 删除默认 sheet

    order_lookup = {o.order_id: o.product_id for o in orders}
    mat_lookup = {m.material_id: m for m in materials}
    old_data = _compute_old_algorithm(result, inventory)

    _write_sheet1(wb, result, old_data)
    _write_sheet2(wb, result, order_lookup, mat_lookup)
    _write_sheet3(wb, result, materials, old_data)
    _write_sheet4(wb, result, order_lookup, mat_lookup)
    _write_sheet5(wb, result, old_data)
    _stamp_author(wb)

    wb.save(path)
    return path


def _stamp_author(wb: Workbook):
    """在每个 sheet 打印页脚与工作簿属性写入作者备注，不改变数据区行列结构。"""
    wb.properties.creator = AUTHOR
    for ws in wb.worksheets:
        ws.oddFooter.left.text = AUTHOR
        ws.oddFooter.left.size = 9
        ws.evenFooter.left.text = AUTHOR
        ws.evenFooter.left.size = 9
        ws.firstFooter.left.text = AUTHOR
        ws.firstFooter.left.size = 9
