"""Módulo analítico de riesgo de crédito, morosidad, cosechas y pérdida esperada.

Calcula KPIs de cartera, tablas de cosechas (vintage), matriz de transición
(roll rates), riesgo por segmentos y pérdida esperada simplificada (EL = PD * LGD * EAD).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import (
    BUCKET_PD_MAP,
    DB_PATH,
    DELINQUENCY_BUCKETS,
    PRODUCT_CONFIG,
    SUMMARY_JSON_PATH,
    ensure_directories,
)


def load_analysis_data(db_path: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Carga créditos enriquecidos y desempeño mensual desde SQLite."""
    target_db = db_path or DB_PATH
    with sqlite3.connect(target_db) as conn:
        loans_df = pd.read_sql_query(
            """
            SELECT
                c.loan_id,
                c.client_id,
                c.product_type,
                p.lgd_estimada,
                c.principal_cop,
                c.interest_rate_ea,
                c.term_months,
                c.origination_month,
                cl.age,
                cl.city,
                cl.income_cop,
                cl.employment_type,
                cl.credit_score_interno,
                cl.debt_to_income_ratio
            FROM fact_creditos c
            JOIN dim_clientes cl ON c.client_id = cl.client_id
            JOIN dim_productos p ON c.product_id = p.product_id
            """,
            conn,
        )
        payments_df = pd.read_sql_query(
            """
            SELECT
                loan_id,
                snapshot_month,
                months_on_book,
                installment_cop,
                paid_cop,
                days_past_due,
                delinquency_bucket,
                balance_cop
            FROM fact_desempeno_mensual
            ORDER BY loan_id, months_on_book
            """,
            conn,
        )
    return loans_df, payments_df


def get_latest_portfolio(loans_df: pd.DataFrame, payments_df: pd.DataFrame) -> pd.DataFrame:
    """Obtiene el último corte mensual disponible por cada crédito activo."""
    latest = (
        payments_df.sort_values(["loan_id", "months_on_book"])
        .groupby("loan_id", as_index=False)
        .tail(1)
    )
    active = latest[latest["balance_cop"] > 0].merge(loans_df, on="loan_id", how="left")

    # Pérdida Esperada simplificada: EL = PD * LGD * EAD (EAD = balance_cop)
    active["pd_estimada"] = active["delinquency_bucket"].map(BUCKET_PD_MAP).fillna(0.015)
    if "lgd_estimada" not in active.columns:
        active["lgd_estimada"] = active["product_type"].map(
            lambda p: float(PRODUCT_CONFIG.get(p, {}).get("lgd", 0.60))  # type: ignore[arg-type]
        )
    active["expected_loss_cop"] = (
        active["pd_estimada"] * active["lgd_estimada"] * active["balance_cop"]
    )
    return active


def compute_portfolio_kpis(active_df: pd.DataFrame) -> dict[str, Any]:
    """Calcula los indicadores clave (KPIs) consolidados de la cartera activa."""
    total_balance = float(active_df["balance_cop"].sum())
    par30_balance = float(active_df.loc[active_df["days_past_due"] > 30, "balance_cop"].sum())
    par90_balance = float(active_df.loc[active_df["days_past_due"] > 90, "balance_cop"].sum())
    total_el = float(active_df["expected_loss_cop"].sum())

    return {
        "creditos_activos": int(len(active_df)),
        "saldo_cartera_cop": round(total_balance, 0),
        "saldo_par30_cop": round(par30_balance, 0),
        "saldo_par90_cop": round(par90_balance, 0),
        "par30_pct": round(100.0 * par30_balance / total_balance, 2) if total_balance else 0.0,
        "par90_pct": round(100.0 * par90_balance / total_balance, 2) if total_balance else 0.0,
        "perdida_esperada_cop": round(total_el, 0),
        "perdida_esperada_pct": round(100.0 * total_el / total_balance, 2) if total_balance else 0.0,
        "tasa_ea_promedio_pct": round(float(active_df["interest_rate_ea"].mean()) * 100.0, 2),
    }


def compute_product_summary(active_df: pd.DataFrame) -> pd.DataFrame:
    """Resumen de morosidad, saldo y pérdida esperada por producto."""
    total_balance = float(active_df["balance_cop"].sum())
    rows: list[dict[str, Any]] = []

    for product, grp in active_df.groupby("product_type"):
        bal = float(grp["balance_cop"].sum())
        par30_bal = float(grp.loc[grp["days_past_due"] > 30, "balance_cop"].sum())
        par90_bal = float(grp.loc[grp["days_past_due"] > 90, "balance_cop"].sum())
        el_cop = float(grp["expected_loss_cop"].sum())
        rows.append(
            {
                "product_type": product,
                "n_creditos": int(len(grp)),
                "saldo_cop": round(bal, 0),
                "participacion_pct": round(100.0 * bal / total_balance, 2) if total_balance else 0.0,
                "par30_pct": round(100.0 * par30_bal / bal, 2) if bal else 0.0,
                "par90_pct": round(100.0 * par90_bal / bal, 2) if bal else 0.0,
                "perdida_esperada_cop": round(el_cop, 0),
                "tasa_ea_promedio_pct": round(float(grp["interest_rate_ea"].mean()) * 100.0, 2),
            }
        )

    return pd.DataFrame(rows).sort_values("par30_pct", ascending=False).reset_index(drop=True)


def compute_bucket_distribution(active_df: pd.DataFrame) -> pd.DataFrame:
    """Distribución de la cartera activa por altura de mora (buckets)."""
    total_balance = float(active_df["balance_cop"].sum())
    grouped = (
        active_df.groupby("delinquency_bucket", as_index=False)
        .agg(n_creditos=("loan_id", "count"), saldo_cop=("balance_cop", "sum"))
    )
    grouped["order"] = grouped["delinquency_bucket"].map(
        {b: i for i, b in enumerate(DELINQUENCY_BUCKETS)}
    )
    grouped = grouped.sort_values("order").drop(columns=["order"]).reset_index(drop=True)
    grouped["participacion_pct"] = (
        (100.0 * grouped["saldo_cop"] / total_balance).round(2) if total_balance else 0.0
    )
    return grouped


def compute_vintage_table(loans_df: pd.DataFrame, payments_df: pd.DataFrame) -> pd.DataFrame:
    """Calcula la tabla pivote de cosechas: PAR30 (%) por `origination_month` y MOB."""
    merged = payments_df.merge(loans_df[["loan_id", "origination_month"]], on="loan_id", how="left")
    merged["saldo_mora_30"] = merged["balance_cop"].where(merged["days_past_due"] > 30, 0)

    agg = (
        merged.groupby(["origination_month", "months_on_book"], as_index=False)
        .agg(saldo_total=("balance_cop", "sum"), saldo_mora_30=("saldo_mora_30", "sum"))
    )
    agg["par30_pct"] = (
        100.0 * agg["saldo_mora_30"] / agg["saldo_total"].replace(0, pd.NA)
    ).fillna(0.0).round(2)

    pivot = agg.pivot(index="origination_month", columns="months_on_book", values="par30_pct")
    return pivot.sort_index()


def compute_roll_rate_matrix(payments_df: pd.DataFrame) -> pd.DataFrame:
    """Calcula la matriz de transición mensual (roll rates %) entre buckets de mora."""
    ordered = payments_df.sort_values(["loan_id", "months_on_book"]).copy()
    ordered["prev_bucket"] = ordered.groupby("loan_id")["delinquency_bucket"].shift(1)
    transitions = ordered.dropna(subset=["prev_bucket"])

    counts = pd.crosstab(transitions["prev_bucket"], transitions["delinquency_bucket"])
    counts = counts.reindex(index=DELINQUENCY_BUCKETS, columns=DELINQUENCY_BUCKETS, fill_value=0)

    row_sums = counts.sum(axis=1)
    matrix_pct = counts.div(row_sums.replace(0, 1), axis=0) * 100.0
    return matrix_pct.round(2)


def compute_segment_risk(active_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Calcula PAR30 por banda de DTI x Score interno y top segmentos de riesgo."""
    df = active_df.copy()
    df["dti_band"] = pd.cut(
        df["debt_to_income_ratio"],
        bins=[0.0, 0.25, 0.40, 1.0],
        labels=["DTI Bajo (<25%)", "DTI Medio (25%-40%)", "DTI Alto (>=40%)"],
        include_lowest=True,
    )
    df["score_band"] = pd.cut(
        df["credit_score_interno"],
        bins=[299, 549, 699, 900],
        labels=["Score Bajo (<550)", "Score Medio (550-699)", "Score Alto (>=700)"],
    )

    df["saldo_mora_30"] = df["balance_cop"].where(df["days_past_due"] > 30, 0)
    dti_score = (
        df.groupby(["dti_band", "score_band"], observed=False, as_index=False)
        .agg(
            n_creditos=("loan_id", "count"),
            saldo_cop=("balance_cop", "sum"),
            saldo_mora_30=("saldo_mora_30", "sum"),
        )
    )
    dti_score["par30_pct"] = (
        100.0 * dti_score["saldo_mora_30"] / dti_score["saldo_cop"].replace(0, pd.NA)
    ).fillna(0.0).round(2)

    top_segments = (
        df.groupby(["product_type", "city", "dti_band"], observed=False, as_index=False)
        .agg(
            n_creditos=("loan_id", "count"),
            saldo_cop=("balance_cop", "sum"),
            saldo_mora_30=("saldo_mora_30", "sum"),
            perdida_esperada_cop=("expected_loss_cop", "sum"),
        )
    )
    top_segments["par30_pct"] = (
        100.0 * top_segments["saldo_mora_30"] / top_segments["saldo_cop"].replace(0, pd.NA)
    ).fillna(0.0).round(2)
    top_segments = (
        top_segments[top_segments["n_creditos"] >= 15]
        .sort_values("par30_pct", ascending=False)
        .head(12)
        .reset_index(drop=True)
    )

    return dti_score, top_segments


def run_analysis(
    db_path: Path | None = None,
    summary_json_path: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta todo el análisis de riesgo y exporta el resumen a JSON."""
    ensure_directories()
    loans_df, payments_df = load_analysis_data(db_path)
    active_df = get_latest_portfolio(loans_df, payments_df)

    kpis = compute_portfolio_kpis(active_df)
    product_summary = compute_product_summary(active_df)
    bucket_dist = compute_bucket_distribution(active_df)
    vintage_pivot = compute_vintage_table(loans_df, payments_df)
    roll_matrix = compute_roll_rate_matrix(payments_df)
    dti_score_df, top_segments_df = compute_segment_risk(active_df)

    # Identificar la cosecha con mayor PAR30 en MOB 12 (si existe)
    mob_col = 12 if 12 in vintage_pivot.columns else vintage_pivot.columns[-1]
    worst_cohort = str(vintage_pivot[mob_col].idxmax())
    worst_cohort_par30 = float(vintage_pivot[mob_col].max())

    summary_payload: dict[str, Any] = {
        "institucion": "Financiera Caribe Digital (Datos 100% sintéticos)",
        "kpis": kpis,
        "peor_cosecha_mob_referencia": {
            "mob": int(mob_col),
            "origination_month": worst_cohort,
            "par30_pct": round(worst_cohort_par30, 2),
        },
        "por_producto": product_summary.to_dict(orient="records"),
        "por_bucket": bucket_dist.to_dict(orient="records"),
        "roll_rates_pct": roll_matrix.to_dict(orient="index"),
    }

    target_json = summary_json_path or SUMMARY_JSON_PATH
    target_json.parent.mkdir(parents=True, exist_ok=True)
    target_json.write_text(json.dumps(summary_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "kpis": kpis,
        "product_summary": product_summary,
        "bucket_distribution": bucket_dist,
        "vintage_pivot": vintage_pivot,
        "roll_matrix": roll_matrix,
        "dti_score": dti_score_df,
        "top_segments": top_segments_df,
        "summary_payload": summary_payload,
    }


if __name__ == "__main__":
    results = run_analysis()
    print("KPIs de Cartera:", results["kpis"])
