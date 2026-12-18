# UD7 · 4. Amazon Athena

## 1. Introducción

**Amazon Athena** es un servicio de consultas **SQL sin servidor** sobre los datos del lago. No hay que aprovisionar ni mantener ningún clúster: las tablas se definen en el Glue Data Catalog, los datos están en S3 y Athena ejecuta las consultas con un motor distribuido basado en Trino. Se paga **por los datos escaneados** en cada consulta.

Athena es la puerta de entrada al lago: permite explorar los datos en bruto, crear las tablas Iceberg de la zona `curated/` y transformar los datos con SQL (ELT). Desde el punto de vista de la administración, su pieza clave es el **grupo de trabajo**, que fija dónde se guardan los resultados, cómo se cifran, cuánto puede escanear una consulta y qué métricas se publican.

### Objetivos

- Crear un grupo de trabajo de Athena con límites y métricas.
- Consultar las tablas del lago y comprobar el efecto de las particiones.
- Crear una tabla Apache Iceberg y cargarla con SQL.
- Relacionar el coste de una consulta con los datos que escanea.

---

## 2. Cómo funciona Athena

![Funcionamiento de Amazon Athena](img/ud7-04-athena.png)

*Figura 1. Una consulta en Athena: el motor obtiene la definición de la tabla del Glue Data Catalog, lee de S3 solo las particiones y columnas necesarias y escribe el resultado en la ubicación de resultados del grupo de trabajo.*

1. El usuario envía la consulta desde el **editor de consultas** de la consola, la AWS CLI, la API, un controlador JDBC/ODBC o un servicio como QuickSight.
2. Athena consulta en el **catálogo** la ubicación, el formato y las particiones de las tablas.
3. Los trabajadores leen de **S3** los ficheros necesarios y procesan la consulta en paralelo.
4. El resultado se guarda en la **ubicación de resultados** (un prefijo de S3) y se devuelve al usuario.

Cada consulta queda registrada en el **historial** del grupo de trabajo con su estado, duración y **datos escaneados**.

---

## 3. Grupos de trabajo

Un **grupo de trabajo** (*workgroup*) agrupa consultas y usuarios y aplica una configuración común. Toda consulta se ejecuta en un grupo de trabajo; si no se indica ninguno, se usa `primary`. En la unidad, cada alumno o alumna crea el suyo:

| Parámetro | Valor | Para qué sirve |
| --- | --- | --- |
| Nombre | `rgcenteno-abdan-athena` | Convención de la unidad |
| Versión del motor | Athena engine version 3 | Necesaria para Iceberg, `OPTIMIZE` y `VACUUM` |
| Ubicación de resultados | `s3://rgcenteno-abdan-datalake/athena-resultados/` | Los resultados quedan en el *bucket* del lago |
| Cifrado de resultados | SSE-S3 (se cambia a SSE-KMS en el documento 11) | Los resultados pueden contener datos personales |
| **Anular la configuración del cliente** (*Override client-side settings*) | Activado | Los usuarios no pueden cambiar la ubicación ni el cifrado |
| **Límite de datos por consulta** | 1 GB | Cancela cualquier consulta que intente escanear más |
| **Publicar métricas en CloudWatch** | Activado | Permite supervisar las consultas (documento 13) |

=== "Consola AWS"

    1. **Amazon Athena → Administración → Grupos de trabajo** (*Workgroups*) → **Crear grupo de trabajo**.
    2. **Nombre**: `rgcenteno-abdan-athena`. **Motor de análisis**: **Athena SQL**; **Versión**: **Athena engine version 3**.
    3. En **Configuración de los resultados de las consultas**, elegir **Personalizada** e indicar la ubicación `s3://rgcenteno-abdan-datalake/athena-resultados/`. **Cifrar los resultados**: **SSE_S3**.
    4. En **Configuración**, marcar **Anular la configuración del cliente** y **Publicar las métricas de las consultas en AWS CloudWatch**.
    5. En **Controles de uso de datos por consulta**, fijar el límite en **1 GB**.
    6. Pulsar **Crear grupo de trabajo**. En el editor de consultas, seleccionarlo en el desplegable **Grupo de trabajo**.

=== "AWS CLI"

    ```bash
    export WG_ATHENA=$username-abdan-athena

    aws athena create-work-group --name $WG_ATHENA --configuration "{
      \"ResultConfiguration\": {
        \"OutputLocation\": \"s3://$BUCKET/athena-resultados/\",
        \"EncryptionConfiguration\": {\"EncryptionOption\": \"SSE_S3\"}},
      \"EnforceWorkGroupConfiguration\": true,
      \"PublishCloudWatchMetricsEnabled\": true,
      \"BytesScannedCutoffPerQuery\": 1073741824,
      \"EngineVersion\": {\"SelectedEngineVersion\": \"Athena engine version 3\"}}"

    aws athena get-work-group --work-group $WG_ATHENA
    ```

Para ejecutar consultas desde la CLI se usan tres llamadas: iniciar la consulta, esperar a que termine y leer el resultado. En los ejemplos se utiliza esta función auxiliar:

```bash
athena() {
  local id=$(aws athena start-query-execution --work-group $WG_ATHENA \
      --query-execution-context Database=$GLUE_DB \
      --query-string "$1" --query QueryExecutionId --output text)
  while true; do
    local st=$(aws athena get-query-execution --query-execution-id $id \
        --query QueryExecution.Status.State --output text)
    [[ $st == QUEUED || $st == RUNNING ]] || break; sleep 2
  done
  aws athena get-query-execution --query-execution-id $id \
      --query "QueryExecution.{Estado:Status.State,Motivo:Status.StateChangeReason,Bytes:Statistics.DataScannedInBytes,ms:Statistics.TotalExecutionTimeInMillis}"
  [[ $st == SUCCEEDED ]] && aws athena get-query-results --query-execution-id $id --output text | head -25
}
```

---

## 4. Consultas sobre el lago

Las consultas siguientes se ejecutan en el **editor de consultas** de Athena con el grupo de trabajo propio y la base de datos `rgcenteno_abdan_tienda` seleccionados, o con la función `athena` anterior.

**Ventas por mes de 2026.** Al filtrar por las columnas de partición, Athena solo lee las carpetas de 2026:

```sql
SELECT mes, count(*) AS lineas,
       round(sum(unidades * precio_unitario), 2) AS importe_bruto
FROM raw_ventas
WHERE anio = '2026'
GROUP BY mes
ORDER BY mes;
```

**Efecto de las particiones.** Las dos consultas siguientes devuelven datos de marzo de 2026. La primera filtra por la partición; la segunda filtra por una columna del fichero y obliga a leer **todas** las carpetas. Comparando la columna **Datos escaneados** del historial se observa que la segunda escanea unas veinte veces más:

```sql
-- Lee solo anio=2026/mes=03
SELECT count(*) FROM raw_ventas WHERE anio = '2026' AND mes = '03';

-- Lee las 23 particiones
SELECT count(*) FROM raw_ventas WHERE fecha_venta LIKE '2026-03%';
```

**Unión con los maestros.** Las tablas del lago se combinan con SQL estándar:

```sql
SELECT c.nombre_categoria, v.canal, sum(v.unidades) AS unidades
FROM raw_ventas v
JOIN raw_producto  p ON p.id_producto  = v.id_producto
JOIN raw_categoria c ON c.id_categoria = p.id_categoria
WHERE v.anio = '2026'
GROUP BY c.nombre_categoria, v.canal
ORDER BY unidades DESC
LIMIT 10;
```

---

## 5. Tablas Apache Iceberg

Las tablas `raw_*` son **tablas externas de Hive**: Athena las lee, pero no puede modificar sus filas, y las particiones hay que registrarlas. Para la zona `curated/` se usan tablas **Apache Iceberg**, que Athena puede crear, leer y modificar con `INSERT`, `UPDATE`, `DELETE` y `MERGE INTO`.

| Característica | Tabla Hive (`raw_ventas`) | Tabla Iceberg (`ventas`) |
| --- | --- | --- |
| Modificación de filas | No (solo se añaden ficheros) | Sí, con transacciones atómicas |
| Particiones | Carpetas `columna=valor`; hay que registrarlas | **Ocultas**: se derivan de una columna con una transformación (`month(fecha_venta)`); no hay que registrarlas |
| Consultas que filtran por fecha | Deben usar las columnas de partición | Basta con filtrar por `fecha_venta` |
| Versiones | No | **Instantáneas** (*snapshots*): cada escritura crea una versión consultable |
| Mantenimiento | — | Compactación y expiración de instantáneas (documento 9) |

### 5.1. Creación de la tabla depurada

La tabla `ventas` reúne cada línea de venta con los datos de su producto y su categoría, con los tipos definitivos y el importe calculado. Se particiona **por mes** de la fecha de venta y sus ficheros se guardan en Parquet comprimido con ZSTD:

```sql
CREATE TABLE rgcenteno_abdan_tienda.ventas (
    id_venta          bigint,
    fecha_venta       timestamp,
    id_producto       int,
    id_categoria      int,
    nombre_categoria  string,
    id_cliente        int,
    unidades          int,
    precio_unitario   decimal(10,2),
    coste_unitario    decimal(10,2),
    descuento_pct     int,
    importe           decimal(12,2),
    canal             string,
    provincia         string)
PARTITIONED BY (month(fecha_venta))
LOCATION 's3://rgcenteno-abdan-datalake/curated/ventas/'
TBLPROPERTIES (
    'table_type'        = 'ICEBERG',
    'format'            = 'parquet',
    'write_compression' = 'zstd');
```

La sentencia es `CREATE TABLE` (no `CREATE EXTERNAL TABLE`) y la propiedad `'table_type' = 'ICEBERG'` es obligatoria. La tabla aparece en el catálogo de Glue con el tipo `ICEBERG` y, en S3, Athena crea la carpeta `metadata/` con el primer fichero de metadatos.

### 5.2. Carga inicial con SQL (ELT)

La carga inicial se hace con una única sentencia `INSERT INTO … SELECT`, que lee las tablas en bruto, convierte los tipos y calcula el importe:

```sql
INSERT INTO rgcenteno_abdan_tienda.ventas
SELECT CAST(v.id_venta AS bigint),
       CAST(v.fecha_venta AS timestamp),
       CAST(v.id_producto AS int),
       CAST(p.id_categoria AS int),
       c.nombre_categoria,
       CAST(v.id_cliente AS int),
       CAST(v.unidades AS int),
       CAST(v.precio_unitario AS decimal(10,2)),
       CAST(p.coste AS decimal(10,2)),
       CAST(v.descuento_pct AS int),
       CAST(v.unidades * v.precio_unitario * (100 - v.descuento_pct) / 100 AS decimal(12,2)),
       v.canal,
       v.provincia
FROM raw_ventas v
JOIN raw_producto p       ON p.id_producto  = v.id_producto
LEFT JOIN raw_categoria c ON c.id_categoria = p.id_categoria;
```

Ahora la misma consulta de marzo de 2026 filtra por la fecha real y, gracias a la partición oculta, **solo lee los ficheros de ese mes**, que además están en Parquet:

```sql
SELECT provincia, sum(importe) AS importe
FROM ventas
WHERE fecha_venta >= TIMESTAMP '2026-03-01' AND fecha_venta < TIMESTAMP '2026-04-01'
GROUP BY provincia
ORDER BY importe DESC;
```

### 5.3. Metadatos de la tabla

Iceberg expone tablas de metadatos que Athena puede consultar añadiendo un sufijo al nombre de la tabla entre comillas. Son muy útiles para administrar la tabla:

```sql
-- Versiones de la tabla: una por cada escritura
SELECT committed_at, snapshot_id, operation, summary['added-records'] AS filas_añadidas
FROM "ventas$snapshots";

-- Ficheros de datos y su tamaño (para detectar ficheros pequeños)
SELECT partition, count(*) AS ficheros, sum(file_size_in_bytes) / 1048576 AS mb
FROM "ventas$files"
GROUP BY partition;
```

---

## 6. CTAS: tablas a partir de consultas

`CREATE TABLE AS SELECT` (**CTAS**) crea una tabla nueva con el resultado de una consulta. Es útil para precalcular agregados que se consultan muy a menudo. El siguiente ejemplo crea un resumen mensual en Parquet:

```sql
CREATE TABLE rgcenteno_abdan_tienda.resumen_mensual
WITH (format = 'PARQUET',
      write_compression = 'ZSTD',
      external_location = 's3://rgcenteno-abdan-datalake/curated/resumen_mensual/')
AS
SELECT date_trunc('month', fecha_venta) AS mes,
       nombre_categoria, provincia,
       sum(unidades) AS unidades, sum(importe) AS importe
FROM ventas
GROUP BY 1, 2, 3;
```

!!! warning "La ubicación de un CTAS debe estar vacía"
    Si la carpeta `external_location` contiene ficheros, la sentencia falla. Para regenerar el resumen hay que borrar la tabla (`DROP TABLE`) y **también** los ficheros de S3, porque borrar una tabla externa no borra sus datos.

---

## 7. Coste y buenas prácticas

Athena cobra por los **datos escaneados** en cada consulta, redondeados al megabyte y con un mínimo de 10 MB por consulta. Las sentencias DDL (`CREATE`, `ALTER`, `DROP`) y las consultas fallidas no se cobran; las canceladas, sí, por lo escaneado hasta la cancelación. Por eso las buenas prácticas para reducir coste coinciden con las de rendimiento:

| Práctica | Efecto |
| --- | --- |
| Usar formatos por columnas (Parquet, ORC) comprimidos | Se leen solo las columnas usadas y ocupan menos |
| Particionar por la columna de filtro habitual | Se leen solo las particiones necesarias |
| Evitar `SELECT *` | Se leen solo las columnas necesarias |
| Compactar los ficheros pequeños | Menos ficheros que abrir y menos metadatos (documento 9) |
| Limitar los datos por consulta en el grupo de trabajo | Una consulta mal escrita no puede escanear el lago entero |
| Precalcular agregados frecuentes (CTAS) | Los informes leen tablas pequeñas |

---

## 8. Ideas clave

- Athena consulta con SQL los datos de S3 descritos en el catálogo, sin servidores, y cobra por datos escaneados.
- El grupo de trabajo impone la ubicación y el cifrado de los resultados, limita los datos por consulta y publica métricas.
- Las tablas Iceberg admiten modificaciones transaccionales, particiones ocultas e instantáneas.
- La carga inicial de la tabla `ventas` se hace con `INSERT INTO … SELECT` (ELT).
- Las tablas `$snapshots` y `$files` permiten revisar las versiones y el tamaño de los ficheros de una tabla Iceberg.

---

## 9. Preguntas de autoevaluación

1. Una consulta sobre `raw_ventas` se cancela y el historial indica que se ha superado el límite de datos escaneados (*Bytes scanned limit was exceeded*). ¿Por qué ocurre y cómo se puede resolver sin aumentar el límite?

    ??? success "Solución"

        La consulta ha superado el límite de datos por consulta del grupo de trabajo (1 GB). Se resuelve leyendo menos datos: filtrando por las columnas de partición, seleccionando solo las columnas necesarias o consultando la tabla Iceberg en Parquet en lugar de los CSV en bruto.

2. ¿Por qué en la tabla `ventas` basta con filtrar por `fecha_venta` para leer solo un mes, mientras que en `raw_ventas` hay que filtrar por `anio` y `mes`?

    ??? success "Solución"

        `ventas` es una tabla Iceberg con partición oculta `month(fecha_venta)`: Iceberg sabe qué ficheros corresponden a cada mes y aplica el filtro sobre la columna real. En `raw_ventas`, las particiones son carpetas Hive cuyas columnas (`anio`, `mes`) son independientes de `fecha_venta`; el motor solo descarta carpetas cuando el filtro usa esas columnas.

3. Un usuario intenta guardar los resultados de sus consultas en su propio *bucket* y no lo consigue. ¿Qué configuración lo impide y por qué es deseable?

    ??? success "Solución"

        La opción **Anular la configuración del cliente** del grupo de trabajo, que impone la ubicación y el cifrado de los resultados. Es deseable porque los resultados pueden contener datos personales: así se garantiza que quedan en una ubicación controlada y cifrada.

4. ¿Qué operación se registra en `ventas$snapshots` tras la carga inicial? ¿Y tras un `DELETE` de las ventas de un cliente?

    ??? success "Solución"

        Tras la carga inicial, una instantánea con operación `append`. Tras el `DELETE`, una nueva instantánea con operación `delete` (o `overwrite`, según cómo se escriban los cambios). Cada escritura crea una versión nueva y las anteriores siguen consultables hasta que se expiran.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Consultas con parámetros y consultas guardadas"

    Las **consultas guardadas** (*saved queries*) almacenan el texto de una consulta en el grupo de trabajo. Las **instrucciones preparadas** (`PREPARE … FROM …` y `EXECUTE … USING …`) permiten reutilizar una consulta con valores distintos:

    ```sql
    PREPARE ventas_provincia FROM
    SELECT sum(importe) FROM ventas WHERE provincia = ? AND year(fecha_venta) = ?;

    EXECUTE ventas_provincia USING 'Ourense', 2026;
    ```

??? info "Reutilización de resultados"

    Athena puede **reutilizar el resultado** de una consulta idéntica ejecutada recientemente (opción *Reuse query results*, con una antigüedad máxima configurable). La consulta repetida no escanea datos y no se cobra. Es útil en cuadros de mando que repiten las mismas consultas.

---

## Referencias

- AWS. *What is Amazon Athena?* <https://docs.aws.amazon.com/athena/latest/ug/what-is.html>
- AWS. *Use workgroups to control query access and costs*. <https://docs.aws.amazon.com/athena/latest/ug/workgroups-manage-queries-control-costs.html>
- AWS. *Configure per-query and per-workgroup data usage controls*. <https://docs.aws.amazon.com/athena/latest/ug/workgroups-setting-control-limits-cloudwatch.html>
- AWS. *Create Iceberg tables* (Amazon Athena User Guide). <https://docs.aws.amazon.com/athena/latest/ug/querying-iceberg-creating-tables.html>
- AWS. *Query Iceberg table metadata*. <https://docs.aws.amazon.com/athena/latest/ug/querying-iceberg-table-metadata.html>
- AWS. *Create a table from query results (CTAS)*. <https://docs.aws.amazon.com/athena/latest/ug/ctas.html>
- AWS. *Amazon Athena pricing*. <https://aws.amazon.com/athena/pricing/>
- AWS. *Top 10 performance tuning tips for Amazon Athena* (AWS Big Data Blog). <https://aws.amazon.com/blogs/big-data/top-10-performance-tuning-tips-for-amazon-athena/>
