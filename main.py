"""Punto de entrada único del pipeline de Análisis de Riesgo de Crédito.

Ejecuta en secuencia:
1. Generación de datos sintéticos (`generate_data`)
2. Carga, limpieza, validación y persistencia SQL (`etl`)
3. Cálculo de KPIs, cosechas, roll rates y pérdida esperada (`analysis`)
4. Generación de visualizaciones PNG (`charts`)
5. Generación del reporte ejecutivo en Excel (`report`)
"""

from __future__ import annotations

from src.analysis import run_analysis
from src.charts import generate_all_charts
from src.etl import run_etl
from src.generate_data import generate_all_datasets
from src.report import generate_excel_report


def main() -> None:
    """Ejecuta el flujo completo de principio a fin."""
    print("[1/5] Generando datos sintéticos de cartera...")
    clients_df, loans_df, payments_df = generate_all_datasets()
    print(
        f"      -> {len(clients_df):,} clientes, {len(loans_df):,} créditos, "
        f"{len(payments_df):,} snapshots mensuales."
    )

    print("[2/5] Ejecutando ETL y cargando base de datos SQL...")
    etl_counts = run_etl()
    print(f"      -> Tablas cargadas: {etl_counts}")

    print("[3/5] Calculando KPIs, cosechas, roll rates y pérdida esperada...")
    analysis_results = run_analysis()
    kpis = analysis_results["kpis"]
    print(
        f"      -> Saldo activo: ${kpis['saldo_cartera_cop']:,.0f} COP | "
        f"PAR30: {kpis['par30_pct']}% | PAR90: {kpis['par90_pct']}% | "
        f"Pérdida Esperada: ${kpis['perdida_esperada_cop']:,.0f} COP"
    )

    print("[4/5] Generando gráficos en docs/img/...")
    chart_paths = generate_all_charts(analysis_results)
    for p in chart_paths:
        print(f"      -> {p.name}")

    print("[5/5] Generando reporte ejecutivo en Excel...")
    report_path = generate_excel_report(analysis_results)
    print(f"      -> Reporte guardado en {report_path}")
    print("Pipeline finalizado con éxito.")


if __name__ == "__main__":
    main()
