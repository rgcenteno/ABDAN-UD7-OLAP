# UD7 · 9. Retención, particionado y compactación

## 1. Introducción

Un sistema analítico acumula datos sin descanso: cada mes llegan nuevas ventas, cada escritura en una tabla Iceberg crea una versión, cada consulta de Athena deja un fichero de resultados y cada carga puede generar ficheros pequeños. Si no se administra, el sistema se vuelve **más caro y más lento** con el tiempo.

El criterio d) del RA7 pide configurar la **retención**, el **particionado** y la **compactación** de los datos, asignando los parámetros del sistema OLAP, para **mantener el equilibrio entre la información disponible para el análisis y el coste de almacenamiento**. Este documento reúne esos parámetros para el lago (S3, Glue, Athena, Iceberg) y para el almacén (Redshift).

### Objetivos

- Configurar la proyección de particiones de una tabla Hive.
- Detectar y compactar los ficheros pequeños de una tabla Iceberg.
- Fijar la retención de las instantáneas de Iceberg y eliminar los ficheros huérfanos.
- Definir reglas de ciclo de vida de S3 para cada zona del lago.
- Aplicar la retención y el mantenimiento en Redshift.

---

## 2. El equilibrio entre información disponible y coste

Cada decisión de este documento tiene un efecto sobre lo que se puede analizar y sobre lo que se paga:

| Decisión | Más información disponible | Menos coste |
| --- | --- | --- |
| Retención de las instantáneas de Iceberg | Se puede consultar o restaurar la tabla de hace semanas | Menos ficheros antiguos en S3 |
| Retención de los datos en bruto | Se pueden reprocesar meses antiguos | Menos almacenamiento, o almacenamiento en clases más baratas |
| Datos en Redshift | Informes rápidos sobre más historia | Menos almacenamiento gestionado; el histórico se lee del lago con Spectrum |
| Particionado y compactación | — | Cada consulta lee menos datos y menos ficheros (menos coste en Athena, menos RPU en Redshift) |

El particionado y la compactación no reducen la información disponible: solo hacen que consultarla sea más barato. La retención, en cambio, **elimina** información o la hace más lenta de recuperar, por lo que sus valores deben justificarse con los requisitos del negocio (por ejemplo, «se analizan los dos últimos años; el resto solo se conserva por obligación legal»).

---

## 3. Particionado

### 3.1. Particiones en las tablas del lago

En el documento 3 se vio el particionado tipo Hive (`raw/ventas/anio=…/mes=…/`) y en el documento 4 la partición oculta de Iceberg (`PARTITIONED BY (month(fecha_venta))`). Para elegir la granularidad de la partición se aplican dos reglas:

- **Tamaño de los ficheros de cada partición:** lo ideal es que cada partición contenga ficheros de **decenas a cientos de MB**. Particiones diarias con unos pocos KB cada una producen el problema de los ficheros pequeños.
- **Filtro habitual de las consultas:** si los informes son mensuales, particionar por día no aporta nada y multiplica el número de particiones.

Con unas 3000 ventas al mes (unos pocos cientos de KB en Parquet), particionar por **mes** es suficiente; incluso por año sería razonable. En un sistema con millones de ventas diarias, la partición por día sería la adecuada.

### 3.2. Proyección de particiones

En una tabla Hive, cada partición nueva debe registrarse en el catálogo (con el rastreador o con `ALTER TABLE ADD PARTITION`). La **proyección de particiones** evita ese paso: se declaran en las propiedades de la tabla los valores posibles de cada columna de partición y la plantilla de la ruta, y Athena **calcula** las particiones al consultar, sin leerlas del catálogo.

```sql
ALTER TABLE raw_ventas SET TBLPROPERTIES (
  'projection.enabled'        = 'true',
  'projection.anio.type'      = 'integer',
  'projection.anio.range'     = '2025,2030',
  'projection.mes.type'       = 'integer',
  'projection.mes.range'      = '1,12',
  'projection.mes.digits'     = '2',
  'storage.location.template' = 's3://rgcenteno-abdan-datalake/raw/ventas/anio=${anio}/mes=${mes}/'
);
```

Desde ese momento, el fichero de un mes nuevo es consultable en Athena en cuanto se sube, sin ejecutar el rastreador. La proyección es una configuración de **Athena**: los trabajos de Glue y Redshift Spectrum siguen usando las particiones registradas en el catálogo, por lo que el rastreador se mantiene en el flujo mensual del documento 5.

!!! tip "¿Cuándo usar la proyección?"
    Es especialmente útil cuando hay **muchas particiones** (por ejemplo, por día y por hora) y registrar o leer sus metadatos ralentiza las consultas, o cuando los datos llegan con frecuencia y no se quiere depender de un rastreador.

### 3.3. Redshift: claves de ordenación en lugar de particiones

Redshift no tiene particiones: su equivalente es la **clave de ordenación**. Con `SORTKEY (fecha_venta)`, los mapas de zona permiten que una consulta de un mes lea solo los bloques de ese mes (documento 7). Para que siga siendo eficaz, la tabla debe mantenerse **ordenada** (apartado 6).

---

## 4. Compactación

### 4.1. El problema de los ficheros pequeños

Cada escritura en una tabla Iceberg (un `INSERT`, un `MERGE`, un `DELETE`) crea ficheros nuevos. Con cargas frecuentes y pequeñas, una partición puede acabar con decenas o cientos de ficheros de pocos KB. Para el motor, abrir un fichero tiene un coste fijo (petición a S3, lectura del pie de Parquet, planificación), así que **muchos ficheros pequeños son mucho más lentos que pocos ficheros grandes con los mismos datos**. Además, los `DELETE` y `UPDATE` generan **ficheros de borrado** que el motor debe aplicar al leer.

Los ficheros de cada partición se revisan con la tabla de metadatos `$files`:

```sql
SELECT partition, count(*) AS ficheros,
       round(avg(file_size_in_bytes) / 1024) AS kb_medio,
       sum(record_count) AS filas
FROM "ventas$files"
GROUP BY partition
ORDER BY ficheros DESC;
```

### 4.2. Compactación con Athena: `OPTIMIZE`

La **compactación** reescribe los ficheros pequeños de una partición en ficheros de mayor tamaño y aplica los ficheros de borrado. En Athena se realiza con `OPTIMIZE … REWRITE DATA USING BIN_PACK`, que puede limitarse a las particiones afectadas con `WHERE`:

```sql
-- Compactar solo el último trimestre
OPTIMIZE ventas REWRITE DATA USING BIN_PACK
WHERE fecha_venta >= TIMESTAMP '2026-09-01';
```

`OPTIMIZE` crea una nueva instantánea con los ficheros compactados. **Los ficheros antiguos no se borran**: siguen referenciados por las instantáneas anteriores hasta que estas expiran (apartado 5.1).

Dos propiedades de la tabla deciden qué ficheros se reescriben:

| Propiedad | Valor predeterminado | Efecto |
| --- | --- | --- |
| `optimize_rewrite_data_file_threshold` | 5 | Número mínimo de ficheros de datos que deben necesitar optimización para que se reescriban |
| `optimize_rewrite_delete_file_threshold` | 2 | Número mínimo de ficheros de borrado asociados a un fichero de datos para que se reescriba |

### 4.3. Optimizadores automáticos del Data Catalog

En las regiones donde están disponibles, el Glue Data Catalog ofrece **optimizadores de tabla** para Iceberg que se activan por tabla (o para todo el catálogo) y se ejecutan solos en segundo plano: **compactación** (estrategias *binpack*, *sort* y *Z-order*), **retención de instantáneas** y **borrado de ficheros huérfanos**. Necesitan un rol IAM con permisos sobre la tabla y su ubicación.

!!! warning "No disponibles en `eu-south-2`"
    Los optimizadores automáticos de tablas **no están disponibles en la región Europa (España)** (consultado en diciembre de 2026). En la unidad, la compactación y la retención se configuran con las propiedades de la tabla y se ejecutan con `OPTIMIZE` y `VACUUM` (Athena) o con los procedimientos de Iceberg dentro del trabajo de Glue (apartado 5.2). Si en el futuro se publican en la región, la consola de Glue mostrará la pestaña **Optimización de tablas** (*Table optimization*) en cada tabla Iceberg.

---

## 5. Retención

### 5.1. Instantáneas de Iceberg: `VACUUM`

Cada instantánea de una tabla Iceberg permite consultar la tabla tal como estaba (*time travel*, documento 10), pero mantiene vivos en S3 los ficheros que esa versión referencia. La **expiración de instantáneas** elimina las versiones antiguas y, con ellas, los ficheros que ya no usa ninguna versión vigente. En Athena se realiza con `VACUUM`, que también borra los **ficheros huérfanos** (ficheros en la carpeta de la tabla que no referencia ninguna instantánea, por ejemplo tras una escritura fallida).

`VACUUM` se rige por tres propiedades de la tabla:

| Propiedad | Valor predeterminado | Efecto |
| --- | --- | --- |
| `vacuum_max_snapshot_age_seconds` | 432000 (5 días) | Las instantáneas más antiguas se eliminan. También es la antigüedad mínima de un fichero huérfano para borrarlo |
| `vacuum_min_snapshots_to_keep` | 1 | Número mínimo de instantáneas que se conservan aunque sean antiguas |
| `vacuum_max_metadata_files_to_keep` | 100 | Número de ficheros de metadatos antiguos que se conservan |

Para la tienda se decide conservar **14 días** de versiones (dos semanas para detectar y deshacer un error de carga) y al menos las **5** últimas:

```sql
ALTER TABLE ventas SET TBLPROPERTIES (
  'vacuum_max_snapshot_age_seconds' = '1209600',   -- 14 días
  'vacuum_min_snapshots_to_keep'    = '5'
);

VACUUM ventas;

-- Comprobación: solo quedan las instantáneas dentro de la retención
SELECT committed_at, operation FROM "ventas$snapshots" ORDER BY committed_at;
```

!!! danger "La retención limita la recuperación"
    Tras `VACUUM`, ya no es posible consultar ni restaurar las versiones expiradas. Si un error en los datos se detecta pasados 14 días, el *time travel* no sirve: habrá que recurrir a los datos en bruto de `raw/` o a las copias del documento 10. El periodo de retención de las instantáneas es, por tanto, una decisión de **recuperabilidad**, no solo de coste.

!!! warning "Permiso de borrado"
    `VACUUM` necesita el permiso `s3:DeleteObject` sobre la carpeta de la tabla. Sin él, la sentencia termina correctamente pero **no borra ningún fichero**.

### 5.2. Automatizar el mantenimiento en el trabajo de Glue

Como en `eu-south-2` no hay optimizadores automáticos, el mantenimiento puede añadirse **al final del trabajo ETL mensual** con los procedimientos de Iceberg para Spark, justo antes de `job.commit()`. Así, cada carga deja la tabla compactada y con la retención aplicada:

```python
# Compactación de los ficheros pequeños
spark.sql(f"CALL glue_catalog.system.rewrite_data_files(table => '{db}.ventas')")

# Expiración de las instantáneas anteriores a 14 días, conservando al menos 5
spark.sql(f"""CALL glue_catalog.system.expire_snapshots(
    table => '{db}.ventas',
    older_than => current_timestamp() - INTERVAL 14 DAYS,
    retain_last => 5)""")

# Borrado de los ficheros huérfanos de más de 3 días
spark.sql(f"""CALL glue_catalog.system.remove_orphan_files(
    table => '{db}.ventas',
    older_than => current_timestamp() - INTERVAL 3 DAYS)""")
```

El rol del trabajo (`ABDAN-Glue`) debe poder borrar objetos en `curated/`. Las operaciones de mantenimiento alargan la ejecución: hay que tenerlo en cuenta al interpretar su duración (documento 6).

### 5.3. Ciclo de vida de S3

Las **reglas de ciclo de vida** de S3 cambian la clase de almacenamiento de los objetos o los eliminan según su antigüedad. Se aplican **por prefijo**, por lo que cada zona del lago tiene su propia política:

| Prefijo | Regla | Justificación |
| --- | --- | --- |
| `raw/` | Pasar a **S3 Glacier Instant Retrieval** a los 90 días; eliminar a los 5 años | Los CSV se usan al cargarlos; después solo para reprocesar. Glacier Instant Retrieval sigue siendo legible por Athena y Glue con latencia de milisegundos |
| `athena-resultados/` | Eliminar a los 7 días | Los resultados de las consultas son temporales |
| `glue/temp/` | Eliminar a los 7 días | Ficheros temporales de los trabajos |
| `curated/` | **Ninguna** | La retención de las tablas Iceberg la gestiona Iceberg (`VACUUM`) |

!!! danger "Nunca reglas de expiración en las tablas Iceberg"
    Una regla de ciclo de vida que elimine objetos en `curated/` borraría ficheros que **siguen referenciados** por la instantánea actual y dejaría la tabla inutilizable. La retención de una tabla Iceberg se configura siempre con sus propias propiedades.

=== "Consola AWS"

    1. **S3 → Buckets → `rgcenteno-abdan-datalake` → pestaña Administración** (*Management*) → **Crear regla de ciclo de vida**.
    2. **Nombre**: `raw-archivo`. **Ámbito**: **Limitar el ámbito con filtros**, prefijo `raw/`.
    3. **Acciones**: **Mover versiones actuales de objetos entre clases de almacenamiento** → **Glacier Instant Retrieval** a los 90 días; **Vencer las versiones actuales de objetos** a los 1825 días. **Crear regla**.
    4. Repetir con la regla `temporales` para el prefijo `athena-resultados/` (vencimiento a los 7 días) y otra igual para `glue/temp/`.

=== "AWS CLI"

    ```bash
    cat > ciclo-vida.json <<'EOF'
    {
      "Rules": [
        { "ID": "raw-archivo", "Status": "Enabled",
          "Filter": { "Prefix": "raw/" },
          "Transitions": [ { "Days": 90, "StorageClass": "GLACIER_IR" } ],
          "Expiration": { "Days": 1825 } },
        { "ID": "athena-resultados", "Status": "Enabled",
          "Filter": { "Prefix": "athena-resultados/" },
          "Expiration": { "Days": 7 } },
        { "ID": "glue-temp", "Status": "Enabled",
          "Filter": { "Prefix": "glue/temp/" },
          "Expiration": { "Days": 7 } }
      ]
    }
    EOF
    aws s3api put-bucket-lifecycle-configuration --bucket $BUCKET \
        --lifecycle-configuration file://ciclo-vida.json

    aws s3api get-bucket-lifecycle-configuration --bucket $BUCKET
    ```

!!! info "Clases que Athena no puede leer"
    Athena y Glue **no leen** directamente los objetos en **S3 Glacier Flexible Retrieval** ni **S3 Glacier Deep Archive**: hay que restaurarlos antes. Por eso para datos que todavía pueden consultarse se elige Glacier Instant Retrieval o S3 Standard-IA.

### 5.4. Retención en Redshift

En el almacén conviene conservar solo la historia que los informes consultan con frecuencia, porque el almacenamiento gestionado cuesta más que S3. El resto se consulta en el lago con Spectrum. Para la tienda se decide mantener en `dw.ventas` los **24 últimos meses**:

```sql
-- El histórico ya está en la tabla Iceberg del lago: basta con borrarlo del almacén
DELETE FROM dw.ventas
WHERE fecha_venta < dateadd(month, -24, date_trunc('month', getdate()));
```

Si los datos solo existieran en Redshift, antes de borrarlos se exportarían al lago con `UNLOAD` (documento 8). La retención de las **instantáneas** de Redshift se trata en el documento 10.

---

## 6. Mantenimiento en Redshift: `VACUUM` y `ANALYZE`

Un `DELETE` en Redshift solo **marca** las filas como borradas, y las filas insertadas después de una carga pueden quedar fuera de orden. Dos operaciones devuelven la tabla a su estado óptimo:

| Operación | Qué hace | Automatización |
| --- | --- | --- |
| `VACUUM DELETE ONLY` | Recupera el espacio de las filas borradas | Redshift ejecuta automáticamente *vacuum delete* en segundo plano |
| `VACUUM SORT ONLY` | Reordena las filas según la clave de ordenación | *Vacuum sort* automático en segundo plano |
| `VACUUM FULL` | Ambas cosas | Manual |
| `ANALYZE` | Actualiza las estadísticas que usa el optimizador | *Analyze* automático |

El mantenimiento automático se ejecuta en los periodos de poca actividad. Tras una operación masiva (como el `DELETE` anterior) puede lanzarse manualmente para no esperar:

```sql
VACUUM DELETE ONLY dw.ventas;
ANALYZE dw.ventas;

-- Estado de la tabla: porcentaje sin ordenar, filas y tamaño en bloques de 1 MB
SELECT "table", unsorted, tbl_rows, size AS mb, stats_off
FROM svv_table_info
WHERE schema = 'dw';
```

Un valor alto de `unsorted` (porcentaje de filas fuera de orden) reduce la eficacia de los mapas de zona; un valor alto de `stats_off` indica estadísticas desactualizadas.

---

## 7. Resumen de parámetros

| Ámbito | Parámetro | Valor en la unidad |
| --- | --- | --- |
| Tabla Iceberg `ventas` | Partición | `month(fecha_venta)` |
| Tabla Iceberg `ventas` | `vacuum_max_snapshot_age_seconds` / `vacuum_min_snapshots_to_keep` | 1209600 (14 días) / 5 |
| Tabla Iceberg `ventas` | Compactación | `OPTIMIZE … BIN_PACK` o `rewrite_data_files` mensual |
| Tabla Hive `raw_ventas` | Proyección de particiones | `anio` 2025–2030, `mes` 01–12 |
| *Bucket* del lago | Ciclo de vida de `raw/` | Glacier Instant Retrieval a los 90 días; eliminación a los 5 años |
| *Bucket* del lago | Ciclo de vida de `athena-resultados/` y `glue/temp/` | Eliminación a los 7 días |
| Redshift `dw.ventas` | Retención | 24 meses |
| Redshift `dw.ventas` | Ordenación | `SORTKEY (fecha_venta)`, *vacuum* y *analyze* automáticos |

---

## 8. Ideas clave

- El particionado y la compactación abaratan las consultas sin perder información; la retención elimina información y debe justificarse.
- La proyección de particiones permite a Athena consultar particiones nuevas sin registrarlas.
- Los ficheros pequeños degradan el rendimiento: se detectan con `$files` y se compactan con `OPTIMIZE` o `rewrite_data_files`.
- `VACUUM` en Athena expira instantáneas y borra huérfanos según las propiedades de la tabla; la retención de versiones limita la recuperación.
- Las reglas de ciclo de vida de S3 se aplican por zona y **nunca** a las carpetas de las tablas Iceberg.
- En `eu-south-2` no hay optimizadores automáticos de Iceberg: el mantenimiento se programa en el trabajo de Glue.

---

## 9. Preguntas de autoevaluación

1. Tras ejecutar `OPTIMIZE` sobre `ventas`, el espacio ocupado en `curated/ventas/` **aumenta**. ¿Es un error?

    ??? success "Solución"

        No. `OPTIMIZE` escribe ficheros nuevos compactados, pero los antiguos siguen referenciados por las instantáneas anteriores. El espacio se libera cuando esas instantáneas expiran con `VACUUM` (o `expire_snapshots`) según la retención configurada.

2. Un compañero propone una regla de ciclo de vida que elimine los objetos de `curated/` con más de 30 días para ahorrar espacio. ¿Qué ocurriría?

    ??? success "Solución"

        Se borrarían ficheros de datos que la instantánea actual de la tabla Iceberg sigue utilizando (por ejemplo, los de los meses antiguos, que no se reescriben). La tabla quedaría corrupta: las consultas fallarían al no encontrar ficheros. La retención de Iceberg se gestiona con las propiedades de `VACUUM`, no con el ciclo de vida de S3.

3. La dirección pide poder deshacer cualquier carga errónea durante el último mes. ¿Qué parámetro cambiarías y qué efecto tiene en el coste?

    ??? success "Solución"

        `vacuum_max_snapshot_age_seconds` a 2592000 (30 días) y ajustar `retain_last`/`older_than` en el mantenimiento de Glue. Se conservan más versiones y, con ellas, los ficheros que referencian (incluidos los sustituidos por las compactaciones), por lo que aumenta el almacenamiento en S3.

4. ¿Por qué los ficheros de `raw/` se mueven a Glacier Instant Retrieval y no a Glacier Deep Archive, que es más barata?

    ??? success "Solución"

        Porque los datos en bruto pueden necesitarse para reprocesar o para consultas puntuales con Athena o Glue, que no leen directamente Glacier Flexible Retrieval ni Deep Archive (habría que restaurarlos antes, con horas de espera). Glacier Instant Retrieval es más barata que Standard y sigue siendo legible en milisegundos.

5. Después de borrar en Redshift las ventas de hace más de 24 meses, el tamaño de la tabla en `svv_table_info` no disminuye. ¿Por qué? ¿Qué harías?

    ??? success "Solución"

        `DELETE` solo marca las filas como borradas; el espacio se recupera con *vacuum delete*. Redshift lo ejecuta automáticamente en segundo plano, pero puede lanzarse `VACUUM DELETE ONLY dw.ventas` para no esperar.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Activar los optimizadores en una región compatible"

    En una región con soporte (por ejemplo, Irlanda), la compactación automática se activa por tabla con un rol que pueda leer y escribir la ubicación de la tabla y modificar el catálogo:

    === "Consola AWS"

        1. **AWS Glue → Data Catalog → Tablas** → tabla Iceberg → pestaña **Optimización de tablas** → **Habilitar optimización**.
        2. Elegir **Compactación**, **Retención de instantáneas** y **Eliminación de archivos huérfanos**, el rol IAM y, si se desea, los valores de retención. **Habilitar**.

    === "AWS CLI"

        ```bash
        aws glue create-table-optimizer --catalog-id $ACCOUNT_ID \
            --database-name $GLUE_DB --table-name ventas --type compaction \
            --table-optimizer-configuration \
            "{\"roleArn\":\"arn:aws:iam::$ACCOUNT_ID:role/<rol-optimizador>\",\"enabled\":true}"
        ```

??? info "Estrategias de compactación *sort* y *Z-order*"

    Además de *bin-packing* (agrupar ficheros pequeños sin cambiar el orden de las filas), la compactación puede **ordenar** las filas por una o varias columnas (*sort*) o intercalar varias columnas (*Z-order*). Así, los mínimos y máximos de cada fichero son más selectivos y las consultas que filtran por esas columnas descartan más ficheros. En Spark: `rewrite_data_files(table => …, strategy => 'sort', sort_order => 'zorder(provincia, canal)')`.

---

## Referencias

- AWS. *Optimize Iceberg tables* (Amazon Athena User Guide). <https://docs.aws.amazon.com/athena/latest/ug/querying-iceberg-data-optimization.html>
- AWS. *OPTIMIZE*. <https://docs.aws.amazon.com/athena/latest/ug/optimize-statement.html>
- AWS. *VACUUM* (Amazon Athena). <https://docs.aws.amazon.com/athena/latest/ug/vacuum-statement.html>
- AWS. *Create Iceberg tables* (propiedades de tabla y valores predeterminados). <https://docs.aws.amazon.com/athena/latest/ug/querying-iceberg-creating-tables.html>
- AWS. *Use partition projection with Amazon Athena*. <https://docs.aws.amazon.com/athena/latest/ug/partition-projection.html>
- AWS. *Optimizing Iceberg tables* (AWS Glue). <https://docs.aws.amazon.com/glue/latest/dg/table-optimizers.html>
- AWS. *Supported Regions for table optimizers*. <https://docs.aws.amazon.com/glue/latest/dg/regions-optimizers.html>
- AWS. *Considerations and limitations* (optimizadores: ubicaciones compartidas y reglas de ciclo de vida). <https://docs.aws.amazon.com/glue/latest/dg/optimizer-notes.html>
- Apache Iceberg. *Spark Procedures*. <https://iceberg.apache.org/docs/latest/spark-procedures/>
- AWS. *Managing the lifecycle of objects* (Amazon S3). <https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lifecycle-mgmt.html>
- AWS. *Query restored Amazon S3 Glacier objects* (Amazon Athena). <https://docs.aws.amazon.com/athena/latest/ug/querying-glacier.html>
- AWS. *Vacuuming tables* (Amazon Redshift). <https://docs.aws.amazon.com/redshift/latest/dg/t_Reclaiming_storage_space202.html>
- AWS. *SVV_TABLE_INFO*. <https://docs.aws.amazon.com/redshift/latest/dg/r_SVV_TABLE_INFO.html>
