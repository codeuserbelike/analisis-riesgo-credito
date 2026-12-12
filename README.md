# Análisis de Riesgo de Crédito, Morosidad y Cosechas

[![CI](https://github.com/codeuserbelike/analisis-riesgo-credito/actions/workflows/ci.yml/badge.svg)](https://github.com/codeuserbelike/analisis-riesgo-credito/actions/workflows/ci.yml)

Proyecto integral de analítica de riesgo crediticio construido sobre una cartera **100% sintética** de la entidad ficticia **Financiera Caribe Digital** (*8,000 créditos, 6,000 clientes y 126,530 registros mensuales de desempeño*).

> [!NOTE]
> **Aviso sobre los datos:** Todos los clientes, créditos, tasas y métricas de este repositorio son **100% sintéticos**, generados de forma reproducible (`SEED = 42`) con fines exclusivamente educativos y de portafolio. No representan datos ni marcas de ninguna entidad financiera real.

---

## Problema de Negocio

En una entidad de crédito, crecer en colocación sin monitorear la calidad de la cartera compromete la rentabilidad. Un analista de riesgo necesita responder cuatro preguntas clave:

1. **¿Dónde está concentrada la morosidad?** (por producto, ciudad, nivel de endeudamiento y score).
2. **¿Cómo evolucionan las cosechas de originación?** (*Vintage Analysis*): ¿las colocaciones recientes se están deteriorando más rápido que las históricas?
3. **¿Qué tan rápido empeoran los clientes en mora?** (*Roll Rates*): ¿qué porcentaje pasa de mora temprana (`1-30 días`) a mora severa (`>90 días`)?
4. **¿Cuál es la pérdida esperada aproximada?** para dimensionar provisiones.

### Conceptos Clave Explicados de Forma Simple

- **PAR30 / PAR90 (*Portfolio at Risk >30 / >90 días*):** Porcentaje del saldo total de cartera cuyo titular tiene más de 30 (o 90) días de atraso.
- **Análisis de Cosechas (*Vintage Analysis*):** Agrupa los créditos según su mes de desembolso (`origination_month`) y compara su mora a la misma edad en meses (*Months on Book*, `MOB`).
- **Matriz de Transición (*Roll Rates*):** Probabilidad de que un crédito pase de un estado de mora en el mes `t-1` a otro estado en el mes `t` (ej. `Mora 1-30` → `Mora 31-60`).
- **Pérdida Esperada (`EL = PD × LGD × EAD`):** Estimación simplificada de pérdida potencial donde `PD` es la probabilidad de incumplimiento por bucket, `LGD` la severidad de pérdida por producto y `EAD` el saldo expuesto.

---

## Arquitectura del Pipeline

```mermaid
flowchart LR
    A["generate_data.py<br/>(6k clientes, 8k créditos)"] --> B["data/raw/*.csv"]
    B --> C["etl.py<br/>(Limpieza + Integridad)"]
    C --> D["SQLite / PostgreSQL<br/>(Esquema Estrella)"]
    D --> E["sql/analisis_riesgo.sql<br/>(CTEs + Window Functions)"]
    D --> F["analysis.py<br/>(KPIs, Cosechas, Roll Rates)"]
    F --> G["reports/resumen_riesgo.json"]
    F --> H["charts.py<br/>(4 PNGs en docs/img/)"]
    F --> I["report.py<br/>(Excel Automatizado)"]
```

---

## Stack Tecnológico

- **Lenguaje:** Python 3.14 (`pandas`, `numpy`, `matplotlib`, `openpyxl`, `streamlit`)
- **Base de datos y SQL:** SQLite (`sqlite3`) por defecto y soporte opcional para PostgreSQL (`SQLAlchemy` + `DATABASE_URL`), con consultas analíticas basadas en **CTEs** y **Window Functions** (`ROW_NUMBER()`, `LAG()`, `SUM() OVER`).
- **Exploración y Pruebas:** Jupyter Notebook (`nbformat`) y `pytest`.

---

## Cómo Ejecutar el Proyecto

```powershell
# 1. Crear y activar entorno virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Ejecutar pipeline completo (datos -> ETL -> análisis -> gráficos -> Excel)
python main.py

# 4. Ejecutar pruebas unitarias
pytest -v
```

*(Opcional)* Para persistir en PostgreSQL en lugar de SQLite, define la variable de entorno `DATABASE_URL` antes de ejecutar `python main.py`.

---

## Dashboard interactivo (Streamlit)

El repositorio incluye un tablero interactivo en `app/dashboard.py` listo para ejecutarse inmediatamente después de clonar (si `output/riesgo_credito.db` aún no existe, genera la cartera sintética reproducible en memoria automáticamente):

```powershell
streamlit run app/dashboard.py
```

**Qué puedes explorar en el dashboard:**
- **Filtros dinámicos en barra lateral:** selección múltiple de productos (`Consumo`, `Libre Inversión`, `Microcrédito`, `Vehículo`), ciudades y umbral máximo de endeudamiento (`DTI`).
- **Simulación *What-If* de Pérdida Esperada (`EL = PD × LGD × EAD`):** control deslizante de sensibilidad sobre la severidad de pérdida (`LGD`, de `0.50x` a `1.50x`) con impacto inmediato en las tarjetas KPI frente al escenario base.
- **Tres pestañas analíticas:**
  1. **Mora por Producto y Ciudad:** barras comparativas de `PAR30`/`PAR90`, distribución de saldo y tablas resumen.
  2. **Análisis de Cosechas (*Vintage*):** selector interactivo de cosechas de originación (`YYYY-MM`), curvas de `PAR30` por `MOB` y tabla con mapa de calor.
  3. **Matriz de Transición (*Roll Rates*) y DTI:** mapa de calor de probabilidades mensuales de transición, perfil de riesgo `DTI × Score interno` y top segmentos críticos.

---

## Hallazgos Clave y KPIs de Cartera

| Indicador | Valor |
| :--- | :---: |
| **Créditos activos** | 7,272 |
| **Saldo total de cartera** | \$119,752,089,600 COP |
| **PAR30 (>30 días)** | **10.33%** (\$12,371.6M COP) |
| **PAR90 (>90 días)** | **8.33%** (\$9,975.9M COP) |
| **Pérdida Esperada Estimada (EL)** | \$6,925,849,039 COP (**5.78%** del saldo) |
| **Tasa EA promedio** | 23.52% |
| **Cosecha con mayor deterioro (MOB 12)** | `2025-03` (**12.04%** PAR30) |

### 1. Morosidad por Producto y Distribución de Saldo

- **Microcrédito** presenta el mayor riesgo relativo (**42.09% PAR30** y **37.15% PAR90**), aunque solo representa **3.04%** del saldo total.
- **Vehículo** concentra el **44.44%** del saldo de cartera con la menor morosidad (**7.50% PAR30**), reflejando el efecto mitigante de la garantía prendaria.

![Morosidad y saldo por producto](docs/img/01_mora_por_producto.png)

### 2. Análisis de Cosechas (*Vintage Analysis*)

Las curvas muestran la maduración natural de la mora entre `MOB 1` y `MOB 18`. La cosecha **`2025-03`** destaca por encima del promedio trimestral (alcanzando **12.04% PAR30** en `MOB 12`), simulando el impacto de relajar políticas de originación en una campaña puntual.

![Curvas de cosechas](docs/img/02_analisis_cosechas.png)

### 3. Matriz de Transición (*Roll Rates*)

- En `Mora 1-30`, el **50.72%** de los créditos se normalizan (`Al día`), mientras que el **25.04%** rueda a `Mora 31-60`.
- Una vez el cliente cae en `Mora 31-60`, el **63.75%** avanza a `Mora 61-90` y desde allí el **75.87%** pasa a `Cartera castigada (>90)`. Esto demuestra que la **cobranza preventiva en mora temprana (1–30 días)** es la palanca de mayor retorno.

![Matriz de transición](docs/img/03_matriz_transicion.png)

### 4. Riesgo por Endeudamiento (DTI) y Score Interno

La combinación de alto endeudamiento (`DTI >= 40%`) y `Score < 550` dispara el `PAR30` de forma no lineal frente a clientes con `DTI < 25%` y `Score >= 700`.

![Riesgo por DTI y Score](docs/img/04_riesgo_dti_score.png)

---

## Estructura del Proyecto

```text
analisis-riesgo-credito/
├── main.py                              # Punto de entrada único del pipeline
├── requirements.txt                     # Dependencias con versiones fijadas
├── README.md                            # Documentación principal
├── GUIA_APRENDIZAJE.md                  # Guía de estudio y preguntas de entrevista
├── app/
│   └── dashboard.py                     # Dashboard interactivo en Streamlit (KPIs, cosechas, roll rates, estrés LGD)
├── docs/img/                            # Gráficos PNG generados (versionados)
├── notebooks/
│   └── 01_exploracion_riesgo_credito.ipynb  # Notebook exploratorio ejecutado
├── reports/
│   └── resumen_riesgo.json              # KPIs y métricas exportadas
├── sql/
│   ├── schema.sql                       # DDL del modelo estrella
│   └── analisis_riesgo.sql              # 5 consultas analíticas con CTEs y Window Functions
├── src/
│   ├── config.py                        # Rutas, semilla y parámetros de negocio
│   ├── generate_data.py                 # Generador de datos sintéticos
│   ├── etl.py                           # Limpieza, validación referencial y carga SQL
│   ├── analysis.py                      # Cálculo de KPIs, cosechas, roll rates y EL
│   ├── charts.py                        # Generación de 4 gráficos en alta resolución
│   └── report.py                        # Reporte ejecutivo automatizado en Excel
└── tests/
    └── test_riesgo.py                   # Pruebas unitarias con pytest
```

---

## Próximos Pasos

- Implementar un modelo predictivo de probabilidad de incumplimiento (`PD` a 12 meses) con regresión logística o *Gradient Boosting* sobre variables de originación.
- Incorporar pruebas de estrés macroeconómico (impacto en `PAR30` y `EL` ante incrementos de tasas o desempleo).
- Desplegar el dashboard de Streamlit en Streamlit Community Cloud o conectar el esquema SQL a **Power BI** para seguimiento mensual automatizado.

