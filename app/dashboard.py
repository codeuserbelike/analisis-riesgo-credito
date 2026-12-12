"""Dashboard interactivo de análisis de riesgo de crédito (Streamlit).

Permite explorar la cartera sintética de Financiera Caribe Digital por producto,
ciudad, nivel de endeudamiento (DTI), cosechas (vintage), matriz de transición
(roll rates) y simular sensibilidad de Pérdida Esperada (EL = PD * LGD * EAD).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Garantiza que la raíz del proyecto esté en sys.path al ejecutar `streamlit run app/dashboard.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st

from src.analysis import (
    compute_portfolio_kpis,
    compute_product_summary,
    compute_roll_rate_matrix,
    compute_segment_risk,
    compute_vintage_table,
    get_latest_portfolio,
    load_analysis_data,
)
from src.config import (
    CITIES,
    DB_PATH,
    DELINQUENCY_BUCKETS,
    INSTITUTION_NAME,
    N_CLIENTS,
    N_LOANS,
    PRODUCT_CONFIG,
    SEED,
)
from src.etl import clean_and_validate
from src.generate_data import generate_clients, generate_loans, generate_monthly_payments

# Paleta bancaria consistente con src/charts.py
COLOR_PRIMARY = "#1B365D"
COLOR_SECONDARY = "#2E6F95"
COLOR_WARN = "#E07A5F"
COLOR_DANGER = "#B22222"
COLOR_ACCENT = "#4A90A4"

COHORT_PALETTE = [
    "#1B365D",
    "#2E6F95",
    "#4A90A4",
    "#7FB069",
    "#D9A441",
    "#8C5E58",
    "#5B5F97",
    "#E07A5F",
]


def _apply_chart_style() -> None:
    """Aplica estilo sobrio a los gráficos de Matplotlib."""
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#CCCCCC",
            "axes.grid": True,
            "grid.alpha": 0.25,
            "grid.linestyle": "--",
            "font.size": 9.5,
            "axes.titlesize": 11.5,
            "axes.titleweight": "bold",
        }
    )


def _generate_in_memory_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Genera el conjunto sintético determinista en memoria si no existe el SQLite."""
    rng = np.random.default_rng(SEED)
    clients_raw = generate_clients(N_CLIENTS, rng)
    loans_raw = generate_loans(clients_raw, N_LOANS, rng)
    payments_raw = generate_monthly_payments(loans_raw, clients_raw, rng)

    clients_clean, dim_products, loans_clean, payments_clean = clean_and_validate(
        clients_raw, loans_raw, payments_raw
    )

    loans_df = (
        loans_clean.merge(clients_clean, on="client_id", how="inner")
        .merge(dim_products[["product_id", "lgd_estimada"]], on="product_id", how="inner")
        [
            [
                "loan_id",
                "client_id",
                "product_type",
                "lgd_estimada",
                "principal_cop",
                "interest_rate_ea",
                "term_months",
                "origination_month",
                "age",
                "city",
                "income_cop",
                "employment_type",
                "credit_score_interno",
                "debt_to_income_ratio",
            ]
        ]
    )
    payments_df = payments_clean.sort_values(["loan_id", "months_on_book"]).reset_index(drop=True)
    return loans_df, payments_df


def load_risk_data_uncached(db_path: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Carga créditos y desempeño mensual desde SQLite o los genera en memoria.

    Retorna `(loans_df, payments_df, fuente)` donde `fuente` indica el origen usado.
    """
    target_db = db_path if db_path is not None else DB_PATH
    if target_db.exists():
        loans_df, payments_df = load_analysis_data(target_db)
        return loans_df, payments_df, f"SQLite ({target_db.name})"

    loans_df, payments_df = _generate_in_memory_data()
    return loans_df, payments_df, "Sintético en memoria (SEED=42)"


@st.cache_data(show_spinner="Cargando cartera de crédito...")
def load_risk_data(db_path_str: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Versión cacheada para Streamlit de la carga de datos de riesgo."""
    path = Path(db_path_str) if db_path_str else None
    return load_risk_data_uncached(path)


def apply_filters_and_stress(
    loans_df: pd.DataFrame,
    payments_df: pd.DataFrame,
    selected_products: list[str],
    selected_cities: list[str],
    max_dti: float = 0.65,
    lgd_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Filtra la cartera según selección del usuario y aplica sensibilidad sobre LGD.

    Retorna los DataFrames filtrados, la cartera activa estresada, KPIs y KPIs base.
    """
    filtered_loans = loans_df[
        loans_df["product_type"].isin(selected_products)
        & loans_df["city"].isin(selected_cities)
        & (loans_df["debt_to_income_ratio"] <= max_dti)
    ].copy()

    if filtered_loans.empty:
        return {
            "filtered_loans": filtered_loans,
            "filtered_payments": payments_df.iloc[0:0].copy(),
            "active_df": pd.DataFrame(),
            "kpis": None,
            "base_el_cop": 0.0,
        }

    valid_loan_ids = set(filtered_loans["loan_id"])
    filtered_payments = payments_df[payments_df["loan_id"].isin(valid_loan_ids)].copy()

    active_df = get_latest_portfolio(filtered_loans, filtered_payments)
    if active_df.empty:
        return {
            "filtered_loans": filtered_loans,
            "filtered_payments": filtered_payments,
            "active_df": active_df,
            "kpis": None,
            "base_el_cop": 0.0,
        }

    base_el_cop = float(active_df["expected_loss_cop"].sum())

    # Simulación what-if: ajuste proporcional de LGD acotado a [0, 1]
    active_df["lgd_estresada"] = np.clip(active_df["lgd_estimada"] * lgd_multiplier, 0.0, 1.0)
    active_df["expected_loss_cop"] = (
        active_df["pd_estimada"] * active_df["lgd_estresada"] * active_df["balance_cop"]
    )
    kpis = compute_portfolio_kpis(active_df)

    return {
        "filtered_loans": filtered_loans,
        "filtered_payments": filtered_payments,
        "active_df": active_df,
        "kpis": kpis,
        "base_el_cop": round(base_el_cop, 0),
    }


def compute_city_summary(active_df: pd.DataFrame) -> pd.DataFrame:
    """Calcula resumen de morosidad, saldo y pérdida esperada por ciudad."""
    total_balance = float(active_df["balance_cop"].sum())
    rows: list[dict[str, Any]] = []

    for city, grp in active_df.groupby("city"):
        bal = float(grp["balance_cop"].sum())
        par30_bal = float(grp.loc[grp["days_past_due"] > 30, "balance_cop"].sum())
        par90_bal = float(grp.loc[grp["days_past_due"] > 90, "balance_cop"].sum())
        el_cop = float(grp["expected_loss_cop"].sum())
        rows.append(
            {
                "city": city,
                "n_creditos": int(len(grp)),
                "saldo_cop": round(bal, 0),
                "participacion_pct": round(100.0 * bal / total_balance, 2) if total_balance else 0.0,
                "par30_pct": round(100.0 * par30_bal / bal, 2) if bal else 0.0,
                "par90_pct": round(100.0 * par90_bal / bal, 2) if bal else 0.0,
                "perdida_esperada_cop": round(el_cop, 0),
            }
        )

    return pd.DataFrame(rows).sort_values("par30_pct", ascending=False).reset_index(drop=True)


def _format_cop_compact(amount: float) -> str:
    """Formatea montos grandes en COP de manera legible (MM / B)."""
    abs_val = abs(amount)
    sign = "-" if amount < 0 else ""
    if abs_val >= 1e9:
        return f"{sign}${abs_val / 1e9:,.2f}B COP"
    if abs_val >= 1e6:
        return f"{sign}${abs_val / 1e6:,.1f}M COP"
    return f"{sign}${abs_val:,.0f} COP"


def _build_product_charts(product_df: pd.DataFrame) -> plt.Figure:
    """Construye gráfico doble: PAR30/PAR90 y distribución de saldo por producto."""
    _apply_chart_style()
    df = product_df.sort_values("par30_pct", ascending=False).reset_index(drop=True)
    x = np.arange(len(df))
    width = 0.35

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.6), dpi=150)

    bars1 = ax1.bar(x - width / 2, df["par30_pct"], width, label="PAR30 (>30 días)", color=COLOR_WARN)
    bars2 = ax1.bar(x + width / 2, df["par90_pct"], width, label="PAR90 (>90 días)", color=COLOR_DANGER)
    ax1.set_xticks(x)
    ax1.set_xticklabels(df["product_type"], rotation=12, ha="right")
    ax1.set_ylabel("Porcentaje de saldo (%)")
    ax1.set_title("Morosidad (PAR30 y PAR90) por Producto")
    ax1.legend(frameon=False)
    ax1.set_ylim(0, max(float(df["par30_pct"].max()) * 1.25, 5.0))

    for bar in list(bars1) + list(bars2):
        h = bar.get_height()
        ax1.annotate(
            f"{h:.1f}%",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.5,
        )

    saldo_b = df["saldo_cop"] / 1e9
    bars3 = ax2.barh(df["product_type"], saldo_b, color=COLOR_PRIMARY, alpha=0.92)
    ax2.invert_yaxis()
    ax2.set_xlabel("Saldo Activo (Miles de millones COP)")
    ax2.set_title("Distribución de Saldo por Producto")
    ax2.set_xlim(0, max(float(saldo_b.max()) * 1.28, 1.0))

    for bar, pct in zip(bars3, df["participacion_pct"]):
        w = bar.get_width()
        ax2.annotate(
            f"${w:,.1f}B ({pct:.1f}%)",
            xy=(w, bar.get_y() + bar.get_height() / 2),
            xytext=(4, 0),
            textcoords="offset points",
            ha="left",
            va="center",
            fontsize=8.5,
        )

    plt.tight_layout()
    return fig


def _build_city_chart(city_df: pd.DataFrame) -> plt.Figure:
    """Construye gráfico de PAR30 y PAR90 por ciudad."""
    _apply_chart_style()
    df = city_df.sort_values("par30_pct", ascending=False).reset_index(drop=True)
    x = np.arange(len(df))
    width = 0.35

    fig, ax = plt.subplots(figsize=(10.5, 4.0), dpi=150)
    bars1 = ax.bar(x - width / 2, df["par30_pct"], width, label="PAR30 (>30 días)", color=COLOR_SECONDARY)
    bars2 = ax.bar(x + width / 2, df["par90_pct"], width, label="PAR90 (>90 días)", color=COLOR_PRIMARY)
    ax.set_xticks(x)
    ax.set_xticklabels(df["city"])
    ax.set_ylabel("Porcentaje de saldo (%)")
    ax.set_title("Morosidad (PAR30 y PAR90) por Ciudad")
    ax.legend(frameon=False)
    ax.set_ylim(0, max(float(df["par30_pct"].max()) * 1.28, 5.0))

    for bar in list(bars1) + list(bars2):
        h = bar.get_height()
        ax.annotate(
            f"{h:.1f}%",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.0,
        )

    plt.tight_layout()
    return fig


def _build_vintage_chart(vintage_pivot: pd.DataFrame, selected_cohorts: list[str]) -> plt.Figure:
    """Construye curvas de cosechas (PAR30 % vs MOB) para las cosechas seleccionadas."""
    _apply_chart_style()
    fig, ax = plt.subplots(figsize=(11.0, 4.8), dpi=150)

    for idx, cohort in enumerate(selected_cohorts):
        if cohort not in vintage_pivot.index:
            continue
        series = vintage_pivot.loc[cohort].dropna()
        if series.empty:
            continue
        is_alert = cohort == "2025-03"
        ax.plot(
            series.index,
            series.values,
            marker="s" if is_alert else "o",
            markersize=4.5 if is_alert else 3.8,
            linewidth=2.4 if is_alert else 1.9,
            linestyle="--" if is_alert else "-",
            color=COLOR_DANGER if is_alert else COHORT_PALETTE[idx % len(COHORT_PALETTE)],
            label=f"{cohort} (alerta)" if is_alert else cohort,
        )

    ax.set_xlabel("Meses en Libro (MOB - Months on Book)")
    ax.set_ylabel("PAR30 (%)")
    ax.set_title("Evolución de Morosidad >30 Días (PAR30) por Cosecha de Originación")
    if not vintage_pivot.columns.empty:
        ax.set_xticks(range(1, int(vintage_pivot.columns.max()) + 1))
    ax.legend(loc="upper left", ncol=2, frameon=True, facecolor="white", framealpha=0.9, fontsize=8.5)
    plt.tight_layout()
    return fig


def _build_roll_rate_chart(roll_matrix: pd.DataFrame) -> plt.Figure:
    """Construye mapa de calor de la matriz de transición mensual (roll rates)."""
    _apply_chart_style()
    short_labels = ["Al día (0d)", "Mora 1-30", "Mora 31-60", "Mora 61-90", "Castigada (>90)"]
    mat = roll_matrix.reindex(index=DELINQUENCY_BUCKETS, columns=DELINQUENCY_BUCKETS, fill_value=0.0)

    fig, ax = plt.subplots(figsize=(6.8, 5.2), dpi=150)
    im = ax.imshow(mat.values, cmap="YlOrRd", vmin=0, vmax=100)

    ax.set_xticks(np.arange(len(short_labels)))
    ax.set_yticks(np.arange(len(short_labels)))
    ax.set_xticklabels(short_labels, rotation=22, ha="right")
    ax.set_yticklabels(short_labels)
    ax.set_xlabel("Estado en mes t (Bucket actual)")
    ax.set_ylabel("Estado en mes t-1 (Bucket anterior)")
    ax.set_title("Matriz de Transición Mensual (Roll Rates %)")
    ax.grid(False)

    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            val = float(mat.iloc[i, j])
            text_color = "white" if val >= 55 else "#1A1A1A"
            ax.text(j, i, f"{val:.1f}%", ha="center", va="center", color=text_color, fontsize=9, fontweight="bold")

    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Probabilidad de transición (%)")
    plt.tight_layout()
    return fig


def _build_dti_score_chart(dti_score_df: pd.DataFrame) -> plt.Figure:
    """Construye gráfico de PAR30 (%) por rango de DTI y banda de score interno."""
    _apply_chart_style()
    pivot = dti_score_df.pivot(index="dti_band", columns="score_band", values="par30_pct").fillna(0.0)

    fig, ax = plt.subplots(figsize=(6.8, 5.2), dpi=150)
    x = np.arange(len(pivot.index))
    n_cols = len(pivot.columns)
    width = 0.24
    colors = [COLOR_DANGER, COLOR_WARN, COLOR_SECONDARY]

    for idx, col in enumerate(pivot.columns):
        offset = (idx - (n_cols - 1) / 2) * width
        bars = ax.bar(x + offset, pivot[col], width, label=str(col), color=colors[idx % len(colors)])
        for bar in bars:
            h = bar.get_height()
            ax.annotate(
                f"{h:.1f}%",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.0,
            )

    ax.set_xticks(x)
    ax.set_xticklabels([str(lbl) for lbl in pivot.index], rotation=8)
    ax.set_ylabel("PAR30 (%)")
    ax.set_title("PAR30 (%) por Nivel de Endeudamiento (DTI) y Score Interno")
    max_val = float(pivot.values.max()) if pivot.size else 5.0
    ax.set_ylim(0, max(max_val * 1.25, 5.0))
    ax.legend(title="Banda de Score", frameon=False, fontsize=8.5)
    plt.tight_layout()
    return fig


def main() -> None:
    """Renderiza el dashboard interactivo de riesgo de crédito."""
    st.set_page_config(
        page_title=f"Riesgo de Crédito | {INSTITUTION_NAME}",
        page_icon="📊",
        layout="wide",
    )

    loans_df, payments_df, data_source = load_risk_data()

    # Encabezado principal
    st.title(f"📊 Análisis de Riesgo de Crédito — {INSTITUTION_NAME}")
    st.caption(
        f"Datos 100% sintéticos y reproducibles (`SEED = {SEED}`) · Fuente activa: **{data_source}** · "
        "Simulación de morosidad, cosechas, roll rates y pérdida esperada (`EL = PD × LGD × EAD`)."
    )

    # --- Barra lateral de filtros y simulación ---
    st.sidebar.header("Filtros de Cartera")

    all_products = list(PRODUCT_CONFIG.keys())
    selected_products = st.sidebar.multiselect(
        "Productos de crédito",
        options=all_products,
        default=all_products,
    )

    available_cities = sorted(set(loans_df["city"].dropna().unique()) | set(CITIES))
    selected_cities = st.sidebar.multiselect(
        "Ciudades",
        options=available_cities,
        default=available_cities,
    )

    max_dti_pct = st.sidebar.slider(
        "Umbral máximo de DTI (%)",
        min_value=15,
        max_value=65,
        value=65,
        step=5,
        help="Filtra créditos cuyos clientes tienen relación deuda/ingreso (DTI) menor o igual al umbral.",
    )

    st.sidebar.divider()
    st.sidebar.header("Simulación What-If (EL)")
    lgd_multiplier = st.sidebar.slider(
        "Factor de sensibilidad LGD",
        min_value=0.50,
        max_value=1.50,
        value=1.00,
        step=0.05,
        format="%.2fx",
        help=(
            "Escala la severidad de pérdida (LGD) por producto para simular estrés en la "
            "Pérdida Esperada: EL = PD × (LGD × factor) × EAD."
        ),
    )

    if not selected_products or not selected_cities:
        st.warning("Selecciona al menos un producto y una ciudad en la barra lateral para visualizar la cartera.")
        st.stop()

    state = apply_filters_and_stress(
        loans_df=loans_df,
        payments_df=payments_df,
        selected_products=selected_products,
        selected_cities=selected_cities,
        max_dti=max_dti_pct / 100.0,
        lgd_multiplier=lgd_multiplier,
    )

    active_df = state["active_df"]
    kpis = state["kpis"]
    if active_df.empty or kpis is None:
        st.warning("No se encontraron créditos activos con los filtros seleccionados. Ajusta los criterios en la barra lateral.")
        st.stop()

    filtered_loans = state["filtered_loans"]
    filtered_payments = state["filtered_payments"]
    base_el_cop = state["base_el_cop"]

    # --- Tarjetas KPI superiores ---
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Créditos activos", f"{kpis['creditos_activos']:,}")
    c2.metric("Saldo total (COP)", _format_cop_compact(kpis["saldo_cartera_cop"]))
    c3.metric("PAR30 (>30 días)", f"{kpis['par30_pct']:.2f}%", help=_format_cop_compact(kpis["saldo_par30_cop"]))
    c4.metric("PAR90 (>90 días)", f"{kpis['par90_pct']:.2f}%", help=_format_cop_compact(kpis["saldo_par90_cop"]))

    el_delta_str = f"{kpis['perdida_esperada_pct']:.2f}% del saldo"
    if abs(lgd_multiplier - 1.0) > 1e-6:
        diff_cop = kpis["perdida_esperada_cop"] - base_el_cop
        sign = "+" if diff_cop >= 0 else ""
        el_delta_str = f"{kpis['perdida_esperada_pct']:.2f}% saldo ({sign}{_format_cop_compact(diff_cop)} vs base)"
    c5.metric(
        "Pérdida Esperada (EL)",
        _format_cop_compact(kpis["perdida_esperada_cop"]),
        delta=el_delta_str,
        delta_color="off",
    )

    st.divider()

    # --- Pestañas interactivas ---
    tab1, tab2, tab3 = st.tabs(
        [
            "📦 Mora por Producto y Ciudad",
            "📈 Análisis de Cosechas (Vintage)",
            "🔄 Matriz de Transición (Roll Rates) y DTI",
        ]
    )

    # TAB 1: Mora por Producto y Ciudad
    with tab1:
        product_summary = compute_product_summary(active_df)
        city_summary = compute_city_summary(active_df)

        st.subheader("Calidad y Distribución de Cartera por Producto")
        fig_prod = _build_product_charts(product_summary)
        st.pyplot(fig_prod, width="stretch")
        plt.close(fig_prod)

        st.markdown("**Resumen por Producto**")
        st.dataframe(
            product_summary.rename(
                columns={
                    "product_type": "Producto",
                    "n_creditos": "Créditos",
                    "saldo_cop": "Saldo (COP)",
                    "participacion_pct": "Participación (%)",
                    "par30_pct": "PAR30 (%)",
                    "par90_pct": "PAR90 (%)",
                    "perdida_esperada_cop": "Pérdida Esperada (COP)",
                    "tasa_ea_promedio_pct": "Tasa EA Prom. (%)",
                }
            ),
            width="stretch",
            hide_index=True,
        )

        st.subheader("Desempeño por Ciudad")
        fig_city = _build_city_chart(city_summary)
        st.pyplot(fig_city, width="stretch")
        plt.close(fig_city)

        st.dataframe(
            city_summary.rename(
                columns={
                    "city": "Ciudad",
                    "n_creditos": "Créditos",
                    "saldo_cop": "Saldo (COP)",
                    "participacion_pct": "Participación (%)",
                    "par30_pct": "PAR30 (%)",
                    "par90_pct": "PAR90 (%)",
                    "perdida_esperada_cop": "Pérdida Esperada (COP)",
                }
            ),
            width="stretch",
            hide_index=True,
        )

    # TAB 2: Análisis de Cosechas (Vintage)
    with tab2:
        st.subheader("Curvas de Maduración de Morosidad por Cosecha (PAR30 % vs MOB)")
        vintage_pivot = compute_vintage_table(filtered_loans, filtered_payments)
        all_cohorts = list(vintage_pivot.index)

        default_cohorts = [
            c
            for c in ["2024-01", "2024-06", "2024-12", "2025-01", "2025-03", "2025-05"]
            if c in all_cohorts
        ]
        if not default_cohorts:
            default_cohorts = all_cohorts[:6]

        selected_cohorts = st.multiselect(
            "Seleccionar cosechas de originación (YYYY-MM)",
            options=all_cohorts,
            default=default_cohorts,
        )

        if selected_cohorts:
            fig_vintage = _build_vintage_chart(vintage_pivot, selected_cohorts)
            st.pyplot(fig_vintage, width="stretch")
            plt.close(fig_vintage)
        else:
            st.info("Selecciona al menos una cosecha para graficar su curva de maduración.")

        st.markdown("**Tabla de Cosechas — PAR30 (%) por Mes en Libro (MOB)**")
        vintage_display = vintage_pivot.copy()
        vintage_display.columns = [f"MOB {int(c)}" for c in vintage_display.columns]
        vintage_display.index.name = "Cosecha"
        st.dataframe(
            vintage_display.style.background_gradient(cmap="YlOrRd", axis=None, vmin=0, vmax=25).format(
                "{:.2f}%", na_rep="—"
            ),
            width="stretch",
        )

    # TAB 3: Matriz de Transición (Roll Rates) y DTI
    with tab3:
        roll_matrix = compute_roll_rate_matrix(filtered_payments)
        dti_score_df, top_segments_df = compute_segment_risk(active_df)

        col_left, col_right = st.columns(2)
        with col_left:
            st.subheader("Matriz de Transición (Roll Rates)")
            fig_roll = _build_roll_rate_chart(roll_matrix)
            st.pyplot(fig_roll, width="stretch")
            plt.close(fig_roll)

        with col_right:
            st.subheader("Perfil de Riesgo por DTI y Score Interno")
            fig_dti = _build_dti_score_chart(dti_score_df)
            st.pyplot(fig_dti, width="stretch")
            plt.close(fig_dti)

        st.markdown("**Top Segmentos de Mayor Riesgo (Producto × Ciudad × Banda DTI)**")
        if top_segments_df.empty:
            st.info("No hay segmentos con al menos 15 créditos bajo los filtros actuales.")
        else:
            st.dataframe(
                top_segments_df.rename(
                    columns={
                        "product_type": "Producto",
                        "city": "Ciudad",
                        "dti_band": "Banda DTI",
                        "n_creditos": "Créditos",
                        "saldo_cop": "Saldo (COP)",
                        "saldo_mora_30": "Saldo PAR30 (COP)",
                        "perdida_esperada_cop": "Pérdida Esperada (COP)",
                        "par30_pct": "PAR30 (%)",
                    }
                ),
                width="stretch",
                hide_index=True,
            )


if __name__ == "__main__":
    main()
