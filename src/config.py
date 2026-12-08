"""Configuración central del proyecto de análisis de riesgo de crédito.

Define rutas, semilla aleatoria fija y parámetros de negocio para la
institución ficticia Financiera Caribe Digital (datos 100% sintéticos).
"""

from __future__ import annotations

import os
from pathlib import Path

# Rutas principales del proyecto
BASE_DIR: Path = Path(__file__).resolve().parent.parent
DATA_RAW_DIR: Path = BASE_DIR / "data" / "raw"
OUTPUT_DIR: Path = BASE_DIR / "output"
REPORTS_DIR: Path = BASE_DIR / "reports"
DOCS_IMG_DIR: Path = BASE_DIR / "docs" / "img"
SQL_DIR: Path = BASE_DIR / "sql"
NOTEBOOKS_DIR: Path = BASE_DIR / "notebooks"

DB_PATH: Path = OUTPUT_DIR / "riesgo_credito.db"
REPORT_XLSX_PATH: Path = OUTPUT_DIR / "reporte_riesgo_credito.xlsx"
SUMMARY_JSON_PATH: Path = REPORTS_DIR / "resumen_riesgo.json"

# Conexión opcional a PostgreSQL mediante variable de entorno
DATABASE_URL: str = os.environ.get("DATABASE_URL", "")

# Semilla fija para reproducibilidad total
SEED: int = 42

# Parámetros de generación sintética
INSTITUTION_NAME: str = "Financiera Caribe Digital"
N_CLIENTS: int = 6_000
N_LOANS: int = 8_000

# 18 cosechas mensuales de originación (2024-01 a 2025-06)
ORIGINATION_START_YEAR: int = 2024
ORIGINATION_START_MONTH: int = 1
N_COHORTS: int = 18
OBSERVATION_CUTOFF_YM: str = "2026-06"
MAX_MOB: int = 18

# Productos de crédito y parámetros de negocio (montos en COP)
PRODUCT_CONFIG: dict[str, dict[str, object]] = {
    "Consumo": {
        "weight": 0.36,
        "min_principal": 3_000_000,
        "max_principal": 35_000_000,
        "ea_range": (0.18, 0.27),
        "terms": [12, 24, 36, 48],
        "risk_multiplier": 1.00,
        "lgd": 0.65,
    },
    "Libre Inversión": {
        "weight": 0.28,
        "min_principal": 5_000_000,
        "max_principal": 60_000_000,
        "ea_range": (0.16, 0.25),
        "terms": [12, 24, 36, 48, 60],
        "risk_multiplier": 0.90,
        "lgd": 0.60,
    },
    "Microcrédito": {
        "weight": 0.20,
        "min_principal": 1_500_000,
        "max_principal": 18_000_000,
        "ea_range": (0.28, 0.42),
        "terms": [12, 18, 24],
        "risk_multiplier": 1.75,
        "lgd": 0.75,
    },
    "Vehículo": {
        "weight": 0.16,
        "min_principal": 20_000_000,
        "max_principal": 110_000_000,
        "ea_range": (0.13, 0.20),
        "terms": [24, 36, 48, 60],
        "risk_multiplier": 0.55,
        "lgd": 0.35,
    },
}

# Ciudades principales de Colombia
CITIES: list[str] = [
    "Bogotá",
    "Medellín",
    "Cali",
    "Barranquilla",
    "Cartagena",
    "Bucaramanga",
]
CITY_WEIGHTS: list[float] = [0.34, 0.22, 0.14, 0.12, 0.10, 0.08]

EMPLOYMENT_TYPES: list[str] = [
    "Empleado",
    "Independiente",
    "Comerciante",
    "Pensionado",
]
EMPLOYMENT_WEIGHTS: list[float] = [0.52, 0.24, 0.16, 0.08]

# Buckets estándar de altura de mora en banca colombiana
DELINQUENCY_BUCKETS: list[str] = [
    "Al día (0 días)",
    "Mora 1-30",
    "Mora 31-60",
    "Mora 61-90",
    "Cartera castigada (>90)",
]

# Probabilidad de incumplimiento (PD) simplificada por bucket para Pérdida Esperada
BUCKET_PD_MAP: dict[str, float] = {
    "Al día (0 días)": 0.015,
    "Mora 1-30": 0.12,
    "Mora 31-60": 0.35,
    "Mora 61-90": 0.65,
    "Cartera castigada (>90)": 0.95,
}


def classify_delinquency_bucket(days_past_due: int) -> str:
    """Clasifica los días de mora en el bucket bancario correspondiente."""
    if days_past_due <= 0:
        return "Al día (0 días)"
    if days_past_due <= 30:
        return "Mora 1-30"
    if days_past_due <= 60:
        return "Mora 31-60"
    if days_past_due <= 90:
        return "Mora 61-90"
    return "Cartera castigada (>90)"


def ensure_directories() -> None:
    """Crea los directorios necesarios del proyecto si no existen."""
    for directory in (DATA_RAW_DIR, OUTPUT_DIR, REPORTS_DIR, DOCS_IMG_DIR, SQL_DIR):
        directory.mkdir(parents=True, exist_ok=True)
