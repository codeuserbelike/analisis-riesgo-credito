"""Pipeline ETL: carga, limpieza, validación referencial y persistencia en SQL.

Soporta SQLite por defecto (`output/riesgo_credito.db` usando `sqlite3`) y
PostgreSQL opcional mediante la variable de entorno `DATABASE_URL` (SQLAlchemy).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from src.config import (
    DATABASE_URL,
    DATA_RAW_DIR,
    DB_PATH,
    PRODUCT_CONFIG,
    SQL_DIR,
    ensure_directories,
)


def load_raw_csvs(raw_dir: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Carga los archivos CSV crudos de clientes, créditos y pagos mensuales."""
    source_dir = raw_dir or DATA_RAW_DIR
    clients = pd.read_csv(source_dir / "clientes.csv")
    loans = pd.read_csv(source_dir / "creditos.csv")
    payments = pd.read_csv(source_dir / "pagos_mensuales.csv")
    return clients, loans, payments


def clean_and_validate(
    clients: pd.DataFrame,
    loans: pd.DataFrame,
    payments: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Limpia duplicados, valida rangos e integridad referencial entre tablas."""
    clients_clean = (
        clients.dropna(subset=["client_id"])
        .drop_duplicates(subset=["client_id"])
        .copy()
    )
    clients_clean = clients_clean[
        (clients_clean["age"].between(18, 100))
        & (clients_clean["income_cop"] > 0)
        & (clients_clean["credit_score_interno"].between(300, 900))
        & (clients_clean["debt_to_income_ratio"].between(0, 1))
    ]

    # Dimensión de productos
    dim_products = pd.DataFrame(
        [
            {
                "product_id": idx,
                "product_type": prod_name,
                "lgd_estimada": float(cfg["lgd"]),  # type: ignore[arg-type]
            }
            for idx, (prod_name, cfg) in enumerate(PRODUCT_CONFIG.items(), start=1)
        ]
    )
    product_id_map = dict(zip(dim_products["product_type"], dim_products["product_id"]))

    # Validación referencial: créditos -> clientes y productos
    valid_clients = set(clients_clean["client_id"])
    loans_clean = (
        loans.dropna(subset=["loan_id", "client_id", "product_type"])
        .drop_duplicates(subset=["loan_id"])
        .copy()
    )
    loans_clean = loans_clean[
        loans_clean["client_id"].isin(valid_clients)
        & loans_clean["product_type"].isin(product_id_map.keys())
        & (loans_clean["principal_cop"] > 0)
        & (loans_clean["term_months"] > 0)
    ]
    loans_clean["product_id"] = loans_clean["product_type"].map(product_id_map).astype(int)
    loans_clean = loans_clean[
        [
            "loan_id",
            "client_id",
            "product_id",
            "product_type",
            "principal_cop",
            "interest_rate_ea",
            "term_months",
            "origination_month",
        ]
    ]

    # Validación referencial: pagos mensuales -> créditos
    valid_loans = set(loans_clean["loan_id"])
    payments_clean = (
        payments.dropna(subset=["loan_id", "snapshot_month"])
        .drop_duplicates(subset=["loan_id", "snapshot_month"])
        .copy()
    )
    payments_clean = payments_clean[
        payments_clean["loan_id"].isin(valid_loans)
        & (payments_clean["months_on_book"] >= 1)
        & (payments_clean["days_past_due"] >= 0)
        & (payments_clean["balance_cop"] >= 0)
    ]

    return clients_clean, dim_products, loans_clean, payments_clean


def persist_to_sqlite(
    clients: pd.DataFrame,
    dim_products: pd.DataFrame,
    loans: pd.DataFrame,
    payments: pd.DataFrame,
    db_path: Path | None = None,
) -> Path:
    """Persiste el modelo estrella en SQLite aplicando el DDL de `sql/schema.sql`."""
    target_db = db_path or DB_PATH
    target_db.parent.mkdir(parents=True, exist_ok=True)
    if target_db.exists():
        target_db.unlink()

    schema_sql = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")

    with sqlite3.connect(target_db) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(schema_sql)
        clients.to_sql("dim_clientes", conn, if_exists="append", index=False)
        dim_products.to_sql("dim_productos", conn, if_exists="append", index=False)
        loans.to_sql("fact_creditos", conn, if_exists="append", index=False)
        payments.to_sql("fact_desempeno_mensual", conn, if_exists="append", index=False)
        conn.commit()

    return target_db


def persist_to_postgres(
    clients: pd.DataFrame,
    dim_products: pd.DataFrame,
    loans: pd.DataFrame,
    payments: pd.DataFrame,
    database_url: str,
) -> None:
    """Persiste el modelo estrella en PostgreSQL usando SQLAlchemy."""
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)
    schema_sql = (SQL_DIR / "schema.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for stmt in schema_sql.split(";"):
            if stmt.strip():
                conn.execute(text(stmt))
        clients.to_sql("dim_clientes", conn, if_exists="append", index=False)
        dim_products.to_sql("dim_productos", conn, if_exists="append", index=False)
        loans.to_sql("fact_creditos", conn, if_exists="append", index=False)
        payments.to_sql("fact_desempeno_mensual", conn, if_exists="append", index=False)


def run_etl(raw_dir: Path | None = None, db_path: Path | None = None) -> dict[str, int]:
    """Ejecuta el pipeline ETL completo y retorna conteos de filas cargadas."""
    ensure_directories()
    clients, loans, payments = load_raw_csvs(raw_dir)
    c_clean, p_dim, l_clean, pay_clean = clean_and_validate(clients, loans, payments)

    if DATABASE_URL:
        persist_to_postgres(c_clean, p_dim, l_clean, pay_clean, DATABASE_URL)
    else:
        persist_to_sqlite(c_clean, p_dim, l_clean, pay_clean, db_path)

    return {
        "dim_clientes": len(c_clean),
        "dim_productos": len(p_dim),
        "fact_creditos": len(l_clean),
        "fact_desempeno_mensual": len(pay_clean),
    }


if __name__ == "__main__":
    counts = run_etl()
    print("ETL completado:", counts)
