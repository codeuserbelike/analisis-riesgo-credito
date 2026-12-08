-- ============================================================================
-- Esquema estrella simplificado para Análisis de Riesgo de Crédito
-- Compatible con PostgreSQL y adaptable a SQLite
-- Entidad ficticia: Financiera Caribe Digital (datos 100% sintéticos)
-- ============================================================================

CREATE TABLE IF NOT EXISTS dim_clientes (
    client_id            VARCHAR(16) PRIMARY KEY,
    age                  INTEGER NOT NULL CHECK (age BETWEEN 18 AND 100),
    city                 VARCHAR(60) NOT NULL,
    income_cop           BIGINT NOT NULL CHECK (income_cop > 0),
    employment_type      VARCHAR(40) NOT NULL,
    credit_score_interno INTEGER NOT NULL CHECK (credit_score_interno BETWEEN 300 AND 900),
    debt_to_income_ratio NUMERIC(5, 3) NOT NULL CHECK (debt_to_income_ratio BETWEEN 0 AND 1)
);

CREATE TABLE IF NOT EXISTS dim_productos (
    product_id           INTEGER PRIMARY KEY,
    product_type         VARCHAR(50) NOT NULL UNIQUE,
    lgd_estimada         NUMERIC(4, 2) NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_creditos (
    loan_id              VARCHAR(16) PRIMARY KEY,
    client_id            VARCHAR(16) NOT NULL REFERENCES dim_clientes(client_id),
    product_id           INTEGER NOT NULL REFERENCES dim_productos(product_id),
    product_type         VARCHAR(50) NOT NULL,
    principal_cop        BIGINT NOT NULL CHECK (principal_cop > 0),
    interest_rate_ea     NUMERIC(6, 4) NOT NULL,
    term_months          INTEGER NOT NULL CHECK (term_months > 0),
    origination_month    CHAR(7) NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_desempeno_mensual (
    loan_id              VARCHAR(16) NOT NULL REFERENCES fact_creditos(loan_id),
    snapshot_month       CHAR(7) NOT NULL,
    months_on_book       INTEGER NOT NULL CHECK (months_on_book >= 1),
    installment_cop      BIGINT NOT NULL,
    paid_cop             BIGINT NOT NULL,
    days_past_due        INTEGER NOT NULL CHECK (days_past_due >= 0),
    delinquency_bucket   VARCHAR(40) NOT NULL,
    balance_cop          BIGINT NOT NULL CHECK (balance_cop >= 0),
    PRIMARY KEY (loan_id, snapshot_month)
);

CREATE INDEX IF NOT EXISTS idx_creditos_origination ON fact_creditos(origination_month);
CREATE INDEX IF NOT EXISTS idx_creditos_product ON fact_creditos(product_type);
CREATE INDEX IF NOT EXISTS idx_desempeno_mob ON fact_desempeno_mensual(months_on_book);
CREATE INDEX IF NOT EXISTS idx_desempeno_bucket ON fact_desempeno_mensual(delinquency_bucket);
