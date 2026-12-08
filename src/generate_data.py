"""Generador reproducible de datos sintéticos de cartera de crédito.

Simula clientes, créditos originados en 18 cosechas mensuales y su desempeño
mensual (pagos, días de mora, altura de mora y saldo) para la entidad ficticia
Financiera Caribe Digital. Todos los datos son 100% sintéticos.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import (
    CITIES,
    CITY_WEIGHTS,
    DATA_RAW_DIR,
    EMPLOYMENT_TYPES,
    EMPLOYMENT_WEIGHTS,
    MAX_MOB,
    N_CLIENTS,
    N_COHORTS,
    N_LOANS,
    OBSERVATION_CUTOFF_YM,
    ORIGINATION_START_MONTH,
    ORIGINATION_START_YEAR,
    PRODUCT_CONFIG,
    SEED,
    classify_delinquency_bucket,
    ensure_directories,
)


def _add_months(year: int, month: int, offset: int) -> str:
    """Suma `offset` meses a (year, month) y retorna formato YYYY-MM."""
    total = (year * 12 + (month - 1)) + offset
    new_year = total // 12
    new_month = (total % 12) + 1
    return f"{new_year:04d}-{new_month:02d}"


def _months_between(ym_start: str, ym_end: str) -> int:
    """Calcula la cantidad de meses entre dos fechas YYYY-MM."""
    y1, m1 = map(int, ym_start.split("-"))
    y2, m2 = map(int, ym_end.split("-"))
    return (y2 - y1) * 12 + (m2 - m1)


def _monthly_rate_from_ea(rate_ea: float) -> float:
    """Convierte tasa efectiva anual (EA) a tasa efectiva mensual."""
    return (1.0 + rate_ea) ** (1.0 / 12.0) - 1.0


def _french_installment(principal: float, monthly_rate: float, term_months: int) -> float:
    """Calcula la cuota fija mensual bajo sistema francés."""
    if monthly_rate <= 0:
        return principal / term_months
    factor = (1.0 + monthly_rate) ** term_months
    return principal * (monthly_rate * factor) / (factor - 1.0)


def generate_clients(n_clients: int, rng: np.random.Generator) -> pd.DataFrame:
    """Genera la tabla sintética de clientes prestatarios."""
    client_ids = [f"CLI-{i:05d}" for i in range(1, n_clients + 1)]
    ages = rng.integers(21, 71, size=n_clients)
    cities = rng.choice(CITIES, size=n_clients, p=CITY_WEIGHTS)
    employment = rng.choice(EMPLOYMENT_TYPES, size=n_clients, p=EMPLOYMENT_WEIGHTS)

    # Ingreso mensual en COP según tipo de ocupación
    base_income_map = {
        "Empleado": 14.95,
        "Independiente": 14.80,
        "Comerciante": 14.65,
        "Pensionado": 14.85,
    }
    log_means = np.array([base_income_map[e] for e in employment])
    raw_income = np.exp(rng.normal(loc=log_means, scale=0.52))
    income_cop = np.clip(np.round(raw_income, -4), 1_300_000, 25_000_000).astype(int)

    # Relación deuda/ingreso (DTI) y score interno correlacionados de forma realista
    emp_dti_shift = np.where(
        np.isin(employment, ["Independiente", "Comerciante"]), 0.05, 0.0
    )
    age_dti_shift = np.where(ages < 28, 0.04, np.where(ages > 55, -0.03, 0.0))
    dti = rng.normal(loc=0.28, scale=0.10, size=n_clients) + emp_dti_shift + age_dti_shift
    debt_to_income_ratio = np.round(np.clip(dti, 0.08, 0.65), 3)

    # Score interno (300 a 900): mayor ingreso y menor DTI -> mejor score
    income_norm = (np.log(income_cop) - 14.0) / 1.5
    score_raw = (
        680
        + 55 * income_norm
        - 320 * (debt_to_income_ratio - 0.25)
        + np.where(ages < 26, -35, np.where(ages > 45, 25, 0))
        + rng.normal(0, 55, size=n_clients)
    )
    credit_score_interno = np.clip(np.round(score_raw), 300, 900).astype(int)

    return pd.DataFrame(
        {
            "client_id": client_ids,
            "age": ages,
            "city": cities,
            "income_cop": income_cop,
            "employment_type": employment,
            "credit_score_interno": credit_score_interno,
            "debt_to_income_ratio": debt_to_income_ratio,
        }
    )


def generate_loans(
    clients_df: pd.DataFrame,
    n_loans: int,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Genera los créditos originados a lo largo de 18 cosechas mensuales."""
    products = list(PRODUCT_CONFIG.keys())
    product_weights = [float(PRODUCT_CONFIG[p]["weight"]) for p in products]
    cohorts = [
        _add_months(ORIGINATION_START_YEAR, ORIGINATION_START_MONTH, i)
        for i in range(N_COHORTS)
    ]

    sampled_clients = rng.choice(clients_df["client_id"].values, size=n_loans, replace=True)
    sampled_products = rng.choice(products, size=n_loans, p=product_weights)
    sampled_cohorts = rng.choice(cohorts, size=n_loans)

    principals = np.zeros(n_loans, dtype=np.int64)
    rates_ea = np.zeros(n_loans, dtype=float)
    terms = np.zeros(n_loans, dtype=int)

    client_score_map = dict(
        zip(clients_df["client_id"], clients_df["credit_score_interno"])
    )

    for idx, (cid, prod) in enumerate(zip(sampled_clients, sampled_products)):
        cfg = PRODUCT_CONFIG[prod]
        min_p = int(cfg["min_principal"])  # type: ignore[arg-type]
        max_p = int(cfg["max_principal"])  # type: ignore[arg-type]
        ea_low, ea_high = cfg["ea_range"]  # type: ignore[misc]
        term_choices: list[int] = cfg["terms"]  # type: ignore[assignment]

        # Monto redondeado a múltiplos de 100.000 COP
        raw_p = rng.uniform(min_p, max_p)
        principals[idx] = int(round(raw_p / 100_000) * 100_000)

        # Tasa EA ligeramente ajustada por score interno del cliente
        score = client_score_map[cid]
        score_adj = np.clip((700 - score) / 1000.0, -0.02, 0.03)
        base_ea = rng.uniform(ea_low, ea_high) + score_adj
        rates_ea[idx] = round(float(np.clip(base_ea, ea_low, ea_high + 0.02)), 4)

        terms[idx] = int(rng.choice(term_choices))

    loan_ids = [f"CRD-{i:06d}" for i in range(1, n_loans + 1)]
    return pd.DataFrame(
        {
            "loan_id": loan_ids,
            "client_id": sampled_clients,
            "product_type": sampled_products,
            "principal_cop": principals,
            "interest_rate_ea": rates_ea,
            "term_months": terms,
            "origination_month": sampled_cohorts,
        }
    )


def _seasoning_multiplier(mob: int) -> float:
    """Curva de maduración (seasoning) de riesgo según meses en libro (MOB)."""
    if mob <= 1:
        return 0.55
    if mob <= 3:
        return 0.85
    if mob <= 8:
        return 1.25
    if mob <= 12:
        return 1.05
    return 0.90


def generate_monthly_payments(
    loans_df: pd.DataFrame,
    clients_df: pd.DataFrame,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Simula el desempeño mensual de cada crédito (pagos, mora y saldo)."""
    merged = loans_df.merge(
        clients_df[["client_id", "age", "credit_score_interno", "debt_to_income_ratio"]],
        on="client_id",
        how="left",
    )

    records: list[tuple[str, str, int, int, int, int, str, int]] = []

    for row in merged.itertuples(index=False):
        loan_id: str = row.loan_id
        product: str = row.product_type
        principal: float = float(row.principal_cop)
        rate_ea: float = float(row.interest_rate_ea)
        term: int = int(row.term_months)
        orig_ym: str = row.origination_month
        age: int = int(row.age)
        score: int = int(row.credit_score_interno)
        dti: float = float(row.debt_to_income_ratio)

        monthly_rate = _monthly_rate_from_ea(rate_ea)
        installment = _french_installment(principal, monthly_rate, term)

        # Riesgo base mensual del crédito según producto, perfil y cosecha
        prod_mult = float(PRODUCT_CONFIG[product]["risk_multiplier"])  # type: ignore[arg-type]
        dti_mult = 1.0 + max(0.0, (dti - 0.28) * 3.0)
        score_mult = 1.0 + max(-0.35, (650 - score) / 300.0)
        age_mult = 1.22 if age < 28 else (0.88 if age > 50 else 1.0)
        # Cosecha 2025-03 con deterioro de originación (campaña menos estricta)
        cohort_mult = 1.65 if orig_ym == "2025-03" else (1.20 if orig_ym == "2025-04" else 1.0)

        base_miss_prob = float(
            np.clip(0.022 * prod_mult * dti_mult * score_mult * age_mult * cohort_mult, 0.005, 0.16)
        )

        months_available = _months_between(orig_ym, OBSERVATION_CUTOFF_YM)
        n_obs = min(term, MAX_MOB, max(1, months_available))

        orig_y, orig_m = map(int, orig_ym.split("-"))
        balance = principal
        dpd = 0

        for mob in range(1, n_obs + 1):
            snap_ym = _add_months(orig_y, orig_m, mob)
            seas = _seasoning_multiplier(mob)
            p_miss = min(0.28, base_miss_prob * seas)

            # Transición de estado de mora (DPD)
            if dpd == 0:
                if rng.random() < p_miss:
                    dpd = int(rng.integers(5, 30))
                    paid = int(round(installment * rng.uniform(0.0, 0.35), -2))
                else:
                    dpd = 0
                    paid = int(round(installment, -2))
            elif dpd <= 30:
                u = rng.random()
                p_cure = max(0.22, 0.52 - 0.8 * base_miss_prob)
                p_roll = min(0.45, 0.22 + 1.1 * base_miss_prob)
                if u < p_cure:
                    dpd = 0
                    paid = int(round(installment * 1.5, -2))
                elif u < p_cure + (1.0 - p_cure - p_roll):
                    dpd = int(rng.integers(10, 30))
                    paid = int(round(installment * rng.uniform(0.4, 0.85), -2))
                else:
                    dpd = int(dpd + rng.integers(25, 32))
                    paid = 0
            elif dpd <= 60:
                u = rng.random()
                if u < 0.16:
                    dpd = 0
                    paid = int(round(installment * 2.0, -2))
                elif u < 0.36:
                    dpd = int(rng.integers(32, 58))
                    paid = int(round(installment * rng.uniform(0.3, 0.6), -2))
                else:
                    dpd = int(dpd + rng.integers(28, 32))
                    paid = 0
            elif dpd <= 90:
                u = rng.random()
                if u < 0.08:
                    dpd = 0
                    paid = int(round(installment * 2.2, -2))
                elif u < 0.22:
                    dpd = int(rng.integers(62, 88))
                    paid = int(round(installment * 0.3, -2))
                else:
                    dpd = int(dpd + rng.integers(28, 32))
                    paid = 0
            else:
                # Cartera castigada (>90 días): alta persistencia
                if rng.random() < 0.05:
                    dpd = int(rng.integers(61, 88))
                    paid = int(round(installment * 0.5, -2))
                else:
                    dpd = min(180, dpd + 30)
                    paid = 0

            # Actualización simplificada del saldo pendiente
            interest_due = balance * monthly_rate
            principal_paid = max(0.0, paid - interest_due)
            balance = max(0.0, balance - principal_paid)
            if dpd > 0 and paid == 0:
                # Capitalización parcial de intereses vencidos para reflejar saldo en riesgo
                balance = balance + interest_due * 0.5

            bucket = classify_delinquency_bucket(dpd)
            records.append(
                (
                    loan_id,
                    snap_ym,
                    mob,
                    int(round(installment, -2)),
                    paid,
                    dpd,
                    bucket,
                    int(round(balance, -2)),
                )
            )

            if balance <= 0:
                break

    return pd.DataFrame(
        records,
        columns=[
            "loan_id",
            "snapshot_month",
            "months_on_book",
            "installment_cop",
            "paid_cop",
            "days_past_due",
            "delinquency_bucket",
            "balance_cop",
        ],
    )


def generate_all_datasets(output_dir: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Genera y guarda los tres CSV crudos sintéticos en `data/raw/`."""
    ensure_directories()
    target_dir = output_dir or DATA_RAW_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(SEED)
    clients_df = generate_clients(N_CLIENTS, rng)
    loans_df = generate_loans(clients_df, N_LOANS, rng)
    payments_df = generate_monthly_payments(loans_df, clients_df, rng)

    clients_df.to_csv(target_dir / "clientes.csv", index=False)
    loans_df.to_csv(target_dir / "creditos.csv", index=False)
    payments_df.to_csv(target_dir / "pagos_mensuales.csv", index=False)

    return clients_df, loans_df, payments_df


if __name__ == "__main__":
    c_df, l_df, p_df = generate_all_datasets()
    print(
        f"Datos sintéticos generados: {len(c_df):,} clientes, "
        f"{len(l_df):,} créditos, {len(p_df):,} registros mensuales."
    )
