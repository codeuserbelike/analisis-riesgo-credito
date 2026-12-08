-- ============================================================================
-- Consultas analíticas de Riesgo de Crédito, Morosidad y Cosechas
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1) Tasa de morosidad >30 días (PAR30) y >90 días (PAR90) por producto y ciudad
--    Se toma el último snapshot disponible de cada crédito (cartera activa).
-- ----------------------------------------------------------------------------
WITH ultimo_snapshot AS (
    SELECT
        d.loan_id,
        d.balance_cop,
        d.days_past_due,
        ROW_NUMBER() OVER (
            PARTITION BY d.loan_id
            ORDER BY d.months_on_book DESC
        ) AS rn
    FROM fact_desempeno_mensual d
),
cartera_actual AS (
    SELECT
        u.loan_id,
        c.product_type,
        cl.city,
        u.balance_cop,
        u.days_past_due
    FROM ultimo_snapshot u
    JOIN fact_creditos c ON u.loan_id = c.loan_id
    JOIN dim_clientes cl ON c.client_id = cl.client_id
    WHERE u.rn = 1
      AND u.balance_cop > 0
)
SELECT
    product_type,
    city,
    COUNT(*) AS creditos_activos,
    SUM(balance_cop) AS saldo_total_cop,
    ROUND(100.0 * SUM(CASE WHEN days_past_due > 30 THEN balance_cop ELSE 0 END)
          / NULLIF(SUM(balance_cop), 0), 2) AS par30_pct,
    ROUND(100.0 * SUM(CASE WHEN days_past_due > 90 THEN balance_cop ELSE 0 END)
          / NULLIF(SUM(balance_cop), 0), 2) AS par90_pct
FROM cartera_actual
GROUP BY product_type, city
ORDER BY product_type, par30_pct DESC;


-- ----------------------------------------------------------------------------
-- 2) Análisis de Cosechas (Vintage Analysis):
--    Tasa de mora 30+ por mes de originación y meses en libro (MOB).
-- ----------------------------------------------------------------------------
WITH base_cosechas AS (
    SELECT
        c.origination_month,
        d.months_on_book,
        d.balance_cop,
        CASE WHEN d.days_past_due > 30 THEN d.balance_cop ELSE 0 END AS saldo_mora_30
    FROM fact_desempeno_mensual d
    JOIN fact_creditos c ON d.loan_id = c.loan_id
)
SELECT
    origination_month,
    months_on_book,
    COUNT(*) AS creditos_observados,
    SUM(balance_cop) AS saldo_total_cop,
    ROUND(100.0 * SUM(saldo_mora_30) / NULLIF(SUM(balance_cop), 0), 2) AS par30_vintage_pct
FROM base_cosechas
GROUP BY origination_month, months_on_book
ORDER BY origination_month, months_on_book;


-- ----------------------------------------------------------------------------
-- 3) Distribución de cartera por altura de mora (buckets) y saldo en riesgo
-- ----------------------------------------------------------------------------
WITH ultimo_corte AS (
    SELECT
        loan_id,
        delinquency_bucket,
        balance_cop,
        ROW_NUMBER() OVER (
            PARTITION BY loan_id
            ORDER BY months_on_book DESC
        ) AS rn
    FROM fact_desempeno_mensual
),
cartera_vigente AS (
    SELECT delinquency_bucket, balance_cop
    FROM ultimo_corte
    WHERE rn = 1 AND balance_cop > 0
)
SELECT
    delinquency_bucket,
    COUNT(*) AS n_creditos,
    SUM(balance_cop) AS saldo_cop,
    ROUND(100.0 * SUM(balance_cop) / SUM(SUM(balance_cop)) OVER (), 2) AS participacion_saldo_pct
FROM cartera_vigente
GROUP BY delinquency_bucket
ORDER BY saldo_cop DESC;


-- ----------------------------------------------------------------------------
-- 4) Matriz de transición (Roll Rates) de un mes al siguiente usando LAG()
--    Mide la probabilidad de pasar del bucket(t-1) al bucket(t).
-- ----------------------------------------------------------------------------
WITH transiciones AS (
    SELECT
        loan_id,
        months_on_book,
        LAG(delinquency_bucket) OVER (
            PARTITION BY loan_id
            ORDER BY months_on_book
        ) AS bucket_anterior,
        delinquency_bucket AS bucket_actual
    FROM fact_desempeno_mensual
),
conteos AS (
    SELECT
        bucket_anterior,
        bucket_actual,
        COUNT(*) AS n_transiciones
    FROM transiciones
    WHERE bucket_anterior IS NOT NULL
    GROUP BY bucket_anterior, bucket_actual
)
SELECT
    bucket_anterior,
    bucket_actual,
    n_transiciones,
    ROUND(100.0 * n_transiciones
          / SUM(n_transiciones) OVER (PARTITION BY bucket_anterior), 2) AS tasa_transicion_pct
FROM conteos
ORDER BY bucket_anterior, bucket_actual;


-- ----------------------------------------------------------------------------
-- 5) Perfil de riesgo por rango de Debt-to-Income (DTI) e ingresos
-- ----------------------------------------------------------------------------
WITH ultimo_corte AS (
    SELECT
        loan_id,
        balance_cop,
        days_past_due,
        ROW_NUMBER() OVER (
            PARTITION BY loan_id
            ORDER BY months_on_book DESC
        ) AS rn
    FROM fact_desempeno_mensual
),
segmentos AS (
    SELECT
        CASE
            WHEN cl.debt_to_income_ratio < 0.25 THEN '1. DTI Bajo (<25%)'
            WHEN cl.debt_to_income_ratio < 0.40 THEN '2. DTI Medio (25%-40%)'
            ELSE '3. DTI Alto (>=40%)'
        END AS rango_dti,
        CASE
            WHEN cl.income_cop < 2500000 THEN '1. Bajo (<2.5M COP)'
            WHEN cl.income_cop < 6000000 THEN '2. Medio (2.5M-6M COP)'
            ELSE '3. Alto (>=6M COP)'
        END AS rango_ingreso,
        u.balance_cop,
        u.days_past_due
    FROM ultimo_corte u
    JOIN fact_creditos c ON u.loan_id = c.loan_id
    JOIN dim_clientes cl ON c.client_id = cl.client_id
    WHERE u.rn = 1 AND u.balance_cop > 0
)
SELECT
    rango_dti,
    rango_ingreso,
    COUNT(*) AS n_creditos,
    SUM(balance_cop) AS saldo_cop,
    ROUND(100.0 * SUM(CASE WHEN days_past_due > 30 THEN balance_cop ELSE 0 END)
          / NULLIF(SUM(balance_cop), 0), 2) AS par30_pct
FROM segmentos
GROUP BY rango_dti, rango_ingreso
ORDER BY rango_dti, rango_ingreso;
