# UD7 · 6. Supervisión de los trabajos ETL

## 1. Introducción

Un trabajo ETL que se ejecuta de madrugada sin que nadie lo mire puede fallar en silencio o tardar cada mes un poco más hasta que deja de terminar a tiempo. El criterio e) del RA7 pide **supervisar** los trabajos de carga y transformación comprobando dos cosas: que **no hay errores en los registros** y que **el tiempo de ejecución no se degrada**.

Este documento reúne las herramientas para hacerlo con AWS Glue: el estado de cada ejecución, los registros en CloudWatch Logs, las métricas de CloudWatch, el tiempo de espera y los avisos de retraso, y las notificaciones con EventBridge.

### Objetivos

- Interpretar los estados de una ejecución de Glue.
- Localizar los errores de una ejecución en CloudWatch Logs.
- Comparar la duración de las ejecuciones y detectar su degradación.
- Configurar una alarma de duración y una notificación de fallo.

---

## 2. Estados de una ejecución

| Estado | Significado |
| --- | --- |
| `STARTING` | Glue está aprovisionando los trabajadores |
| `RUNNING` | El script se está ejecutando |
| `STOPPING` / `STOPPED` | Se ha detenido manualmente |
| `SUCCEEDED` | Ha terminado correctamente |
| `FAILED` | Ha terminado con un error del script o de los datos |
| `TIMEOUT` | Ha superado el tiempo de espera y Glue la ha terminado |
| `ERROR` | Error del servicio al iniciar o gestionar la ejecución (por ejemplo, permisos del rol) |

Un estado `SUCCEEDED` no garantiza que el resultado sea correcto: un trabajo puede terminar bien y no haber cargado ninguna fila porque el fichero no llegó. Por eso el script de la unidad escribe en el registro cuántas filas ha leído, y la supervisión combina el estado con los registros y las métricas.

=== "Consola AWS"

    1. **AWS Glue → Supervisión de ejecuciones de trabajos** (*Job run monitoring*): panel con las ejecuciones de todos los trabajos, su estado, su duración y las DPU-hora consumidas.
    2. Para un trabajo concreto: **Trabajos ETL** → `rgcenteno-abdan-etl-ventas` → pestaña **Ejecuciones** (*Runs*). Cada fila muestra el **estado**, la **hora de inicio**, el **tiempo de ejecución** y, si ha fallado, el **mensaje de error**, junto con enlaces a los registros.

=== "AWS CLI"

    ```bash
    export JOB=$username-abdan-etl-ventas

    aws glue get-job-runs --job-name $JOB --max-items 10 \
        --query "JobRuns[].{Inicio:StartedOn,Estado:JobRunState,Segundos:ExecutionTime,Error:ErrorMessage}" \
        --output table
    ```

---

## 3. Registros en CloudWatch Logs

En Glue 5.x todos los trabajos envían sus registros a CloudWatch Logs **en tiempo real**, sin configuración adicional:

| Grupo de registros | Contenido |
| --- | --- |
| `/aws-glue/jobs/output` | Salida estándar del script (`print`) |
| `/aws-glue/jobs/error` | Registros del sistema y de Spark, y los mensajes escritos con el registrador de Glue (`glue.get_logger()`) |
| `/aws-glue/jobs/logs-v2` | Análisis de las ejecuciones fallidas (*job run insights*), si está activado |

Dentro de cada grupo, los **flujos de registros** se nombran a partir del **identificador de la ejecución** (`jr_…`), con un flujo para el controlador (*driver*) y uno por ejecutor.

!!! info "El grupo `error` no contiene solo errores"
    A pesar de su nombre, `/aws-glue/jobs/error` recoge también los mensajes informativos del registrador de Glue y de Spark. El mensaje `ETL ventas: 3271 filas leídas de ficheros nuevos` que escribe el script de la unidad aparece en ese grupo. Para localizar los errores hay que **filtrar** por su contenido.

=== "Consola AWS"

    1. En la pestaña **Ejecuciones** del trabajo, seleccionar la ejecución y pulsar **Registros de errores** (*Error logs*) o **Registros de salida** (*Output logs*). Se abre CloudWatch con el flujo de esa ejecución.
    2. Para buscar en todas las ejecuciones: **CloudWatch → Registros → Logs Insights**, seleccionar el grupo `/aws-glue/jobs/error` y ejecutar la consulta:

        ```text
        fields @timestamp, @logStream, @message
        | filter @message like /ERROR|Exception/
        | sort @timestamp desc
        | limit 50
        ```

=== "AWS CLI"

    ```bash
    RUN_ID=$(aws glue get-job-runs --job-name $JOB --max-items 1 \
        --query "JobRuns[0].Id" --output text)

    # Errores y excepciones de la última ejecución
    aws logs filter-log-events --log-group-name /aws-glue/jobs/error \
        --log-stream-name-prefix $RUN_ID --filter-pattern "?ERROR ?Exception" \
        --query "events[].message" --output text | head -40

    # Mensaje del script con el número de filas
    aws logs filter-log-events --log-group-name /aws-glue/jobs/error \
        --log-stream-name-prefix $RUN_ID --filter-pattern "\"ETL ventas\"" \
        --query "events[].message" --output text
    ```

### 3.1. Análisis de las ejecuciones fallidas

Con el parámetro `--enable-job-insights true` (en la consola, **Generar información sobre el trabajo**), cuando una ejecución falla Glue escribe en `/aws-glue/jobs/logs-v2` dos flujos adicionales: uno con la **línea del script** que falló, la última acción de Spark y las excepciones ordenadas en el tiempo, y otro con un **análisis de la causa** y una **recomendación** cuando el fallo coincide con una regla conocida (por ejemplo, falta de memoria o permisos insuficientes en S3).

### 3.2. Retención de los registros

Los grupos de registros que crea Glue **no caducan** por defecto, y el almacenamiento de registros se paga. Conviene fijar una retención acorde con las necesidades de auditoría, por ejemplo 30 días:

```bash
for g in /aws-glue/jobs/output /aws-glue/jobs/error /aws-glue/jobs/logs-v2; do
    aws logs put-retention-policy --log-group-name $g --retention-in-days 30
done
```

!!! note "Grupos compartidos en la cuenta de empresa"
    Los grupos `/aws-glue/jobs/*` son **comunes a todos los trabajos de la cuenta**: en la cuenta de empresa contienen los registros de todo el alumnado. La retención la fija el profesorado, y cada alumno o alumna localiza sus registros por el identificador de sus ejecuciones o filtrando por el nombre de su trabajo.

---

## 4. Métricas de CloudWatch

Glue publica dos familias de métricas en el espacio de nombres **`Glue`** de CloudWatch:

| Familia | Parámetro | Ejemplos de métricas |
| --- | --- | --- |
| Métricas del trabajo | `--enable-metrics` | `glue.driver.aggregate.elapsedTime` (duración en ms), `glue.driver.aggregate.bytesRead`, `glue.driver.aggregate.recordsRead`, `glue.ALL.jvm.heap.usage` |
| Métricas de observabilidad (Glue 4.0 y posteriores) | `--enable-observability-metrics` | `glue.succeed.ALL`, `glue.error.ALL`, `glue.error.OUT_OF_MEMORY_ERROR`, `glue.driver.workerUtilization`, `glue.driver.skewness.job` |

Las métricas llevan las dimensiones `JobName`, `JobRunId` (`ALL` para el agregado) y `Type`. Las más útiles para el criterio e) son:

- **`glue.error.ALL`** y sus variantes por categoría: cuántos errores y de qué tipo.
- **`glue.driver.aggregate.elapsedTime`**: duración de la ejecución, para detectar la degradación.
- **`glue.driver.workerUtilization`**: proporción de trabajadores realmente ocupados. Un valor bajo indica que sobran trabajadores; uno cercano al 100 % mantenido, que faltan.
- **`glue.driver.skewness.job`**: desequilibrio entre tareas. Un valor alto indica que unas pocas tareas concentran el trabajo, una causa frecuente de degradación.

En la consola, la pestaña **Métricas** de cada ejecución representa estos valores; también se consultan en **CloudWatch → Métricas → Todas las métricas → Glue**.

---

## 5. Detectar la degradación del tiempo de ejecución

El tiempo de ejecución de un proceso incremental debería ser **estable**: cada mes se procesa un volumen parecido. Un crecimiento sostenido indica un problema: el marcador no funciona y se reprocesa todo, la tabla de destino acumula ficheros pequeños (documento 9), los maestros han crecido o los datos están desequilibrados.

### 5.1. Comparar las ejecuciones

La forma más directa es comparar la duración de las últimas ejecuciones:

```bash
aws glue get-job-runs --job-name $JOB --max-items 12 \
    --query "JobRuns[?JobRunState=='SUCCEEDED'].[StartedOn,ExecutionTime]" --output text
```

| Ejecución | Ficheros nuevos | Duración | Interpretación |
| --- | --- | --- | --- |
| Primera | 23 (marcador vacío) | 3 min 10 s | Lee todo el histórico |
| Mensual (normal) | 1 | 1 min 20 s | Valor de referencia |
| Mensual (anómala) | 1 | 3 min 05 s | Se acerca a la primera: probable fallo del marcador |

*Valores orientativos: dependen del volumen y de la capacidad asignada.*

### 5.2. Tiempo de espera y aviso de retraso

Dos parámetros del trabajo actúan como red de seguridad:

- **Tiempo de espera** (`--timeout`, en minutos): límite duro. Al alcanzarlo, Glue detiene la ejecución con estado `TIMEOUT` y deja de cobrarla. Se fija por encima de la duración normal, con margen (15 minutos en la unidad).
- **Umbral de notificación de retraso** (`NotifyDelayAfter`, en minutos): límite blando. Si la ejecución lo supera, Glue emite un evento **Glue Job Run Status** en EventBridge, pero la ejecución continúa.

=== "Consola AWS"

    1. Abrir el trabajo → **Detalles del trabajo** → **Propiedades avanzadas**.
    2. **Tiempo de espera del trabajo**: 15. **Umbral de notificación de retraso** (*Delay notification threshold*): 5.
    3. **Guardar**.

=== "AWS CLI"

    ```bash
    # update-job sustituye la definición completa: se parte de la actual
    aws glue get-job --job-name $JOB --query Job > trabajo.json
    python3 - <<'EOF'
    import json
    j = json.load(open("trabajo.json"))
    keep = ["Role","Command","DefaultArguments","GlueVersion","WorkerType","NumberOfWorkers","MaxRetries"]
    upd = {k: j[k] for k in keep if k in j}
    upd["Timeout"] = 15
    upd["NotificationProperty"] = {"NotifyDelayAfter": 5}
    json.dump(upd, open("trabajo-upd.json", "w"))
    EOF
    aws glue update-job --job-name $JOB --job-update file://trabajo-upd.json
    ```

### 5.3. Alarma de duración

Una **alarma de CloudWatch** sobre `glue.driver.aggregate.elapsedTime` avisa cuando una ejecución supera la duración esperada, aunque termine correctamente. Con una duración normal de 1–2 minutos, un umbral de 4 minutos (240 000 ms) detecta la degradación con antelación respecto al tiempo de espera:

=== "Consola AWS"

    1. **CloudWatch → Alarmas → Crear alarma → Seleccionar métrica → Glue → JobName, JobRunId, Type**.
    2. Elegir `glue.driver.aggregate.elapsedTime` con `JobName = rgcenteno-abdan-etl-ventas`, `JobRunId = ALL`, `Type = gauge`.
    3. **Estadística**: Máximo; **Periodo**: 5 minutos. **Condición**: Mayor que 240000.
    4. **Acción**: enviar una notificación al tema SNS `rgcenteno-abdan-avisos`. **Nombre**: `rgcenteno-abdan-etl-duracion`. **Crear alarma**.

=== "AWS CLI"

    ```bash
    TOPIC_ARN=$(aws sns create-topic --name $username-abdan-avisos --query TopicArn --output text)
    aws sns subscribe --topic-arn $TOPIC_ARN --protocol email \
        --notification-endpoint <correo>   # confirmar la suscripción desde el correo

    aws cloudwatch put-metric-alarm --alarm-name $username-abdan-etl-duracion \
        --namespace Glue --metric-name glue.driver.aggregate.elapsedTime \
        --dimensions Name=JobName,Value=$JOB Name=JobRunId,Value=ALL Name=Type,Value=gauge \
        --statistic Maximum --period 300 --evaluation-periods 1 \
        --threshold 240000 --comparison-operator GreaterThanThreshold \
        --treat-missing-data notBreaching \
        --alarm-actions $TOPIC_ARN
    ```

---

## 6. Notificaciones con EventBridge

Glue publica en **Amazon EventBridge** un evento cada vez que una ejecución cambia de estado. Una regla que filtre los estados de fallo de **un trabajo concreto** y los envíe al tema SNS avisa en cuanto algo va mal:

| Tipo de evento (`detail-type`) | Se emite cuando |
| --- | --- |
| `Glue Job State Change` | Una ejecución termina: `SUCCEEDED`, `FAILED`, `TIMEOUT` o `STOPPED` |
| `Glue Job Run Status` | Una ejecución supera el umbral de notificación de retraso |
| `Glue Crawler State Change` | Un rastreador empieza, termina o falla |

Patrón de la regla:

```json
{
  "source": ["aws.glue"],
  "detail-type": ["Glue Job State Change", "Glue Job Run Status"],
  "detail": {
    "jobName": ["rgcenteno-abdan-etl-ventas"],
    "state": ["FAILED", "TIMEOUT", "STARTING", "RUNNING"]
  }
}
```

Los eventos `Glue Job State Change` solo se emiten con estados finales, así que `STARTING` y `RUNNING` únicamente coinciden con los avisos de retraso (`Glue Job Run Status`), que llevan el estado en que se encuentra la ejecución, que continúa.

=== "Consola AWS"

    1. **Amazon EventBridge → Reglas → Crear regla**. **Nombre**: `rgcenteno-abdan-etl-fallos`. **Bus de eventos**: `default`. **Tipo**: **Regla con un patrón de eventos**.
    2. **Método de creación**: **Patrón personalizado (editor JSON)**, pegar el patrón anterior.
    3. **Destino**: **Tema de SNS** `rgcenteno-abdan-avisos`. **Crear regla**.

=== "AWS CLI"

    ```bash
    # El patrón anterior guardado en patron-glue.json
    aws events put-rule --name $username-abdan-etl-fallos \
        --event-pattern file://patron-glue.json
    aws events put-targets --rule $username-abdan-etl-fallos \
        --targets Id=sns,Arn=$TOPIC_ARN
    ```

!!! warning "Política del tema SNS"
    Para que EventBridge pueda publicar en el tema, la política de acceso del tema debe permitir `sns:Publish` al principal de servicio `events.amazonaws.com`. La consola la añade automáticamente al elegir el tema como destino; con la CLI hay que añadirla con `aws sns set-topic-attributes`.

---

## 7. Supervisión de los rastreadores

Los rastreadores forman parte del proceso ETL y se supervisan del mismo modo:

- **Estado y resumen**: en **Data Catalog → Rastreadores**, cada ejecución indica su duración y cuántas tablas y particiones ha creado, actualizado o eliminado. Un rastreador que de pronto **no añade** la partición del mes es un síntoma de que el fichero no ha llegado o se ha subido a una ruta incorrecta.
- **Registros**: en el grupo `/aws-glue/crawlers`, con un flujo por rastreador.
- **Eventos**: `Glue Crawler State Change`, con los estados `Started`, `Succeeded` y `Failed`.

```bash
aws glue get-crawler-metrics --crawler-name-list $username-abdan-crawler-raw \
    --query "CrawlerMetricsList[0].{Ultima:LastRuntimeSeconds,Media:MedianRuntimeSeconds,Creadas:TablesCreated,Actualizadas:TablesUpdated}"
```

---

## 8. Lista de comprobación

| Comprobación | Herramienta |
| --- | --- |
| La última ejecución terminó en `SUCCEEDED` | Pestaña Ejecuciones / `get-job-runs` |
| No hay `ERROR` ni excepciones en el registro | CloudWatch Logs (`filter-log-events`, Logs Insights) |
| El número de filas cargadas es coherente con el mes | Mensaje del script en el registro, `ventas$snapshots` |
| La duración es similar a la de las ejecuciones anteriores | `get-job-runs`, métrica `elapsedTime`, alarma |
| Existe un tiempo de espera y un aviso de retraso | Detalles del trabajo |
| Los fallos generan una notificación | Regla de EventBridge → SNS |
| Los registros tienen una retención definida | CloudWatch Logs |

---

## 9. Ideas clave

- `SUCCEEDED` indica que el trabajo terminó, no que cargara los datos esperados: hay que revisar también los registros.
- En Glue 5.x los registros van a `/aws-glue/jobs/output` y `/aws-glue/jobs/error` sin configuración; los errores se localizan filtrando.
- La degradación se detecta comparando la duración de las ejecuciones y con una alarma sobre `glue.driver.aggregate.elapsedTime`.
- El tiempo de espera es un límite duro; el umbral de notificación de retraso, un aviso.
- EventBridge permite notificar los fallos, los tiempos de espera y los retrasos de un trabajo concreto.

---

## 10. Preguntas de autoevaluación

1. El trabajo mensual termina en `SUCCEEDED` en 40 segundos, cuando lo habitual es minuto y medio, y el informe de ventas del mes sale vacío. ¿Qué revisarías?

    ??? success "Solución"

        El mensaje del script con el número de filas leídas en `/aws-glue/jobs/error` (probablemente indica que no hay ficheros nuevos) y el resultado del rastreador: si no añadió la partición del mes, el fichero no ha llegado o está en una ruta distinta de `raw/ventas/anio=AAAA/mes=MM/`. También conviene comprobar en `ventas$snapshots` si se creó alguna instantánea.

2. Durante tres meses la duración del trabajo pasa de 80 a 95, 130 y 190 segundos, sin errores. Propón dos causas posibles y cómo comprobarlas.

    ??? success "Solución"

        (1) El marcador no avanza o se ha reiniciado, y se reprocesan meses anteriores: se comprueba con el número de filas leídas en el registro. (2) La tabla Iceberg acumula muchos ficheros pequeños, lo que encarece `MERGE INTO`: se comprueba con `ventas$files` y se resuelve con `OPTIMIZE` (documento 9). Otra causa es un desequilibrio de los datos, visible en `glue.driver.skewness.job`.

3. ¿Por qué la alarma de duración usa un umbral de 4 minutos si el tiempo de espera es de 15?

    ??? success "Solución"

        Porque su objetivo es detectar la degradación antes de que el trabajo falle. El tiempo de espera detiene una ejecución descontrolada; la alarma avisa de que el trabajo tarda más de lo normal aunque todavía termine.

4. ¿Qué evento de EventBridge recibirías si una ejecución supera el umbral de notificación de retraso? ¿Se detiene la ejecución?

    ??? success "Solución"

        Un evento `Glue Job Run Status` con el estado actual de la ejecución (normalmente `RUNNING`). La ejecución no se detiene: solo se avisa. Se detendría al alcanzar el tiempo de espera, con estado `TIMEOUT` y un evento `Glue Job State Change`.

---

## Referencias

- AWS. *Monitoring AWS Glue*. <https://docs.aws.amazon.com/glue/latest/dg/monitor-glue.html>
- AWS. *Logging for AWS Glue jobs* (registro en tiempo real en Glue 5.0). <https://docs.aws.amazon.com/glue/latest/dg/monitor-continuous-logging.html>
- AWS. *Monitoring with AWS Glue job run insights*. <https://docs.aws.amazon.com/glue/latest/dg/monitor-job-insights.html>
- AWS. *Monitoring with AWS Glue Observability metrics*. <https://docs.aws.amazon.com/glue/latest/dg/monitor-observability.html>
- AWS. *Monitoring AWS Glue using Amazon CloudWatch metrics*. <https://docs.aws.amazon.com/glue/latest/dg/monitoring-awsglue-with-cloudwatch-metrics.html>
- AWS. *Automating AWS Glue with EventBridge*. <https://docs.aws.amazon.com/glue/latest/dg/automating-awsglue-with-cloudwatch-events.html>
- AWS. *Job run monitoring dashboard* (AWS Glue Studio). <https://docs.aws.amazon.com/glue/latest/ug/monitoring-chapter.html>
