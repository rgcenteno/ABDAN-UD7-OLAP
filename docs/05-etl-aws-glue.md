# UD7 · 5. Transformación de datos con AWS Glue

## 1. Introducción

En el documento anterior la tabla `ventas` se cargó con una sentencia SQL. Esa técnica sirve para una carga puntual, pero un sistema analítico recibe datos nuevos **de forma periódica** y necesita un proceso que los incorpore sin intervención, sin duplicar lo ya cargado y que deje constancia de cada ejecución. Ese es el papel de los **trabajos de AWS Glue**.

AWS Glue ejecuta trabajos de **Apache Spark** (o de Python) sin servidores que administrar: se indica el script, el rol y la capacidad, y Glue aprovisiona los trabajadores durante la ejecución y los libera al terminar. Se paga por el tiempo de ejecución.

### Objetivos

- Identificar los componentes y los parámetros de un trabajo de Glue.
- Explicar el funcionamiento de los marcadores de trabajo para el procesamiento incremental.
- Crear y ejecutar un trabajo que carga las ventas nuevas en una tabla Iceberg.
- Programar el trabajo con un desencadenador.

---

## 2. Componentes de un trabajo de Glue

| Componente | Descripción | En la unidad |
| --- | --- | --- |
| **Script** | Código PySpark o Scala que extrae, transforma y carga. Se guarda en S3. Puede escribirse a mano o generarse con el editor visual de Glue Studio. | `glue/scripts/etl_ventas.py` |
| **Rol IAM** | Identidad con la que se ejecuta el trabajo: lectura de los orígenes, escritura en el destino, acceso al catálogo y a CloudWatch. | `ABDAN-Glue` (rol común) |
| **Versión de Glue** | Fija las versiones de Spark y Python. Los trabajos creados sin indicarla usan **Glue 5.1**. | 5.1 |
| **Tipo y número de trabajadores** | Capacidad de cómputo (apartado 3). | 2 × `G.1X` |
| **Parámetros del trabajo** | Argumentos con formato `--clave valor`: opciones de Glue y parámetros propios del script. | Base de datos, marcadores, Iceberg |
| **Tiempo de espera** (*timeout*) | Duración máxima de una ejecución; al alcanzarlo, la ejecución termina con estado `TIMEOUT`. | 15 minutos |
| **Reintentos** | Número de veces que Glue vuelve a lanzar una ejecución fallida (0 a 10). | 0 |

Cada vez que se lanza un trabajo se crea una **ejecución** (*job run*) con un identificador, un estado, una duración y sus registros. La supervisión de las ejecuciones se estudia en el documento 6.

---

## 3. Tipos de trabajo y capacidad

| Tipo | Motor | Capacidad | Uso típico |
| --- | --- | --- | --- |
| **Spark** (`glueetl`) | Apache Spark distribuido | Trabajadores `G.1X`, `G.2X`, `G.4X`… (mínimo 2) | Transformaciones de volúmenes medianos y grandes |
| **Spark Streaming** (`gluestreaming`) | Spark Structured Streaming | Igual que Spark | Flujos continuos (Kinesis, Kafka) |
| **Python shell** (`pythonshell`) | Python en un único nodo | 1/16 o 1 DPU | Tareas pequeñas, llamadas a API, SQL sobre Redshift |
| **Ray** | Ray distribuido | Trabajadores `Z.2X` | Cargas de Python paralelas |

La capacidad se mide en **DPU** (*Data Processing Unit*): una DPU equivale a 4 vCPU y 16 GB de memoria. Un trabajador `G.1X` corresponde a 1 DPU y un `G.2X` a 2 DPU. El coste es **DPU × horas** de ejecución, facturado por segundos con un mínimo de un minuto.

Dos opciones permiten ajustar el coste:

- **Escalado automático** (*Auto Scaling*): el número de trabajadores indicado pasa a ser el máximo y Glue usa solo los que necesita en cada fase.
- **Clase de ejecución flexible** (*Flex*): el trabajo se ejecuta con capacidad sobrante de AWS, a menor precio, a cambio de que el inicio pueda retrasarse. Es adecuada para cargas nocturnas o mensuales sin urgencia.

---

## 4. Marcadores de trabajo

Un proceso periódico debe tratar **solo los datos nuevos**. Los **marcadores de trabajo** (*job bookmarks*) guardan el estado de la última ejecución correcta: con orígenes en S3, qué ficheros se procesaron (por su fecha de modificación); con orígenes JDBC, el último valor de una columna clave.

| Opción (`--job-bookmark-option`) | Comportamiento |
| --- | --- |
| `job-bookmark-enable` | Procesa solo los datos nuevos desde la última ejecución confirmada |
| `job-bookmark-disable` | Procesa todos los datos en cada ejecución (valor predeterminado) |
| `job-bookmark-pause` | Procesa los datos nuevos pero no avanza el marcador |

Para que el marcador funcione, el script debe cumplir tres condiciones:

1. Llamar a `job.init()` al principio y a `job.commit()` al final. **El marcador solo avanza si la ejecución llega a `job.commit()`**: si falla, la siguiente ejecución volverá a procesar los mismos ficheros.
2. Leer el origen con un `transformation_ctx`, que identifica la lectura dentro del marcador.
3. Ejecutarse con `--job-bookmark-option job-bookmark-enable`.

!!! tip "Idempotencia: el marcador no basta"
    El marcador evita volver a leer los ficheros procesados, pero hay casos en que una venta puede llegar dos veces: un fichero que se vuelve a subir, un marcador que se reinicia o la primera ejecución del trabajo sobre datos que ya se cargaron con Athena. Por eso el trabajo escribe con **`MERGE INTO … WHEN NOT MATCHED THEN INSERT`**: si la venta ya existe en la tabla, no se inserta de nuevo. Un proceso que puede repetirse sin alterar el resultado es **idempotente**.

---

## 5. Ejemplo: carga incremental de las ventas

### 5.1. El script

El script [`scripts/etl_ventas.py`](scripts/etl_ventas.py) realiza las tres fases del proceso ETL. A continuación se reproduce su parte principal:

```python
args = getResolvedOptions(sys.argv, ["JOB_NAME", "GLUE_DB"])
glue = GlueContext(SparkContext())
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)                           # (1)
db = args["GLUE_DB"]

nuevas = glue.create_dynamic_frame.from_catalog(
    database=db, table_name="raw_ventas",
    transformation_ctx="raw_ventas").toDF()                # (2)

if not nuevas.isEmpty():
    # ... vistas temporales de raw_producto y raw_categoria ...
    origen = spark.sql("SELECT CAST(...) AS id_venta, ... FROM nuevas v JOIN raw_producto p ...")  # (3)
    origen.createOrReplaceTempView("origen")
    spark.sql(f"""
        MERGE INTO glue_catalog.{db}.ventas t
        USING origen s ON t.id_venta = s.id_venta
        WHEN NOT MATCHED THEN INSERT *""")                 # (4)

job.commit()                                               # (5)
```

1. Inicializa el trabajo y carga el estado del marcador.
2. **Extracción** incremental: con `transformation_ctx`, solo se leen los ficheros de `raw_ventas` no procesados.
3. **Transformación**: la misma conversión de tipos y el mismo cálculo del importe que en la carga inicial con Athena (documento 4).
4. **Carga** en la tabla Iceberg a través del catálogo `glue_catalog`, que se define con los parámetros del trabajo.
5. Confirma la ejecución y avanza el marcador.

### 5.2. Parámetros del trabajo

El soporte de Iceberg se activa con `--datalake-formats iceberg`, y el catálogo `glue_catalog` que usa el script se define con un único parámetro `--conf` que encadena varias propiedades de Spark. Los parámetros completos están en [`scripts/argumentos-etl.json`](scripts/argumentos-etl.json):

| Parámetro | Valor | Función |
| --- | --- | --- |
| `--GLUE_DB` | `rgcenteno_abdan_tienda` | Parámetro propio del script |
| `--job-bookmark-option` | `job-bookmark-enable` | Activa los marcadores |
| `--datalake-formats` | `iceberg` | Carga las bibliotecas de Iceberg |
| `--conf` | `spark.sql.extensions=… --conf spark.sql.catalog.glue_catalog=…` | Define el catálogo Iceberg `glue_catalog` sobre el Glue Data Catalog |
| `--TempDir` | `s3://…/glue/temp/` | Ficheros temporales |
| `--enable-metrics`, `--enable-observability-metrics` | `true` | Métricas en CloudWatch (documento 6) |
| `--enable-job-insights` | `true` | Análisis de las ejecuciones fallidas (documento 6) |

### 5.3. Creación del trabajo

Primero se sube el script al *bucket*:

```bash
aws s3 cp etl_ventas.py s3://$BUCKET/glue/scripts/etl_ventas.py
```

=== "Consola AWS"

    1. **AWS Glue → Trabajos ETL** (*ETL jobs*) → **Editor de script** (*Script editor*). **Motor**: **Spark**. Elegir **Cargar script** (*Upload script*) y seleccionar `etl_ventas.py`. **Crear script**.
    2. En la pestaña **Detalles del trabajo** (*Job details*):
        - **Nombre**: `rgcenteno-abdan-etl-ventas`.
        - **Rol de IAM**: `ABDAN-Glue`.
        - **Versión de Glue**: **Glue 5.1**. **Tipo de trabajador**: **G 1X**. **Número de trabajadores solicitado**: 2.
        - **Marcador de trabajo** (*Job bookmark*): **Habilitar**.
        - **Número de reintentos**: 0. **Tiempo de espera del trabajo**: 15 minutos.
        - **Generar información sobre el trabajo** (*Generate job insights*): activado.
    3. En **Propiedades avanzadas**, comprobar la **Ruta del script** (`s3://…/glue/scripts/`) y la **Ruta temporal** (`s3://…/glue/temp/`). En **Parámetros del trabajo**, añadir las claves `--GLUE_DB`, `--datalake-formats`, `--conf` y `--enable-observability-metrics` con los valores de la tabla anterior.
    4. Pulsar **Guardar**.

=== "AWS CLI"

    ```bash
    # Sustituir el nombre del bucket y de la base de datos en argumentos-etl.json
    sed -i "s/rgcenteno/$username/g" argumentos-etl.json

    aws glue create-job --name $username-abdan-etl-ventas \
        --role ABDAN-Glue \
        --command Name=glueetl,ScriptLocation=s3://$BUCKET/glue/scripts/etl_ventas.py,PythonVersion=3 \
        --glue-version 5.1 \
        --worker-type G.1X --number-of-workers 2 \
        --timeout 15 --max-retries 0 \
        --default-arguments file://argumentos-etl.json

    aws glue get-job --job-name $username-abdan-etl-ventas \
        --query "Job.{Version:GlueVersion,Trabajadores:NumberOfWorkers,Timeout:Timeout}"
    ```

### 5.4. Ejecución

La primera ejecución encuentra el marcador vacío y lee **todos** los ficheros de `raw_ventas`. Como las ventas ya se cargaron con Athena, `MERGE INTO` no inserta ninguna fila, pero el marcador queda situado tras el último fichero. A partir de ahí, cada ejecución procesa solo los ficheros nuevos.

=== "Consola AWS"

    1. Abrir el trabajo `rgcenteno-abdan-etl-ventas` y pulsar **Ejecutar** (*Run*).
    2. En la pestaña **Ejecuciones** (*Runs*), esperar a que el estado pase de **En ejecución** (*Running*) a **Correcto** (*Succeeded*) y anotar la **duración**.

=== "AWS CLI"

    ```bash
    RUN_ID=$(aws glue start-job-run --job-name $username-abdan-etl-ventas \
        --query JobRunId --output text)

    aws glue get-job-run --job-name $username-abdan-etl-ventas --run-id $RUN_ID \
        --query "JobRun.{Estado:JobRunState,Segundos:ExecutionTime,Error:ErrorMessage}"
    ```

Para comprobar el carácter incremental, se puede simular la llegada de un mes nuevo: se sube a `raw/ventas/anio=2026/mes=12/` un fichero con ventas nuevas (identificadores posteriores al último), se ejecuta el rastreador para registrar la partición y se vuelve a lanzar el trabajo. En `ventas$snapshots` aparecerá una instantánea nueva con las filas añadidas, y la duración de la ejecución será menor que la de la primera.

---

## 6. Desencadenadores

Un **desencadenador** (*trigger*) inicia trabajos y rastreadores sin intervención manual:

| Tipo | Se activa | Ejemplo |
| --- | --- | --- |
| **Programado** | Según una expresión cron | El día 1 de cada mes a las 06:00 (UTC) |
| **Condicional** | Cuando un trabajo o rastreador termina en un estado | Lanzar el trabajo cuando el rastreador termine correctamente |
| **Bajo demanda** | Al iniciarlo manualmente | Reprocesos puntuales |

El flujo mensual de la tienda encadena dos desencadenadores: uno **programado** que lanza el rastreador (para registrar la partición nueva) y otro **condicional** que lanza el trabajo cuando el rastreador termina:

=== "Consola AWS"

    1. **AWS Glue → Trabajos ETL** → pestaña **Desencadenadores** (*Triggers*) → **Agregar desencadenador**.
    2. **Nombre**: `rgcenteno-abdan-trg-mensual`. **Tipo**: **Programado**, **Personalizado**, expresión `0 6 1 * ? *`. **Siguiente**.
    3. **Destino**: el rastreador `rgcenteno-abdan-crawler-raw`. **Siguiente** y **Crear**. Activar el desencadenador.
    4. Crear un segundo desencadenador `rgcenteno-abdan-trg-etl` de tipo **Evento de trabajo o rastreador** (*Job or crawler event*): cuando el rastreador `rgcenteno-abdan-crawler-raw` termine en **SUCCEEDED**, iniciar el trabajo `rgcenteno-abdan-etl-ventas`. Activarlo.

=== "AWS CLI"

    ```bash
    aws glue create-trigger --name $username-abdan-trg-mensual \
        --type SCHEDULED --schedule "cron(0 6 1 * ? *)" \
        --actions CrawlerName=$username-abdan-crawler-raw \
        --start-on-creation

    aws glue create-trigger --name $username-abdan-trg-etl \
        --type CONDITIONAL \
        --predicate "{\"Conditions\":[{\"LogicalOperator\":\"EQUALS\",\"CrawlerName\":\"$username-abdan-crawler-raw\",\"CrawlState\":\"SUCCEEDED\"}]}" \
        --actions JobName=$username-abdan-etl-ventas \
        --start-on-creation
    ```

!!! note "Hora en UTC"
    Las expresiones cron de Glue se evalúan en **UTC**. Las 06:00 UTC son las 07:00 en España en invierno y las 08:00 en verano.

---

## 7. Ideas clave

- Un trabajo de Glue reúne un script, un rol, una versión, una capacidad (trabajadores y DPU) y unos parámetros. Cada lanzamiento es una ejecución con su estado y su duración.
- Los marcadores de trabajo permiten procesar solo los datos nuevos; avanzan únicamente si la ejecución llega a `job.commit()`.
- `MERGE INTO` hace la carga idempotente: repetirla no duplica filas.
- Iceberg se activa en Glue con `--datalake-formats iceberg` y la definición del catálogo `glue_catalog` en `--conf`.
- Los desencadenadores programados y condicionales automatizan la cadena rastreador → trabajo.

---

## 8. Preguntas de autoevaluación

1. Una ejecución del trabajo falla a mitad del `MERGE INTO`. ¿Qué ocurre con el marcador y con la tabla? ¿Qué pasa en la siguiente ejecución?

    ??? success "Solución"

        El marcador no avanza, porque la ejecución no llegó a `job.commit()`. La tabla no queda a medias: una escritura en Iceberg es atómica y, si no se confirma, no se crea la instantánea. La siguiente ejecución vuelve a leer los mismos ficheros y, gracias a `MERGE INTO`, inserta solo las ventas que no estén en la tabla.

2. ¿Qué diferencia hay entre un trabajador `G.1X` y uno `G.2X`? ¿Cómo influye en el coste?

    ??? success "Solución"

        Un `G.1X` equivale a 1 DPU (4 vCPU y 16 GB) y un `G.2X` a 2 DPU (8 vCPU y 32 GB). El coste es DPU × horas: dos trabajadores `G.2X` durante 10 minutos cuestan lo mismo que cuatro `G.1X` durante 10 minutos. Si el trabajo termina antes con más capacidad, el coste puede ser similar.

3. ¿Por qué el script no pone `transformation_ctx` al leer `raw_producto` y `raw_categoria`?

    ??? success "Solución"

        Porque los maestros deben leerse completos en cada ejecución: las ventas nuevas pueden referirse a cualquier producto. Si se leyeran con marcador, solo se obtendrían los productos de los ficheros modificados desde la última ejecución y la unión perdería filas.

4. El trabajo mensual se ejecuta antes de que la tienda haya subido el fichero del mes. ¿Qué ocurre? ¿Cómo lo evitarías?

    ??? success "Solución"

        La ejecución termina correctamente sin insertar filas (no hay ficheros nuevos), y el mes se cargará en la ejecución siguiente. Para evitar el retraso, el proceso puede desencadenarse por la llegada del fichero en lugar de por una hora fija: por ejemplo, con una regla de EventBridge sobre el evento *Object Created* de S3 que inicie el flujo de trabajo de Glue.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Flujos de trabajo de Glue"

    Un **flujo de trabajo** (*workflow*) agrupa desencadenadores, rastreadores y trabajos en un grafo que se ejecuta y supervisa como una unidad. La consola muestra cada ejecución del flujo con el estado de cada nodo, y el flujo puede reanudarse desde el nodo que falló. Además, un flujo puede iniciarse con un **evento de EventBridge**, por ejemplo la llegada de un objeto a `raw/ventas/`.

    ```bash
    aws glue create-workflow --name $username-abdan-flujo-ventas
    aws glue create-trigger --name $username-abdan-trg-inicio --workflow-name $username-abdan-flujo-ventas \
        --type ON_DEMAND --actions CrawlerName=$username-abdan-crawler-raw
    ```

??? info "Glue Studio visual y AWS Glue DataBrew"

    El **editor visual** de Glue Studio permite construir el trabajo arrastrando nodos (origen, transformaciones como *Join* o *Change Schema*, destino) y genera el script de PySpark. Es una buena forma de empezar y de documentar un proceso. **AWS Glue DataBrew** es otro servicio, orientado a la preparación de datos sin código, con más de 250 transformaciones predefinidas y perfiles de calidad de los datos.

??? info "Calidad de los datos"

    **AWS Glue Data Quality** evalúa reglas sobre una tabla del catálogo o dentro de un trabajo, escritas en el lenguaje DQDL. Por ejemplo, que `importe` sea siempre positivo y que `id_venta` sea único:

    ```text
    Rules = [ ColumnValues "importe" > 0, IsUnique "id_venta", IsComplete "fecha_venta" ]
    ```

    El resultado de cada evaluación se publica en CloudWatch y en EventBridge, y puede detener el trabajo si los datos no cumplen las reglas.

---

## Referencias

- AWS. *Authoring jobs in AWS Glue*. <https://docs.aws.amazon.com/glue/latest/dg/author-job-glue.html>
- AWS. *Configuring job properties for Spark jobs in AWS Glue*. <https://docs.aws.amazon.com/glue/latest/dg/add-job.html>
- AWS. *Tracking processed data using job bookmarks*. <https://docs.aws.amazon.com/glue/latest/dg/monitor-continuations.html>
- AWS. *Using the Iceberg framework in AWS Glue*. <https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-etl-format-iceberg.html>
- AWS. *Using job parameters in AWS Glue jobs*. <https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-etl-glue-arguments.html>
- AWS. *Starting jobs and crawlers using triggers*. <https://docs.aws.amazon.com/glue/latest/dg/trigger-job.html>
- AWS. *Time-based schedules for jobs and crawlers*. <https://docs.aws.amazon.com/glue/latest/dg/monitor-data-warehouse-schedule.html>
- AWS. *AWS Glue pricing*. <https://aws.amazon.com/glue/pricing/>
