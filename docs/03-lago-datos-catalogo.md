# UD7 · 3. Organización del lago en S3 y AWS Glue Data Catalog

## 1. Introducción

Un lago de datos no es solo un *bucket* con ficheros: necesita una **organización** que separe los datos según su grado de elaboración y un **catálogo** que describa qué contiene cada carpeta, con qué columnas y en qué formato. Sin catálogo, cada motor tendría que adivinar la estructura de los ficheros; con él, Athena, Glue, Redshift Spectrum y Lake Formation comparten la misma definición de las tablas.

En este documento se crea el *bucket* del lago, se cargan los datos de ejemplo de la tienda, se define la base de datos del **AWS Glue Data Catalog** y se utiliza un **rastreador** para registrar automáticamente las tablas.

### Objetivos

- Organizar un lago de datos en zonas y con particiones tipo Hive.
- Crear una base de datos en el Glue Data Catalog.
- Configurar y ejecutar un rastreador que descubra el esquema de los ficheros.
- Interpretar la definición de una tabla del catálogo.

---

## 2. El *bucket* del lago de datos

### 2.1. Zonas

El lago se organiza en **zonas** (prefijos) según el grado de elaboración de los datos. En la unidad se usa un único *bucket*, `$username-abdan-datalake`, con estos prefijos:

| Prefijo | Contenido | Formato | Quién escribe |
| --- | --- | --- | --- |
| `raw/` | Datos en bruto tal como llegan de la fuente | CSV | El proceso de exportación de la tienda |
| `curated/` | Datos depurados y enriquecidos, listos para el análisis | Tablas Iceberg (Parquet) | Athena y el trabajo de Glue |
| `athena-resultados/` | Resultados de las consultas de Athena | CSV y metadatos | Athena |
| `glue/scripts/`, `glue/temp/` | Scripts y ficheros temporales de los trabajos de Glue | — | AWS Glue |

Separar las zonas tiene ventajas administrativas: cada una puede tener **permisos**, **reglas de ciclo de vida** y **clases de almacenamiento** distintas. Por ejemplo, los datos en bruto pueden pasar a una clase más barata a los pocos meses, mientras que los depurados se consultan a diario (documento 9).

!!! note "Nombres de los recursos"
    Los nombres de *bucket* son **únicos en todo S3**. Si `rgcenteno-abdan-datalake` ya existiera, se añadiría un sufijo (por ejemplo, el identificador de la cuenta), y se usaría ese nombre en el resto de los ejemplos.

### 2.2. Formatos y compresión

En la zona `raw/` se conservan los ficheros **sin modificar**, para poder reprocesarlos si una transformación tiene un error. En la zona `curated/` se usa **Parquet comprimido**, gestionado por Iceberg (documento 4). Como se vio en el documento 1, el formato por columnas reduce el volumen escaneado por cada consulta.

### 2.3. Particionado tipo Hive

**Particionar** consiste en repartir los ficheros de una tabla en carpetas según el valor de una o varias columnas. El convenio más extendido es el de **Apache Hive**, que codifica la columna y su valor en el nombre de la carpeta:

```text
s3://rgcenteno-abdan-datalake/raw/ventas/anio=2025/mes=01/ventas-2025-01.csv
s3://rgcenteno-abdan-datalake/raw/ventas/anio=2025/mes=02/ventas-2025-02.csv
...
s3://rgcenteno-abdan-datalake/raw/ventas/anio=2026/mes=11/ventas-2026-11.csv
```

Las columnas de partición (`anio`, `mes`) **no están dentro de los ficheros**: se deducen de la ruta. Cuando una consulta filtra por ellas (`WHERE anio = '2026' AND mes = '03'`), el motor lee **solo las carpetas que cumplen la condición** (*partition pruning*). Este mecanismo es la base del equilibrio entre información disponible y coste del criterio d), que se desarrolla en el documento 9.

!!! tip "Elegir la columna de partición"
    Se particiona por la columna por la que **se filtra casi siempre**, normalmente la fecha. Hay que evitar las columnas con demasiados valores distintos (por ejemplo, `id_cliente`): generarían miles de carpetas con ficheros diminutos, que ralentizan las consultas.

### 2.4. Creación del *bucket* y carga de los datos de ejemplo

Los datos de ejemplo están en [`datos/tienda-olap.zip`](datos/tienda-olap.zip). Contiene las ventas de enero de 2025 a noviembre de 2026 (un fichero por mes) y los maestros `producto`, `categoria` y `proveedor` de la base de datos `tienda`.

=== "Consola AWS"

    1. **S3 → Buckets → Crear bucket** (*Create bucket*). Región: **Europa (España) eu-south-2**.
    2. **Nombre del bucket**: `rgcenteno-abdan-datalake`. Mantener **Bloquear todo el acceso público** activado.
    3. Pulsar **Crear bucket**. El cifrado con una clave de KMS propia se configura en el documento 11.
    4. Dentro del *bucket*, crear la carpeta `raw/` y, dentro de ella, las carpetas `ventas/`, `producto/`, `categoria/` y `proveedor/`.
    5. En `raw/ventas/`, crear las carpetas `anio=2025/mes=01/` y siguientes y subir a cada una su fichero mensual con **Cargar** (*Upload*).

    Con 23 ficheros, la carga desde la consola es tediosa: es preferible la AWS CLI.

=== "AWS CLI"

    ```bash
    export AWS_REGION=eu-south-2 username=rgcenteno
    export BUCKET=$username-abdan-datalake

    aws s3 mb s3://$BUCKET --region $AWS_REGION
    ```

Los comandos de carga se ejecutan en el equipo donde se ha descomprimido el fichero (o en AWS CloudShell):

```bash
unzip tienda-olap.zip

# Maestros: una carpeta por tabla
for t in producto categoria proveedor; do
    aws s3 cp tienda-olap/maestros/$t.csv s3://$BUCKET/raw/$t/$t.csv
done

# Ventas: una partición por año y mes (anio=AAAA/mes=MM)
for f in tienda-olap/ventas/ventas-*.csv; do
    a=$(basename $f .csv | cut -d- -f2); m=$(basename $f .csv | cut -d- -f3)
    aws s3 cp $f s3://$BUCKET/raw/ventas/anio=$a/mes=$m/
done

aws s3 ls s3://$BUCKET/raw/ --recursive --human-readable --summarize | tail -3
```

!!! warning "Una carpeta por tabla"
    Cada tabla del catálogo se corresponde con **una carpeta**, y todos los ficheros de esa carpeta (y de sus subcarpetas de partición) deben tener el **mismo esquema**. Si se mezclan ficheros de `producto` y `categoria` en la misma carpeta, el rastreador no podrá asignarles una tabla coherente.

---

## 3. AWS Glue Data Catalog

El **AWS Glue Data Catalog** es un **repositorio de metadatos** regional y administrado, compatible con el *metastore* de Apache Hive. No almacena datos: almacena **descripciones** de los datos.

| Objeto | Qué describe | Ejemplo |
| --- | --- | --- |
| **Base de datos** | Agrupación lógica de tablas | `rgcenteno_abdan_tienda` |
| **Tabla** | Ubicación en S3, columnas y tipos, formato, serializador (*SerDe*) y columnas de partición | `raw_ventas` |
| **Partición** | Valores de partición y su carpeta | `anio=2025`, `mes=01` |
| **Conexión** | Datos para acceder a un origen JDBC o de red | (no se usa en la unidad) |

Cada cuenta tiene **un catálogo por región**. Lo utilizan Athena, los trabajos de Glue, Redshift Spectrum, Amazon EMR y Lake Formation, que se apoya en él para conceder permisos por base de datos, tabla y columna (documento 12).

!!! warning "Nombres en el catálogo: guion bajo, no guion"
    Athena y Spark tratan el guion (`-`) como un operador de resta. Una base de datos llamada `rgcenteno-abdan-tienda` obligaría a escribir siempre `"rgcenteno-abdan-tienda"` entre comillas en SQL. Por eso, **en el catálogo** la convención de nombres se escribe con guion bajo: `rgcenteno_abdan_tienda`. El resto de los recursos (*bucket*, rastreador, trabajos, grupo de trabajo de Redshift…) mantienen el formato `$username-abdan-<recurso>`.

=== "Consola AWS"

    1. **AWS Glue → Data Catalog → Bases de datos** (*Databases*) → **Agregar base de datos** (*Add database*).
    2. **Nombre**: `rgcenteno_abdan_tienda`.
    3. **Ubicación** (*Location*), opcional: `s3://rgcenteno-abdan-datalake/`.
    4. Pulsar **Crear base de datos**.

=== "AWS CLI"

    ```bash
    export GLUE_DB=${username}_abdan_tienda

    aws glue create-database --database-input \
        "{\"Name\":\"$GLUE_DB\",\"LocationUri\":\"s3://$BUCKET/\"}"

    aws glue get-database --name $GLUE_DB
    ```

---

## 4. Rastreadores

Las tablas pueden crearse a mano (con `CREATE EXTERNAL TABLE` en Athena o desde la consola de Glue), pero lo habitual con datos en bruto es usar un **rastreador** (*crawler*). Un rastreador:

1. Recorre las rutas de S3 indicadas.
2. Aplica **clasificadores** para reconocer el formato (CSV, JSON, Parquet…) y deducir las columnas y sus tipos.
3. Detecta las **particiones** a partir de las carpetas `columna=valor`.
4. Crea o actualiza las tablas y particiones en la base de datos del catálogo.

| Opción | Valor en la unidad | Comentario |
| --- | --- | --- |
| Origen de datos | `s3://$BUCKET/raw/` | Una tabla por carpeta de primer nivel |
| Rol IAM | `ABDAN-Glue` | Rol común: lectura del lago y escritura en el catálogo |
| Base de datos de destino | `rgcenteno_abdan_tienda` | |
| Prefijo de las tablas | `raw_` | Distingue las tablas en bruto de las depuradas |
| Programación | Bajo demanda | Se puede programar (expresión cron) |
| Rastreo de las carpetas | **Rastrear solo las subcarpetas nuevas** (*Crawl new sub-folders only*) | En las ejecuciones siguientes solo lee las particiones nuevas, lo que reduce tiempo y coste |

=== "Consola AWS"

    1. **AWS Glue → Data Catalog → Rastreadores** (*Crawlers*) → **Crear rastreador** (*Create crawler*).
    2. **Nombre**: `rgcenteno-abdan-crawler-raw`. **Siguiente**.
    3. **Agregar un origen de datos** (*Add a data source*): **S3**, ruta `s3://rgcenteno-abdan-datalake/raw/`. En **Rastreos posteriores** (*Subsequent crawler runs*), elegir **Rastrear solo las subcarpetas nuevas**. **Siguiente**.
    4. **Rol de IAM existente**: `ABDAN-Glue`. **Siguiente**.
    5. **Base de datos de destino**: `rgcenteno_abdan_tienda`. **Prefijo de nombre de tabla**: `raw_`. **Programación**: **Bajo demanda** (*On demand*).
    6. **Crear rastreador** y, a continuación, **Ejecutar rastreador** (*Run crawler*).

=== "AWS CLI"

    ```bash
    ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

    aws glue create-crawler \
        --name $username-abdan-crawler-raw \
        --role arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Glue \
        --database-name $GLUE_DB \
        --table-prefix raw_ \
        --targets "{\"S3Targets\":[{\"Path\":\"s3://$BUCKET/raw/\"}]}" \
        --recrawl-policy RecrawlBehavior=CRAWL_NEW_FOLDERS_ONLY \
        --schema-change-policy UpdateBehavior=LOG,DeleteBehavior=LOG

    aws glue start-crawler --name $username-abdan-crawler-raw

    # Esperar a que el estado vuelva a READY y consultar el resultado
    aws glue get-crawler --name $username-abdan-crawler-raw \
        --query "Crawler.{Estado:State,Ultima:LastCrawl.Status}"
    ```

Con `CRAWL_NEW_FOLDERS_ONLY`, la política de cambios de esquema debe ser `LOG`: el rastreador no modifica el esquema de las tablas existentes, solo añade las particiones nuevas.

### 4.1. Resultado

Tras la ejecución, la base de datos contiene cuatro tablas:

| Tabla | Ubicación | Particiones |
| --- | --- | --- |
| `raw_ventas` | `s3://…/raw/ventas/` | `anio`, `mes` (23 particiones) |
| `raw_producto` | `s3://…/raw/producto/` | — |
| `raw_categoria` | `s3://…/raw/categoria/` | — |
| `raw_proveedor` | `s3://…/raw/proveedor/` | — |

=== "Consola AWS"

    1. **AWS Glue → Data Catalog → Tablas** (*Tables*) → `raw_ventas`.
    2. Revisar el **Esquema** (*Schema*): columnas, tipos y las dos claves de partición.
    3. En la pestaña **Particiones** (*Partitions*), comprobar que aparecen las 23 combinaciones de año y mes.

=== "AWS CLI"

    ```bash
    aws glue get-tables --database-name $GLUE_DB --query "TableList[].Name"

    aws glue get-table --database-name $GLUE_DB --name raw_ventas \
        --query "Table.{Columnas:StorageDescriptor.Columns,Particiones:PartitionKeys,Formato:Parameters.classification}"

    aws glue get-partitions --database-name $GLUE_DB --table-name raw_ventas \
        --query "length(Partitions)"
    ```

!!! info "Tipos deducidos"
    El rastreador deduce los tipos a partir de una muestra. Es habitual que una fecha en CSV quede como `string` o que las columnas de partición se registren como `string`. No es un error: la conversión a los tipos definitivos (`timestamp`, `decimal`) se hace al transformar los datos a la zona `curated/` (documentos 4 y 5). Lo que nunca debe hacerse es editar a mano una tabla `raw_*` y volver a ejecutar el rastreador con una política que la sobrescriba.

---

## 5. Ideas clave

- El lago se organiza en zonas: `raw/` conserva los datos originales y `curated/` los datos listos para el análisis.
- Las particiones tipo Hive (`columna=valor`) permiten leer solo las carpetas necesarias.
- El Glue Data Catalog guarda metadatos (bases de datos, tablas y particiones), no datos. Es regional y lo comparten todos los motores.
- En el catálogo, los nombres usan guion bajo: `rgcenteno_abdan_tienda`.
- Un rastreador deduce el esquema y las particiones; en las ejecuciones siguientes puede limitarse a las carpetas nuevas.

---

## 6. Preguntas de autoevaluación

1. El mes que viene se subirá el fichero de diciembre a `raw/ventas/anio=2026/mes=12/`. ¿Aparecerán esas ventas en las consultas sobre `raw_ventas` sin hacer nada más?

    ??? success "Solución"

        No. La tabla está particionada y el catálogo solo conoce las particiones registradas. Hay que volver a ejecutar el rastreador (que, con «Rastrear solo las subcarpetas nuevas», añadirá solo la nueva partición), registrar la partición a mano (`ALTER TABLE … ADD PARTITION` en Athena) o usar la proyección de particiones (documento 9).

2. ¿Por qué no conviene particionar `raw_ventas` por `id_cliente`?

    ??? success "Solución"

        Porque hay miles de clientes distintos: se generarían miles de carpetas con ficheros muy pequeños. Cada consulta tendría que abrir muchos ficheros y el catálogo tendría miles de particiones, lo que degrada el rendimiento. Se particiona por columnas con pocos valores distintos y por las que se filtra casi siempre, como la fecha.

3. Un compañero ha creado la base de datos `rgcenteno-abdan-tienda` y no consigue ejecutar `SELECT * FROM rgcenteno-abdan-tienda.raw_ventas` en Athena. ¿Por qué?

    ??? success "Solución"

        Athena interpreta los guiones como operadores de resta. Habría que escribir `"rgcenteno-abdan-tienda".raw_ventas`. Por eso en el catálogo se usa la convención con guion bajo: `rgcenteno_abdan_tienda`.

4. ¿Qué diferencia hay entre borrar la tabla `raw_ventas` del catálogo y borrar la carpeta `raw/ventas/` del *bucket*?

    ??? success "Solución"

        Borrar la tabla del catálogo elimina solo los metadatos: los ficheros siguen en S3 y la tabla puede volver a crearse. Borrar la carpeta elimina los datos; la tabla seguiría existiendo en el catálogo, pero las consultas no devolverían filas.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Clasificadores personalizados"

    Si los ficheros no siguen un formato estándar (por ejemplo, un CSV separado por `;` sin cabecera, o un registro con un patrón propio), el rastreador puede usar un **clasificador personalizado**: de tipo CSV (delimitador, comillas, cabecera), JSON (ruta JSONPath), XML (etiqueta de fila) o Grok (expresión de patrones). Los clasificadores personalizados se prueban antes que los integrados.

    ```bash
    aws glue create-classifier --csv-classifier \
        "Name=$username-abdan-csv-pyc,Delimiter=;,QuoteSymbol=\",ContainsHeader=PRESENT"
    ```

??? info "Crear una tabla sin rastreador"

    Cuando el esquema se conoce de antemano, la tabla puede definirse directamente en Athena. Es lo que se hace en los entornos con IaC, para que el esquema no dependa de una muestra:

    ```sql
    CREATE EXTERNAL TABLE rgcenteno_abdan_tienda.raw_categoria (
        id_categoria     int,
        nombre_categoria string,
        id_padre         int)
    ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
    LOCATION 's3://rgcenteno-abdan-datalake/raw/categoria/'
    TBLPROPERTIES ('skip.header.line.count'='1');
    ```

---

## Referencias

- AWS. *Data Catalog and crawlers in AWS Glue*. <https://docs.aws.amazon.com/glue/latest/dg/catalog-and-crawler.html>
- AWS. *Using crawlers to populate the Data Catalog*. <https://docs.aws.amazon.com/glue/latest/dg/add-crawler.html>
- AWS. *Scheduling incremental crawls for adding new partitions*. <https://docs.aws.amazon.com/glue/latest/dg/incremental-crawls.html>
- AWS. *Defining and managing classifiers*. <https://docs.aws.amazon.com/glue/latest/dg/add-classifier.html>
- AWS. *Partitioning data in Athena*. <https://docs.aws.amazon.com/athena/latest/ug/partitions.html>
- AWS. *Names for tables, databases, and columns* (Amazon Athena User Guide). <https://docs.aws.amazon.com/athena/latest/ug/tables-databases-columns-names.html>
- AWS. *Bucket naming rules* (Amazon S3 User Guide). <https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html>
