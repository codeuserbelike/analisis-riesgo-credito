"""Generación de visualizaciones de riesgo de crédito en alta resolución (PNG).

Produce 4 gráficos en `docs/img/` usando matplotlib:
1. 01_mora_por_producto.png
2. 02_analisis_cosechas.png
3. 03_matriz_transicion.png
4. 04_riesgo_dti_score.png
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.config import DELINQUENCY_BUCKETS, DOCS_IMG_DIR, ensure_directories

# Paleta sobria orientada a analítica bancaria
COLOR_PRIMARY = "#1B365D"
COLOR_SECONDARY = "#2E6F95"
COLOR_WARN = "#E07A5F"
COLOR_DANGER = "#B22222"
COLOR_MUTED = "#6C757D"


def _apply_style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#CCCCCC",
            "axes.grid": True,
            "grid.alpha": 0.25,
            "grid.linestyle": "--",
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
        }
    )


def plot_delinquency_by_product(product_df: pd.DataFrame, out_dir: Path) -> Path:
    """Gráfico 1: PAR30, PAR90 y saldo de cartera por producto."""
    _apply_style()
    df = product_df.sort_values("par30_pct", ascending=False).reset_index(drop=True)
    x = np.arange(len(df))
    width = 0.35

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.2), dpi=200)

    bars1 = ax1.bar(x - width / 2, df["par30_pct"], width, label="PAR30 (>30 días)", color=COLOR_WARN)
    bars2 = ax1.bar(x + width / 2, df["par90_pct"], width, label="PAR90 (>90 días)", color=COLOR_DANGER)
    ax1.set_xticks(x)
    ax1.set_xticklabels(df["product_type"], rotation=12, ha="right")
    ax1.set_ylabel("Porcentaje de saldo (%)")
    ax1.set_title("Tasas de Morosidad (PAR30 y PAR90) por Producto")
    ax1.legend(frameon=False)
    ax1.set_ylim(0, max(df["par30_pct"].max() * 1.25, 5.0))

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

    saldo_mm = df["saldo_cop"] / 1e9
    bars3 = ax2.barh(df["product_type"], saldo_mm, color=COLOR_PRIMARY, alpha=0.9)
    ax2.invert_yaxis()
    ax2.set_xlabel("Saldo de Cartera (Miles de millones COP)")
    ax2.set_title("Distribución de Saldo Activo por Producto")
    ax2.set_xlim(0, saldo_mm.max() * 1.22)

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

    fig.suptitle(
        "Financiera Caribe Digital — Calidad y Tamaño de Cartera por Producto (Datos Sintéticos)",
        fontsize=12.5,
        fontweight="bold",
        y=0.98,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    out_path = out_dir / "01_mora_por_producto.png"
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path


def plot_vintage_curves(vintage_pivot: pd.DataFrame, out_dir: Path) -> Path:
    """Gráfico 2: Curvas de cosechas (PAR30 % vs Meses en Libro)."""
    _apply_style()
    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=200)

    # Agrupar cosechas por trimestre para lectura ejecutiva y destacar 2025-03
    df = vintage_pivot.copy()
    quarters = pd.PeriodIndex(df.index, freq="M").asfreq("Q").astype(str)
    q_curves = df.groupby(quarters).mean()

    palette = ["#1B365D", "#2E6F95", "#4A90A4", "#7FB069", "#D9A441", "#8C5E58"]
    for idx, (q_label, row) in enumerate(q_curves.iterrows()):
        valid = row.dropna()
        ax.plot(
            valid.index,
            valid.values,
            marker="o",
            markersize=4,
            linewidth=2.0,
            color=palette[idx % len(palette)],
            label=f"Trimestre {q_label}",
        )

    if "2025-03" in df.index:
        c_2025_03 = df.loc["2025-03"].dropna()
        ax.plot(
            c_2025_03.index,
            c_2025_03.values,
            linestyle="--",
            marker="s",
            markersize=4.5,
            linewidth=2.4,
            color=COLOR_DANGER,
            label="Cosecha 2025-03 (alerta originación)",
        )

    ax.set_xlabel("Meses en Libro (MOB - Months on Book)")
    ax.set_ylabel("PAR30 (%)")
    ax.set_title("Análisis de Cosechas (Vintage): Evolución de Mora >30 Días por Trimestre de Originación")
    ax.set_xticks(range(1, int(df.columns.max()) + 1))
    ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.9, fontsize=8.5)
    plt.tight_layout()

    out_path = out_dir / "02_analisis_cosechas.png"
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path


def plot_roll_rate_matrix(roll_matrix: pd.DataFrame, out_dir: Path) -> Path:
    """Gráfico 3: Mapa de calor de la matriz de transición (roll rates)."""
    _apply_style()
    short_labels = ["Al día (0d)", "Mora 1-30", "Mora 31-60", "Mora 61-90", "Castigada (>90)"]
    mat = roll_matrix.reindex(index=DELINQUENCY_BUCKETS, columns=DELINQUENCY_BUCKETS, fill_value=0.0)

    fig, ax = plt.subplots(figsize=(8.6, 6.4), dpi=200)
    im = ax.imshow(mat.values, cmap="YlOrRd", vmin=0, vmax=100)

    ax.set_xticks(np.arange(len(short_labels)))
    ax.set_yticks(np.arange(len(short_labels)))
    ax.set_xticklabels(short_labels, rotation=20, ha="right")
    ax.set_yticklabels(short_labels)
    ax.set_xlabel("Estado en mes t (Bucket actual)")
    ax.set_ylabel("Estado en mes t-1 (Bucket anterior)")
    ax.set_title("Matriz de Transición Mensual (Roll Rates %)")
    ax.grid(False)

    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            val = mat.iloc[i, j]
            text_color = "white" if val >= 55 else "#1A1A1A"
            ax.text(j, i, f"{val:.1f}%", ha="center", va="center", color=text_color, fontsize=9.5, fontweight="bold")

    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Probabilidad de transición (%)")
    plt.tight_layout()

    out_path = out_dir / "03_matriz_transicion.png"
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path


def plot_dti_score_risk(dti_score_df: pd.DataFrame, out_dir: Path) -> Path:
    """Gráfico 4: PAR30 (%) por rango de DTI y banda de score interno."""
    _apply_style()
    pivot = dti_score_df.pivot(index="dti_band", columns="score_band", values="par30_pct").fillna(0.0)

    fig, ax = plt.subplots(figsize=(9.2, 5.2), dpi=200)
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
                fontsize=8.5,
            )

    ax.set_xticks(x)
    ax.set_xticklabels([str(lbl) for lbl in pivot.index])
    ax.set_ylabel("PAR30 (%)")
    ax.set_title("Morosidad >30 Días (PAR30) por Nivel de Endeudamiento (DTI) y Score Interno")
    ax.set_ylim(0, max(pivot.values.max() * 1.25, 5.0))
    ax.legend(title="Banda de Score", frameon=False)
    plt.tight_layout()

    out_path = out_dir / "04_riesgo_dti_score.png"
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path


def generate_all_charts(analysis_results: dict[str, Any], out_dir: Path | None = None) -> list[Path]:
    """Genera los 4 gráficos PNG del proyecto en `docs/img/`."""
    ensure_directories()
    target_dir = out_dir or DOCS_IMG_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    paths = [
        plot_delinquency_by_product(analysis_results["product_summary"], target_dir),
        plot_vintage_curves(analysis_results["vintage_pivot"], target_dir),
        plot_roll_rate_matrix(analysis_results["roll_matrix"], target_dir),
        plot_dti_score_risk(analysis_results["dti_score"], target_dir),
    ]
    return paths
