# Guía de Aprendizaje y Preparación de Entrevista — `analisis-riesgo-credito`

Esta guía está pensada para que domines cada archivo, cada concepto de riesgo bancario y cada consulta SQL de este proyecto, de modo que puedas explicarlo con seguridad en una entrevista técnica o de negocio (por ejemplo, para prácticas en **Bancolombia** o roles de **Analista de Datos**).

---

## 1. Recorrido Archivo por Archivo

| Archivo | Qué hace y por qué existe |
| :--- | :--- |
| `src/config.py` | Centraliza rutas, semilla aleatoria (`SEED = 42`), parámetros de los 4 productos (`Consumo`, `Libre Inversión`, `Microcrédito`, `Vehículo`), buckets de mora y la función `classify_delinquency_bucket()`. |
| `src/generate_data.py` | Genera 3 tablas sintéticas reproducibles: `clientes` (6,000), `creditos` (8,000 en 18 cosechas de `2024-01` a `2025-06`) y `pagos_mensuales` (126,530 snapshots). Simula una cadena de Markov para la mora, curva de maduración (*seasoning*) y una cosecha atípica (`2025-03`). |
| `src/etl.py` | Lee los CSV crudos, elimina duplicados, valida rangos (edad, ingreso, score, DTI) y verifica integridad referencial antes de cargar el modelo estrella en SQLite (`output/riesgo_credito.db`) o PostgreSQL (`DATABASE_URL`). |
| `sql/schema.sql` | Define el DDL de las 4 tablas del modelo estrella: `dim_clientes`, `dim_productos`, `fact_creditos` y `fact_desempeno_mensual`, con llaves primarias, foráneas e índices. |
| `sql/analisis_riesgo.sql` | Contiene 5 consultas analíticas reales usando CTEs (`WITH`) y *Window Functions* (`ROW_NUMBER()`, `LAG()`, `SUM() OVER`). |
| `src/analysis.py` | Calcula KPIs globales, resumen por producto, distribución por bucket, tabla pivote de cosechas, matriz de *roll rates*, riesgo por `DTI × Score` y pérdida esperada (`EL`), exportando `reports/resumen_riesgo.json`. |
| `src/charts.py` | Genera los 4 gráficos PNG en `docs/img/` con `matplotlib`. |
| `src/report.py` | Construye el libro Excel `output/reporte_riesgo_credito.xlsx` con 5 hojas, formatos de moneda COP / porcentaje y escalas de color condicionales. |
| `notebooks/01_exploracion_riesgo_credito.ipynb` | Notebook en español ya ejecutado con tablas, gráficos y conclusiones de negocio. |
| `tests/test_riesgo.py` | 5 pruebas unitarias con `pytest` (buckets, esquema, cosechas, suma de filas al 100% en roll rates y generación del Excel). |
| `main.py` | Orquestador único: ejecuta `generate -> etl -> analysis -> charts -> report`. |

---

## 2. Glosario Bancario y SQL que Debes Dominar

### Conceptos de Riesgo de Crédito
- **PAR30 y PAR90 (*Portfolio at Risk*):** No se mide por número de créditos sino por **saldo expuesto**. Si un cliente debe \$50M COP y tiene 35 días de mora, todo su saldo entra al numerador de `PAR30`. En nuestro proyecto: `PAR30 = 10.33%` y `PAR90 = 8.33%`.
- **Análisis de Cosechas (*Vintage Analysis*) y `MOB`:** Comparar la mora total mes a mes engaña si la cartera está creciendo rápido (porque los créditos nuevos aún no han madurado). Al alinear por `MOB` (*Months on Book*, meses desde el desembolso), comparamos manzanas con manzanas. Así detectamos que la cosecha **`2025-03`** tiene **12.04% PAR30** en `MOB 12`.
- **Roll Rates (Matriz de Transición):** Mide el flujo entre alturas de mora de `t-1` a `t`. En nuestros datos, `Mora 1-30` tiene una tasa de cura del **50.72%**, pero si pasa a `Mora 31-60`, el **63.75%** rueda a `Mora 61-90`.
- **Pérdida Esperada (`EL = PD × LGD × EAD`):**
  - `PD` (*Probability of Default*): probabilidad de incumplimiento (aquí asignada por bucket de mora).
  - `LGD` (*Loss Given Default*): porcentaje que se pierde si el cliente incumple (ej. **35%** en `Vehículo` porque hay prenda; **75%** en `Microcrédito` porque no hay garantía real).
  - `EAD` (*Exposure at Default*): saldo pendiente al momento del corte (`balance_cop`).
- **DTI (*Debt-to-Income Ratio*):** Porcentaje del ingreso mensual comprometido en cuotas. Un `DTI >= 40%` reduce el margen ante imprevistos y eleva la morosidad.

### Window Functions en `sql/analisis_riesgo.sql`
- **`ROW_NUMBER() OVER (PARTITION BY loan_id ORDER BY months_on_book DESC)`:** Obtiene el último snapshot disponible de cada crédito sin perder columnas ni hacer subconsultas pesadas.
- **`LAG(delinquency_bucket) OVER (PARTITION BY loan_id ORDER BY months_on_book)`:** Trae el bucket del mes inmediatamente anterior para construir la matriz de transición en SQL puro.
- **`SUM(n_transiciones) OVER (PARTITION BY bucket_anterior)`:** Calcula el total de salidas de cada bucket para dividir y obtener porcentajes que suman 100% por fila.

---

## 3. Preguntas Probables en Entrevista (con Respuestas Listas)

1. **¿Por qué usaste datos sintéticos y qué cuidados tuviste al simularlos?**
   > "Por confidencialidad bancaria no se deben usar datos reales. Diseñé un generador reproducible (`SEED = 42`) en `src/generate_data.py` que modela correlaciones reales: mayor riesgo en `Microcrédito` y menor en `Vehículo`, curva de maduración por `MOB`, transiciones de mora tipo Markov y una cosecha (`2025-03`) con deterioro intencional para validar que el análisis de cosechas la detecte."

2. **¿Por qué medir `PAR30` sobre saldo y no sobre cantidad de créditos?**
   > "Porque el impacto financiero depende del dinero expuesto. En nuestro análisis, `Microcrédito` tiene un `PAR30` del 42.09%, pero solo pesa el 3.04% del saldo (\$3,642M COP); en cambio `Consumo` tiene `PAR30` de 12.87% sobre el 21.06% del saldo (\$25,215M COP), generando \$2,110M COP de pérdida esperada, casi el doble que Microcrédito."

3. **¿Para qué sirve el análisis de cosechas si ya tienes el `PAR30` global?**
   > "El `PAR30` global mezcla créditos nuevos con antiguos. Si el banco crece agresivamente, el `PAR30` global baja temporalmente y oculta problemas de originación. El análisis por cosecha y `MOB` aísla el efecto del crecimiento y muestra si una cohorte reciente (como `2025-03` con 12.04% en `MOB 12`) viene peor que las anteriores."

4. **¿Qué decisión de negocio tomarías viendo la matriz de transición (*Roll Rates*)?**
   > "Priorizaría la gestión preventiva en `Mora 1-30`. Hoy el 50.72% de esos créditos se normalizan, pero cuando cruzan a `Mora 31-60`, el 63.75% rueda hacia `61-90` y de ahí el 75.87% termina en cartera castigada (`>90`). Recordatorios tempranos y acuerdos de pago antes del día 30 tienen el mayor impacto en contener pérdidas."

5. **¿Cómo calculaste la pérdida esperada (`EL`) y qué limitaciones tiene esta versión?**
   > "Usé la fórmula estándar `EL = PD × LGD × EAD` usando el saldo vigente como `EAD`, una `LGD` por producto (de 35% en Vehículo a 75% en Microcrédito) y una `PD` simplificada por bucket de mora. Su limitación es que la `PD` es un supuesto por bucket y no un modelo estadístico calibrado por cliente; el siguiente paso sería entrenar una regresión logística o XGBoost para estimar `PD` individual."

6. **¿Cómo garantizaste la calidad e integridad de los datos en el ETL?**
   > "En `src/etl.py` elimino duplicados por llave primaria, valido rangos de negocio (edad, ingresos positivos, score 300–900, DTI 0–1) y filtro cualquier registro huérfano antes de insertar en SQLite con `PRAGMA foreign_keys = ON`."

7. **¿Por qué usaste `LAG()` en SQL en lugar de hacerlo solo en pandas?**
   > "Quise demostrar que puedo resolver análisis secuenciales directamente en la base de datos. En entornos productivos con millones de registros, calcular `LAG()` en PostgreSQL o BigQuery evita traer toda la tabla a memoria en Python."

8. **¿Qué automatizaste para el usuario de negocio que no programa?**
   > "En `src/report.py` generé un reporte Excel (`reporte_riesgo_credito.xlsx`) con 5 pestañas listas para comité de crédito, formatos en COP y porcentajes, y reglas de formato condicional para resaltar en rojo los segmentos y cosechas críticas."

9. **¿Cómo probaste que tus cálculos no tienen errores silenciosos?**
   > "Escribí 5 pruebas unitarias en `tests/test_riesgo.py` con `pytest`: valido los límites de los buckets, los rangos de los datos generados, un caso controlado de cosechas, que todas las filas de la matriz de transición sumen 100% y que el reporte Excel se genere con sus 5 hojas."
