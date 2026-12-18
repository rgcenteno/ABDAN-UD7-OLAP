# UD7 · 13. Monitorización del rendimiento y del almacenamiento

## 1. Introducción

El criterio g) del RA7 pide **monitorizar activamente** el rendimiento de las operaciones y el **espacio de almacenamiento ocupado**, con las herramientas del proveedor, para **detectar problemas potenciales** antes de que los noten los usuarios o la factura. En un sistema OLAP sin servidor, rendimiento y coste van unidos: una consulta que escanea más de lo necesario es a la vez lenta y cara.

Este documento recoge, para cada componente, qué vigilar, dónde consultarlo y cómo convertirlo en una alarma. La supervisión de los trabajos ETL se trató en el documento 6.

### Objetivos

- Identificar los indicadores de rendimiento, consumo y espacio de cada servicio.
- Consultar las métricas de Redshift Serverless y sus vistas del sistema.
- Limitar el consumo de RPU con límites de uso y de consulta.
- Supervisar las consultas de Athena y el espacio ocupado en el lago.
- Configurar alarmas que avisen de los problemas potenciales.

---

## 2. Qué vigilar

| Componente | Rendimiento | Consumo y coste | Espacio |
| --- | --- | --- | --- |
| Redshift Serverless | Duración y cola de las consultas | RPU asignadas y RPU-segundos | Almacenamiento gestionado e instantáneas |
| Athena | Tiempo de ejecución, de cola y de planificación | Datos escaneados | Resultados en S3 |
| Lago (S3 + Iceberg) | Número y tamaño de ficheros por partición | Peticiones a S3 | Tamaño por *bucket*, zona y clase |
| Glue | Duración de los trabajos (documento 6) | DPU-hora | Registros en CloudWatch |

---

## 3. Redshift Serverless

### 3.1. Panel de la consola

**Redshift sin servidor → Panel** (*Serverless dashboard*) muestra, para cada grupo de trabajo, las **consultas** en ejecución, en cola y completadas, la **capacidad** utilizada (RPU) y los **RPU-segundos** consumidos por periodo, y el **almacenamiento** usado. Desde **Supervisión de consultas y bases de datos** (*Query and database monitoring*) se accede al detalle de cada consulta: texto, duración, plan y fases.

### 3.2. Métricas de CloudWatch

Redshift Serverless publica sus métricas en el espacio de nombres **`AWS/Redshift-Serverless`**. Las de cómputo llevan la dimensión `Workgroup`; las de datos, `Namespace`:

| Métrica | Unidad | Indica | Dimensión |
| --- | --- | --- | --- |
| `QueryDuration` | Microsegundos | Tiempo medio de las consultas (por rango de latencia) | Workgroup |
| `QueriesRunning`, `QueriesQueued` | Consultas | Consultas en ejecución y en cola | Workgroup |
| `QueriesSucceeded`, `QueriesFailed` | Consultas | Consultas correctas y fallidas en los últimos 5 minutos | Workgroup |
| `ComputeCapacity` | RPU | Capacidad media asignada en los últimos 30 minutos | Workgroup |
| `ComputeSeconds` | RPU-segundos | Consumo acumulado en los últimos 30 minutos (lo que se factura) | Workgroup |
| `DataStorage` | MB | Almacenamiento gestionado ocupado | Namespace |
| `SnapshotStorage` | MB | Almacenamiento de las instantáneas | — |
| `TotalTableCount` | Tablas | Tablas de usuario | Namespace |

Algunas interpretaciones útiles:

- **`ComputeCapacity` siempre en el máximo** y consultas en cola: la capacidad máxima se queda corta para la carga.
- **`ComputeSeconds` creciendo de un día para otro** sin más usuarios: alguna consulta o proceso nuevo consume más de lo previsto.
- **`DataStorage` creciendo más de lo que crecen las ventas**: la retención no se aplica (documento 9) o se acumulan tablas temporales.

### 3.3. Vistas del sistema

Las vistas `SYS_*` permiten analizar con SQL las consultas y el consumo:

```sql
-- Las 10 consultas más lentas de las últimas 24 horas
SELECT query_id, user_id, status,
       round(elapsed_time / 1000000.0, 1) AS segundos,
       round(queue_time   / 1000000.0, 1) AS cola_s,
       left(query_text, 80)              AS consulta
FROM sys_query_history
WHERE start_time > dateadd(hour, -24, getdate())
ORDER BY elapsed_time DESC
LIMIT 10;

-- Consumo de cómputo por hora (RPU-segundos y capacidad)
SELECT date_trunc('hour', start_time) AS hora,
       sum(compute_seconds)           AS rpu_segundos,
       max(compute_capacity)          AS rpu_max
FROM sys_serverless_usage
GROUP BY 1
ORDER BY 1 DESC
LIMIT 24;

-- Espacio por tabla (bloques de 1 MB) y estado de ordenación
SELECT "schema", "table", size AS mb, tbl_rows, unsorted
FROM svv_table_info
ORDER BY size DESC;
```

### 3.4. Límites de uso

Un **límite de uso** fija un máximo de **RPU-hora** por día, semana o mes para un grupo de trabajo, y una acción al alcanzarlo:

| Acción | Efecto |
| --- | --- |
| Registrar en una tabla del sistema (`log`) | Anota el exceso en `SYS_QUERY_HISTORY` (columna `usage_limit`) |
| Alertar (`emit-metric`) | Envía una notificación a un tema de SNS |
| Desactivar las consultas de usuario (`deactivate`) | Deja de aceptar consultas hasta el siguiente periodo. Es la única acción que detiene el gasto |

Para la unidad se establecen dos límites: un aviso al llegar a **2 RPU-hora diarias** y la desactivación al llegar a **4**.

=== "Consola AWS"

    1. **Redshift sin servidor → Configuración del grupo de trabajo** → `rgcenteno-abdan-wg` → pestaña **Límites** (*Limits*) → **Administrar los límites de uso** (*Manage usage limits*).
    2. **Agregar límite**: frecuencia **Diaria**, 2 RPU-horas, acción **Alerta** con el tema `rgcenteno-abdan-avisos`.
    3. **Agregar límite**: frecuencia **Diaria**, 4 RPU-horas, acción **Desactivar las consultas de usuario**. **Guardar cambios**.

=== "AWS CLI"

    ```bash
    WG_ARN=$(aws redshift-serverless get-workgroup --workgroup-name $WG \
        --query workgroup.workgroupArn --output text)

    aws redshift-serverless create-usage-limit --resource-arn $WG_ARN \
        --usage-type serverless-compute --amount 2 --period daily --breach-action emit-metric
    aws redshift-serverless create-usage-limit --resource-arn $WG_ARN \
        --usage-type serverless-compute --amount 4 --period daily --breach-action deactivate

    aws redshift-serverless list-usage-limits --resource-arn $WG_ARN
    ```

### 3.5. Límites de consulta

Los **límites de consulta** actúan sobre cada consulta individual. El más sencillo es el tiempo máximo de ejecución, que se fija con el parámetro `max_query_execution_time` (en segundos) del grupo de trabajo: Redshift cancela cualquier consulta que lo supere. En la consola se configuran en **Límites → Límites de consulta**, donde también se pueden definir reglas sobre otras métricas (filas escaneadas, uso de CPU…) con las acciones registrar o cancelar.

```bash
aws redshift-serverless update-workgroup --workgroup-name $WG \
    --config-parameters parameterKey=max_query_execution_time,parameterValue=600
```

---

## 4. Amazon Athena

### 4.1. Historial y estadísticas de cada consulta

El **historial** del grupo de trabajo muestra, para cada consulta, su estado, la duración y los **datos escaneados**. El detalle de una consulta separa los tiempos de **cola**, **planificación**, **ejecución** y **procesamiento del servicio**, y la opción **Estadísticas de ejecución** muestra el plan y las filas y bytes leídos en cada fase: es la herramienta para averiguar por qué una consulta escanea demasiado.

```bash
aws athena list-query-executions --work-group $WG_ATHENA --max-items 20 --query QueryExecutionIds --output text \
| tr '\t' '\n' | head -20 | while read id; do
    aws athena get-query-execution --query-execution-id $id --output text \
        --query "QueryExecution.[QueryExecutionId,Status.State,Statistics.DataScannedInBytes,Statistics.TotalExecutionTimeInMillis]"
done
```

### 4.2. Métricas de CloudWatch

Con la opción **Publicar métricas en CloudWatch** del grupo de trabajo (documento 4), Athena publica en el espacio de nombres **`AWS/Athena`**, con las dimensiones `WorkGroup`, `QueryState` y `QueryType`:

| Métrica | Indica |
| --- | --- |
| `ProcessedBytes` | Datos escaneados por las consultas (lo que se factura) |
| `TotalExecutionTime` | Tiempo total de las consultas |
| `QueryQueueTime` | Tiempo de espera en cola |
| `QueryPlanningTime` | Tiempo de planificación (crece con el número de particiones y ficheros) |
| `EngineExecutionTime` | Tiempo de ejecución en el motor |

Un `QueryPlanningTime` alto en una tabla con muchas particiones o ficheros pequeños indica que conviene compactar o usar la proyección de particiones (documento 9).

### 4.3. Límite de datos del grupo de trabajo

Además del límite **por consulta** (que cancela la consulta), el grupo de trabajo admite **límites de uso del grupo**: un umbral de datos escaneados por hora, día o semana para **todas** las consultas del grupo, que dispara una **alarma de CloudWatch** y una notificación SNS (no cancela consultas).

=== "Consola AWS"

    1. **Athena → Grupos de trabajo** → `rgcenteno-abdan-athena` → pestaña **Controles de uso de datos** (*Data usage controls*).
    2. En **Límites de uso de datos del grupo de trabajo**, **Crear**: 5 GB por **día**, acción **notificar** al tema `rgcenteno-abdan-avisos`. **Crear**.

=== "AWS CLI"

    ```bash
    # El límite del grupo de trabajo es una alarma sobre la métrica ProcessedBytes
    aws cloudwatch put-metric-alarm --alarm-name $username-abdan-athena-5gb-dia \
        --namespace AWS/Athena --metric-name ProcessedBytes \
        --dimensions Name=WorkGroup,Value=$WG_ATHENA \
        --statistic Sum --period 86400 --evaluation-periods 1 \
        --threshold 5368709120 --comparison-operator GreaterThanThreshold \
        --treat-missing-data notBreaching --alarm-actions $TOPIC_ARN
    ```

---

## 5. Espacio ocupado en el lago

### 5.1. Métricas de almacenamiento de S3

S3 publica a diario y sin coste, en el espacio de nombres **`AWS/S3`**, el tamaño de cada *bucket* (`BucketSizeBytes`, por clase de almacenamiento) y su número de objetos (`NumberOfObjects`). No desglosan por prefijo: para conocer el tamaño de cada zona se usa la AWS CLI o **S3 Storage Lens** (que, en su versión avanzada, ofrece métricas por prefijo y recomendaciones).

```bash
# Tamaño de cada zona del lago
for p in raw curated athena-resultados glue; do
    printf "%-20s" "$p/"; aws s3 ls s3://$BUCKET/$p/ --recursive --summarize | grep "Total Size"
done

# Evolución del tamaño del bucket (clase Standard) en los últimos 14 días
aws cloudwatch get-metric-statistics --namespace AWS/S3 --metric-name BucketSizeBytes \
    --dimensions Name=BucketName,Value=$BUCKET Name=StorageType,Value=StandardStorage \
    --start-time $(date -u -d '-14 days' +%FT%TZ) --end-time $(date -u +%FT%TZ) \
    --period 86400 --statistics Average --query "sort_by(Datapoints,&Timestamp)[].[Timestamp,Average]" --output text
```

### 5.2. Salud de las tablas Iceberg

El tamaño en S3 no basta: una tabla puede ocupar poco y estar degradada por un exceso de ficheros pequeños o de instantáneas. Se revisa periódicamente con sus tablas de metadatos:

```sql
-- Ficheros por partición y tamaño medio (objetivo: pocos ficheros de varios MB o más)
SELECT partition, count(*) AS ficheros, round(avg(file_size_in_bytes) / 1048576.0, 2) AS mb_medio
FROM "ventas$files" GROUP BY partition ORDER BY ficheros DESC;

-- Número de instantáneas vivas (debe ajustarse a la retención configurada)
SELECT count(*) AS instantaneas, min(committed_at) AS la_mas_antigua FROM "ventas$snapshots";
```

---

## 6. Alarmas y panel

Las métricas solo detectan problemas si alguien las mira o si disparan una **alarma**. Un conjunto mínimo de alarmas para el sistema de la tienda:

| Alarma | Métrica | Condición | Problema que detecta |
| --- | --- | --- | --- |
| Duración del ETL | `Glue` · `glue.driver.aggregate.elapsedTime` | > 4 min | Degradación del trabajo (documento 6) |
| Fallo del ETL | Regla de EventBridge | `FAILED`, `TIMEOUT` | Carga no realizada (documento 6) |
| Consultas lentas en Redshift | `AWS/Redshift-Serverless` · `QueryDuration` | Media > 30 s durante 15 min | Consultas degradadas o tablas sin mantener |
| Consumo de Redshift | Límite de uso | 2 RPU-h diarias | Gasto anómalo |
| Escaneo de Athena | `AWS/Athena` · `ProcessedBytes` | > 5 GB al día | Consultas sin filtrar por partición o con `SELECT *` |
| Almacenamiento de Redshift | `AWS/Redshift-Serverless` · `DataStorage` | > umbral acordado | Retención no aplicada |

```bash
aws cloudwatch put-metric-alarm --alarm-name $username-abdan-redshift-lento \
    --namespace AWS/Redshift-Serverless --metric-name QueryDuration \
    --dimensions Name=Workgroup,Value=$WG \
    --statistic Average --period 300 --evaluation-periods 3 \
    --threshold 30000000 --comparison-operator GreaterThanThreshold \
    --treat-missing-data notBreaching --alarm-actions $TOPIC_ARN
```

Un **panel de CloudWatch** (*dashboard*) reúne en una sola vista los gráficos de `ComputeSeconds`, `QueryDuration`, `DataStorage`, `ProcessedBytes`, la duración del trabajo de Glue y el estado de las alarmas. Se crea en **CloudWatch → Paneles → Crear panel** añadiendo un widget por métrica.

---

## 7. Ideas clave

- En un sistema sin servidor, rendimiento y coste van juntos: se vigilan a la vez.
- Redshift Serverless: `QueryDuration`, `ComputeCapacity` y `ComputeSeconds` (cómputo), `DataStorage` (espacio), y las vistas `SYS_QUERY_HISTORY` y `SYS_SERVERLESS_USAGE`.
- Los límites de uso (RPU-hora) y de consulta (`max_query_execution_time`) acotan el gasto.
- Athena: datos escaneados y tiempos por fase en el historial y en `AWS/Athena`; límites por consulta y por grupo de trabajo.
- El espacio del lago se mide por *bucket* (CloudWatch), por zona (CLI, Storage Lens) y por tabla Iceberg (`$files`, `$snapshots`).
- Las métricas útiles se convierten en alarmas con notificación.

---

## 8. Preguntas de autoevaluación

1. El panel de Redshift Serverless muestra `ComputeCapacity` constante en 8 RPU durante toda la mañana y varias consultas en cola. ¿Qué significa y qué opciones hay?

    ??? success "Solución"

        La carga necesita más capacidad que la máxima configurada (8 RPU), por lo que las consultas esperan. Se puede aumentar la capacidad máxima (con más coste), optimizar las consultas más costosas (`SYS_QUERY_HISTORY`), mantener las tablas (ordenación, estadísticas) o precalcular agregados con vistas materializadas.

2. Al principio de cada mes, `ProcessedBytes` de Athena se multiplica por diez durante dos días. ¿Qué investigarías?

    ??? success "Solución"

        Las consultas de esos días en el historial del grupo de trabajo, ordenadas por datos escaneados: probablemente informes de cierre que leen `raw_ventas` completa, usan `SELECT *` o no filtran por partición. Se corrigen las consultas para leer la tabla Iceberg filtrando por fecha, o se precalculan los agregados con CTAS.

3. ¿Qué diferencia hay entre el límite de datos por consulta y el límite de uso del grupo de trabajo en Athena?

    ??? success "Solución"

        El límite por consulta **cancela** la consulta que intenta escanear más del umbral. El límite del grupo de trabajo suma lo escaneado por todas las consultas en un periodo y, al superarlo, **dispara una alarma** y una notificación, pero no cancela consultas.

4. `DataStorage` de Redshift crece un 15 % al mes, mientras que las ventas solo crecen un 3 %. ¿Qué comprobarías?

    ??? success "Solución"

        Que la retención de 24 meses de `dw.ventas` se aplica y que el *vacuum delete* ha recuperado el espacio (`svv_table_info`), y si hay tablas temporales o copias (`ventas_restaurada`, pruebas) que no se han borrado. También conviene revisar `SnapshotStorage` por si se acumulan instantáneas manuales sin retención.

---

## Referencias

- AWS. *Audit logging for Amazon Redshift Serverless* (métricas de CloudWatch de Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-audit-logging.html>
- AWS. *Monitoring queries and workloads with Amazon Redshift Serverless*. <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-monitoring.html>
- AWS. *Managing usage limits in Amazon Redshift Serverless*. <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-workgroup-max-rpu.html>
- AWS. *Setting query limits* (Amazon Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-workgroup-query-limits.html>
- AWS. *SYS_QUERY_HISTORY* y *SYS_SERVERLESS_USAGE*. <https://docs.aws.amazon.com/redshift/latest/dg/SYS_QUERY_HISTORY.html>
- AWS. *Configure monitoring, limits, and alarms in Amazon Redshift Serverless to keep costs predictable* (AWS Big Data Blog). <https://aws.amazon.com/blogs/big-data/configure-monitoring-limits-and-alarms-in-amazon-redshift-serverless-to-keep-costs-predictable/>
- AWS. *Monitor Athena query metrics with CloudWatch*. <https://docs.aws.amazon.com/athena/latest/ug/query-metrics-viewing.html>
- AWS. *View statistics and execution details for completed queries* (Amazon Athena). <https://docs.aws.amazon.com/athena/latest/ug/query-stats.html>
- AWS. *Metrics and dimensions* (Amazon S3 CloudWatch metrics). <https://docs.aws.amazon.com/AmazonS3/latest/userguide/metrics-dimensions.html>
- AWS. *Monitoring your storage activity and usage with Amazon S3 Storage Lens*. <https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage_lens.html>
