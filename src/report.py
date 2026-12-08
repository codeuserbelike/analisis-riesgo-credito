"""Generador de reporte ejecutivo automatizado en Excel (`openpyxl`).

Crea un libro con 5 hojas formateadas:
1. Resumen Ejecutivo
2. Mora por Producto
3. Análisis de Cosechas
4. Matriz de Transición
5. Top Segmentos en Riesgo
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.config import REPORT_XLSX_PATH, ensure_directories

HEADER_FILL = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1B365D")
BOLD_FONT = Font(name="Calibri", size=10.5, bold=True)

FMT_COP = "$#,##0"
FMT_PCT = "0.00%"
FMT_INT = "#,##0"


def _style_header_row(ws: openpyxl.worksheet.worksheet.Worksheet, row_idx: int, n_cols: int) -> None:
    for col in range(1, n_cols + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _auto_fit_columns(ws: openpyxl.worksheet.worksheet.Worksheet, min_width: int = 12) -> None:
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        max_len = 0
        for cell in col_cells:
            val = str(cell.value or "")
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = max(min_width, min(max_len + 4, 38))


def generate_excel_report(
    analysis_results: dict[str, Any],
    output_path: Path | None = None,
) -> Path:
    """Construye y guarda el reporte ejecutivo de riesgo de crédito en Excel."""
    ensure_directories()
    target_path = output_path or REPORT_XLSX_PATH
    target_path.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()

    # ------------------------------------------------------------------
    # Hoja 1: Resumen Ejecutivo
    # ------------------------------------------------------------------
    ws_exec = wb.active
    ws_exec.title = "Resumen Ejecutivo"
    ws_exec["A1"] = "Financiera Caribe Digital — Reporte Ejecutivo de Riesgo de Crédito"
    ws_exec["A1"].font = TITLE_FONT
    ws_exec["A2"] = "Nota: Cartera 100% sintética generada con fines analíticos y de portafolio."

    kpis = analysis_results["kpis"]
    kpi_rows = [
        ("Créditos Activos", kpis["creditos_activos"], FMT_INT),
        ("Saldo Total de Cartera (COP)", kpis["saldo_cartera_cop"], FMT_COP),
        ("Saldo en Mora >30 días (COP)", kpis["saldo_par30_cop"], FMT_COP),
        ("PAR30 (%)", kpis["par30_pct"] / 100.0, FMT_PCT),
        ("Saldo en Mora >90 días (COP)", kpis["saldo_par90_cop"], FMT_COP),
        ("PAR90 (%)", kpis["par90_pct"] / 100.0, FMT_PCT),
        ("Pérdida Esperada Estimada (COP)", kpis["perdida_esperada_cop"], FMT_COP),
        ("Pérdida Esperada (% Saldo)", kpis["perdida_esperada_pct"] / 100.0, FMT_PCT),
        ("Tasa EA Promedio (%)", kpis["tasa_ea_promedio_pct"] / 100.0, FMT_PCT),
    ]

    ws_exec["A4"] = "Indicador"
    ws_exec["B4"] = "Valor"
    _style_header_row(ws_exec, 4, 2)

    for idx, (label, val, num_fmt) in enumerate(kpi_rows, start=5):
        c1 = ws_exec.cell(row=idx, column=1, value=label)
        c1.font = BOLD_FONT
        c2 = ws_exec.cell(row=idx, column=2, value=val)
        c2.number_format = num_fmt

    # Distribución por bucket debajo de los KPIs
    bucket_df = analysis_results["bucket_distribution"]
    start_row = 16
    ws_exec.cell(row=start_row - 1, column=1, value="Distribución por Altura de Mora").font = BOLD_FONT
    headers_b = ["Bucket de Mora", "N° Créditos", "Saldo (COP)", "Participación (%)"]
    for col_idx, h in enumerate(headers_b, start=1):
        ws_exec.cell(row=start_row, column=col_idx, value=h)
    _style_header_row(ws_exec, start_row, len(headers_b))

    for r_offset, row in enumerate(bucket_df.itertuples(index=False), start=1):
        r = start_row + r_offset
        ws_exec.cell(row=r, column=1, value=row.delinquency_bucket)
        c_cnt = ws_exec.cell(row=r, column=2, value=int(row.n_creditos))
        c_cnt.number_format = FMT_INT
        c_sal = ws_exec.cell(row=r, column=3, value=float(row.saldo_cop))
        c_sal.number_format = FMT_COP
        c_pct = ws_exec.cell(row=r, column=4, value=float(row.participacion_pct) / 100.0)
        c_pct.number_format = FMT_PCT

    _auto_fit_columns(ws_exec)

    # ------------------------------------------------------------------
    # Hoja 2: Mora por Producto
    # ------------------------------------------------------------------
    ws_prod = wb.create_sheet("Mora por Producto")
    prod_df = analysis_results["product_summary"]
    prod_headers = [
        "Producto",
        "N° Créditos",
        "Saldo (COP)",
        "Participación",
        "PAR30",
        "PAR90",
        "Pérdida Esperada (COP)",
        "Tasa EA Promedio",
    ]
    for c_idx, h in enumerate(prod_headers, start=1):
        ws_prod.cell(row=1, column=c_idx, value=h)
    _style_header_row(ws_prod, 1, len(prod_headers))

    for r_idx, row in enumerate(prod_df.itertuples(index=False), start=2):
        ws_prod.cell(row=r_idx, column=1, value=row.product_type)
        ws_prod.cell(row=r_idx, column=2, value=int(row.n_creditos)).number_format = FMT_INT
        ws_prod.cell(row=r_idx, column=3, value=float(row.saldo_cop)).number_format = FMT_COP
        ws_prod.cell(row=r_idx, column=4, value=float(row.participacion_pct) / 100.0).number_format = FMT_PCT
        ws_prod.cell(row=r_idx, column=5, value=float(row.par30_pct) / 100.0).number_format = FMT_PCT
        ws_prod.cell(row=r_idx, column=6, value=float(row.par90_pct) / 100.0).number_format = FMT_PCT
        ws_prod.cell(row=r_idx, column=7, value=float(row.perdida_esperada_cop)).number_format = FMT_COP
        ws_prod.cell(row=r_idx, column=8, value=float(row.tasa_ea_promedio_pct) / 100.0).number_format = FMT_PCT

    if len(prod_df) > 0:
        ws_prod.conditional_formatting.add(
            f"E2:E{len(prod_df) + 1}",
            ColorScaleRule(start_type="min", start_color="63BE7B", end_type="max", end_color="F8696B"),
        )
    _auto_fit_columns(ws_prod)

    # ------------------------------------------------------------------
    # Hoja 3: Análisis de Cosechas
    # ------------------------------------------------------------------
    ws_vin = wb.create_sheet("Análisis de Cosechas")
    vin_df = analysis_results["vintage_pivot"]
    ws_vin.cell(row=1, column=1, value="Cosecha \\ MOB")
    for c_idx, mob in enumerate(vin_df.columns, start=2):
        ws_vin.cell(row=1, column=c_idx, value=f"MOB {mob}")
    _style_header_row(ws_vin, 1, len(vin_df.columns) + 1)

    for r_idx, (cohort, row_vals) in enumerate(vin_df.iterrows(), start=2):
        ws_vin.cell(row=r_idx, column=1, value=str(cohort)).font = BOLD_FONT
        for c_idx, val in enumerate(row_vals, start=2):
            if val == val:  # not NaN
                cell = ws_vin.cell(row=r_idx, column=c_idx, value=float(val) / 100.0)
                cell.number_format = FMT_PCT

    last_col_letter = get_column_letter(len(vin_df.columns) + 1)
    ws_vin.conditional_formatting.add(
        f"B2:{last_col_letter}{len(vin_df) + 1}",
        ColorScaleRule(
            start_type="min",
            start_color="63BE7B",
            mid_type="percentile",
            mid_value=50,
            mid_color="FFEB84",
            end_type="max",
            end_color="F8696B",
        ),
    )
    _auto_fit_columns(ws_vin, min_width=10)

    # ------------------------------------------------------------------
    # Hoja 4: Matriz de Transición
    # ------------------------------------------------------------------
    ws_roll = wb.create_sheet("Matriz de Transición")
    roll_df = analysis_results["roll_matrix"]
    ws_roll.cell(row=1, column=1, value="Bucket t-1 \\ Bucket t")
    for c_idx, col_name in enumerate(roll_df.columns, start=2):
        ws_roll.cell(row=1, column=c_idx, value=col_name)
    _style_header_row(ws_roll, 1, len(roll_df.columns) + 1)

    for r_idx, (idx_name, row_vals) in enumerate(roll_df.iterrows(), start=2):
        ws_roll.cell(row=r_idx, column=1, value=str(idx_name)).font = BOLD_FONT
        for c_idx, val in enumerate(row_vals, start=2):
            cell = ws_roll.cell(row=r_idx, column=c_idx, value=float(val) / 100.0)
            cell.number_format = FMT_PCT

    roll_last_col = get_column_letter(len(roll_df.columns) + 1)
    ws_roll.conditional_formatting.add(
        f"B2:{roll_last_col}{len(roll_df) + 1}",
        ColorScaleRule(start_type="min", start_color="FFFFFF", end_type="max", end_color="F8696B"),
    )
    _auto_fit_columns(ws_roll)

    # ------------------------------------------------------------------
    # Hoja 5: Top Segmentos en Riesgo
    # ------------------------------------------------------------------
    ws_seg = wb.create_sheet("Top Segmentos en Riesgo")
    seg_df = analysis_results["top_segments"]
    seg_headers = [
        "Producto",
        "Ciudad",
        "Rango DTI",
        "N° Créditos",
        "Saldo (COP)",
        "PAR30",
        "Pérdida Esperada (COP)",
    ]
    for c_idx, h in enumerate(seg_headers, start=1):
        ws_seg.cell(row=1, column=c_idx, value=h)
    _style_header_row(ws_seg, 1, len(seg_headers))

    for r_idx, row in enumerate(seg_df.itertuples(index=False), start=2):
        ws_seg.cell(row=r_idx, column=1, value=row.product_type)
        ws_seg.cell(row=r_idx, column=2, value=row.city)
        ws_seg.cell(row=r_idx, column=3, value=str(row.dti_band))
        ws_seg.cell(row=r_idx, column=4, value=int(row.n_creditos)).number_format = FMT_INT
        ws_seg.cell(row=r_idx, column=5, value=float(row.saldo_cop)).number_format = FMT_COP
        ws_seg.cell(row=r_idx, column=6, value=float(row.par30_pct) / 100.0).number_format = FMT_PCT
        ws_seg.cell(row=r_idx, column=7, value=float(row.perdida_esperada_cop)).number_format = FMT_COP

    if len(seg_df) > 0:
        ws_seg.conditional_formatting.add(
            f"F2:F{len(seg_df) + 1}",
            ColorScaleRule(start_type="min", start_color="FFEB84", end_type="max", end_color="F8696B"),
        )
    _auto_fit_columns(ws_seg)

    wb.save(target_path)
    return target_path
