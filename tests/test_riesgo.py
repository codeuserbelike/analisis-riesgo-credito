"""Pruebas unitarias para el pipeline de análisis de riesgo de crédito."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

from app.dashboard import (
    apply_filters_and_stress,
    compute_city_summary,
    load_risk_data_uncached,
)
from src.analysis import (
    compute_bucket_distribution,
    compute_portfolio_kpis,
    compute_product_summary,
    compute_roll_rate_matrix,
    compute_segment_risk,
    compute_vintage_table,
    get_latest_portfolio,
)
from src.config import DELINQUENCY_BUCKETS, classify_delinquency_bucket
from src.generate_data import generate_clients, generate_loans, generate_monthly_payments
from src.report import generate_excel_report


def test_classify_delinquency_bucket_boundaries() -> None:
    """Verifica la clasificación exacta de días de mora en buckets."""
    assert classify_delinquency_bucket(0) == "Al día (0 días)"
    assert classify_delinquency_bucket(1) == "Mora 1-30"
    assert classify_delinquency_bucket(30) == "Mora 1-30"
    assert classify_delinquency_bucket(31) == "Mora 31-60"
    assert classify_delinquency_bucket(60) == "Mora 31-60"
    assert classify_delinquency_bucket(61) == "Mora 61-90"
    assert classify_delinquency_bucket(90) == "Mora 61-90"
    assert classify_delinquency_bucket(91) == "Cartera castigada (>90)"


def test_synthetic_data_schema_and_bounds() -> None:
    """Valida esquema y rangos de negocio en una muestra sintética."""
    rng = np.random.default_rng(42)
    clients = generate_clients(120, rng)
    loans = generate_loans(clients, 160, rng)
    payments = generate_monthly_payments(loans, clients, rng)

    assert len(clients) == 120
    assert clients["age"].between(18, 100).all()
    assert (clients["income_cop"] > 0).all()
    assert clients["credit_score_interno"].between(300, 900).all()
    assert clients["debt_to_income_ratio"].between(0.0, 1.0).all()

    assert len(loans) == 160
    assert (loans["principal_cop"] > 0).all()
    assert set(payments["delinquency_bucket"].unique()).issubset(set(DELINQUENCY_BUCKETS))
    assert (payments["balance_cop"] >= 0).all()


def test_vintage_calculation_on_fixture() -> None:
    """Verifica el cálculo de PAR30 por cosecha y meses en libro (MOB)."""
    loans = pd.DataFrame(
        {
            "loan_id": ["L1", "L2"],
            "origination_month": ["2024-01", "2024-01"],
        }
    )
    payments = pd.DataFrame(
        {
            "loan_id": ["L1", "L2", "L1", "L2"],
            "months_on_book": [1, 1, 2, 2],
            "days_past_due": [0, 0, 45, 0],
            "balance_cop": [1_000_000, 1_000_000, 900_000, 900_000],
        }
    )
    vintage = compute_vintage_table(loans, payments)
    assert vintage.loc["2024-01", 1] == 0.0
    assert vintage.loc["2024-01", 2] == 50.0


def test_roll_rate_matrix_row_sums() -> None:
    """Verifica que las filas activas de la matriz de transición sumen 100%."""
    payments = pd.DataFrame(
        {
            "loan_id": ["L1", "L1", "L1", "L2", "L2", "L2"],
            "months_on_book": [1, 2, 3, 1, 2, 3],
            "delinquency_bucket": [
                "Al día (0 días)",
                "Mora 1-30",
                "Mora 31-60",
                "Al día (0 días)",
                "Al día (0 días)",
                "Mora 1-30",
            ],
        }
    )
    roll = compute_roll_rate_matrix(payments)
    # Fila "Al día (0 días)" tiene 3 transiciones (1 a Al día, 2 a Mora 1-30) -> suma 100%
    assert abs(roll.loc["Al día (0 días)"].sum() - 100.0) < 0.05
    assert abs(roll.loc["Mora 1-30"].sum() - 100.0) < 0.05


def test_excel_report_generation(tmp_path: Path) -> None:
    """Verifica que el reporte Excel se genere con todas las hojas esperadas."""
    loans = pd.DataFrame(
        {
            "loan_id": ["L1", "L2"],
            "client_id": ["C1", "C2"],
            "product_type": ["Consumo", "Microcrédito"],
            "lgd_estimada": [0.65, 0.75],
            "principal_cop": [10_000_000, 5_000_000],
            "interest_rate_ea": [0.22, 0.34],
            "term_months": [24, 12],
            "origination_month": ["2024-01", "2024-02"],
            "age": [35, 25],
            "city": ["Bogotá", "Cartagena"],
            "income_cop": [4_000_000, 1_800_000],
            "employment_type": ["Empleado", "Comerciante"],
            "credit_score_interno": [720, 510],
            "debt_to_income_ratio": [0.22, 0.48],
        }
    )
    payments = pd.DataFrame(
        {
            "loan_id": ["L1", "L1", "L2", "L2"],
            "snapshot_month": ["2024-02", "2024-03", "2024-03", "2024-04"],
            "months_on_book": [1, 2, 1, 2],
            "installment_cop": [500_000, 500_000, 480_000, 480_000],
            "paid_cop": [500_000, 500_000, 0, 0],
            "days_past_due": [0, 0, 15, 45],
            "delinquency_bucket": ["Al día (0 días)", "Al día (0 días)", "Mora 1-30", "Mora 31-60"],
            "balance_cop": [9_500_000, 9_000_000, 5_000_000, 5_100_000],
        }
    )

    active = get_latest_portfolio(loans, payments)
    dti_score, top_seg = compute_segment_risk(active)
    results = {
        "kpis": compute_portfolio_kpis(active),
        "product_summary": compute_product_summary(active),
        "bucket_distribution": compute_bucket_distribution(active),
        "vintage_pivot": compute_vintage_table(loans, payments),
        "roll_matrix": compute_roll_rate_matrix(payments),
        "dti_score": dti_score,
        "top_segments": top_seg,
    }

    out_xlsx = tmp_path / "test_reporte.xlsx"
    generate_excel_report(results, output_path=out_xlsx)
    assert out_xlsx.exists()

    wb = openpyxl.load_workbook(out_xlsx)
    assert wb.sheetnames == [
        "Resumen Ejecutivo",
        "Mora por Producto",
        "Análisis de Cosechas",
        "Matriz de Transición",
        "Top Segmentos en Riesgo",
    ]


def test_dashboard_filters_stress_and_city_summary() -> None:
    """Verifica los helpers de filtrado, sensibilidad LGD y resumen por ciudad del dashboard."""
    loans = pd.DataFrame(
        {
            "loan_id": ["L1", "L2", "L3"],
            "client_id": ["C1", "C2", "C3"],
            "product_type": ["Consumo", "Microcrédito", "Vehículo"],
            "lgd_estimada": [0.65, 0.75, 0.35],
            "principal_cop": [10_000_000, 5_000_000, 40_000_000],
            "interest_rate_ea": [0.22, 0.34, 0.16],
            "term_months": [24, 12, 48],
            "origination_month": ["2024-01", "2024-02", "2024-03"],
            "age": [35, 25, 44],
            "city": ["Bogotá", "Cartagena", "Medellín"],
            "income_cop": [4_000_000, 1_800_000, 8_000_000],
            "employment_type": ["Empleado", "Comerciante", "Empleado"],
            "credit_score_interno": [720, 510, 780],
            "debt_to_income_ratio": [0.22, 0.48, 0.25],
        }
    )
    payments = pd.DataFrame(
        {
            "loan_id": ["L1", "L2", "L3"],
            "snapshot_month": ["2024-03", "2024-04", "2024-05"],
            "months_on_book": [2, 2, 2],
            "installment_cop": [500_000, 480_000, 1_100_000],
            "paid_cop": [500_000, 0, 1_100_000],
            "days_past_due": [0, 45, 0],
            "delinquency_bucket": ["Al día (0 días)", "Mora 31-60", "Al día (0 días)"],
            "balance_cop": [9_000_000, 5_100_000, 38_000_000],
        }
    )

    base = apply_filters_and_stress(
        loans,
        payments,
        selected_products=["Consumo", "Microcrédito"],
        selected_cities=["Bogotá", "Cartagena"],
        max_dti=0.50,
        lgd_multiplier=1.0,
    )
    stressed = apply_filters_and_stress(
        loans,
        payments,
        selected_products=["Consumo", "Microcrédito"],
        selected_cities=["Bogotá", "Cartagena"],
        max_dti=0.50,
        lgd_multiplier=1.25,
    )

    assert base["kpis"] is not None
    assert base["kpis"]["creditos_activos"] == 2
    assert stressed["kpis"] is not None
    assert stressed["kpis"]["perdida_esperada_cop"] > base["kpis"]["perdida_esperada_cop"]

    city_summary = compute_city_summary(base["active_df"])
    assert set(city_summary["city"]) == {"Bogotá", "Cartagena"}
    assert abs(city_summary["participacion_pct"].sum() - 100.0) < 0.05

    # Filtro de DTI estricto excluye L2 (DTI 0.48)
    low_dti = apply_filters_and_stress(
        loans,
        payments,
        selected_products=["Consumo", "Microcrédito"],
        selected_cities=["Bogotá", "Cartagena"],
        max_dti=0.30,
        lgd_multiplier=1.0,
    )
    assert low_dti["kpis"] is not None
    assert low_dti["kpis"]["creditos_activos"] == 1
    assert low_dti["kpis"]["par30_pct"] == 0.0


def test_dashboard_in_memory_fallback(tmp_path: Path) -> None:
    """Verifica que el dashboard genere datos deterministas si falta el archivo SQLite."""
    missing_db = tmp_path / "no_existe.db"
    loans_df, payments_df, source = load_risk_data_uncached(db_path=missing_db)
    assert "Sintético en memoria" in source
    assert len(loans_df) > 0
    assert len(payments_df) > 0
    assert {"loan_id", "product_type", "city", "lgd_estimada", "debt_to_income_ratio"}.issubset(
        loans_df.columns
    )
