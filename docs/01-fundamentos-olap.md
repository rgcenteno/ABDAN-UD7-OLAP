# UD7 · 1. OLTP y OLAP: almacenes y lagos de datos

## 1. Introducción

En las unidades anteriores se han administrado bases de datos cuya misión es **registrar las operaciones del negocio**: altas de productos, pedidos o cambios de stock. Estas bases de datos responden muy rápido a muchas operaciones pequeñas, pero no están pensadas para responder preguntas como *«¿qué categoría ha crecido más en Galicia durante el último año?»*, que obligan a recorrer millones de filas y a agregarlas.

Esta unidad trata de los **sistemas analíticos** (OLAP, *Online Analytical Processing*): cómo se **transforman** los datos operacionales para analizarlos y cómo se **administran** los servicios que los almacenan y consultan, con las mismas preocupaciones de siempre: región, cifrado, acceso, retención, copias de seguridad y monitorización.

### Objetivos

- Distinguir las cargas de trabajo OLTP y OLAP.
- Diferenciar un almacén de datos, un lago de datos y una arquitectura *lakehouse*.
- Reconocer un modelo dimensional (tablas de hechos y de dimensiones).
- Explicar por qué el almacenamiento por columnas acelera las consultas analíticas.
- Situar cada servicio analítico de AWS en la arquitectura de referencia de la unidad.

---

## 2. OLTP frente a OLAP

| Característica | OLTP (transaccional) | OLAP (analítico) |
| --- | --- | --- |
| Finalidad | Registrar operaciones del negocio | Analizar el histórico y tomar decisiones |
| Operaciones típicas | `INSERT`, `UPDATE`, `DELETE` de pocas filas | `SELECT` con agregaciones sobre millones de filas |
| Usuarios | Aplicaciones y muchos usuarios concurrentes | Analistas, cuadros de mando, procesos programados |
| Volumen por consulta | Pocas filas, acceso por clave | Muchas filas, pocas columnas |
| Diseño del esquema | Normalizado (evita redundancia) | Desnormalizado o dimensional (facilita la lectura) |
| Almacenamiento | Por filas | Por columnas |
| Antigüedad de los datos | Estado actual | Histórico de meses o años |
| Ejemplos en AWS | Amazon RDS, Aurora, DynamoDB | Amazon Redshift, Amazon Athena sobre S3 |

Mezclar ambas cargas en el mismo servidor es una mala práctica: una consulta analítica que recorre toda la tabla de ventas consume CPU, memoria y E/S que necesitan las transacciones de la tienda. Por eso los datos se **copian** periódicamente del sistema transaccional a un sistema analítico, donde además se reorganizan para que las consultas sean eficientes. Ese proceso de copia y reorganización es la **transformación de datos** (ETL), que se estudia en el documento 5.

---

## 3. Almacén de datos, lago de datos y *lakehouse*

### 3.1. Almacén de datos (*data warehouse*)

Un **almacén de datos** es una base de datos analítica con un **esquema definido antes de cargar los datos** (*schema-on-write*). Los datos llegan limpios, tipados y modelados, y se consultan con SQL con muy buen rendimiento. Su inconveniente es la rigidez: incorporar una fuente nueva obliga a modificar el modelo y los procesos de carga. En AWS, el almacén de datos es **Amazon Redshift**.

### 3.2. Lago de datos (*data lake*)

Un **lago de datos** es un repositorio centralizado que guarda los datos **en su formato original**, estructurados o no, a cualquier escala. El esquema se aplica **al leer** (*schema-on-read*): los ficheros se guardan tal cual y un catálogo describe cómo interpretarlos. En AWS, el lago de datos se construye sobre **Amazon S3**, se describe con el **AWS Glue Data Catalog** y se consulta, entre otros, con **Amazon Athena**.

### 3.3. *Lakehouse*

La arquitectura ***lakehouse*** combina ambos enfoques: los datos residen en el lago, en **formatos abiertos**, pero se organizan en **tablas transaccionales** que admiten inserciones, actualizaciones, borrados, versiones y control del esquema, como en un almacén. El formato de tabla más extendido es **Apache Iceberg**, que utilizan Athena, AWS Glue, Amazon Redshift y Amazon EMR. Así, varios motores pueden leer y escribir **las mismas tablas** sin copiarlas.

| Aspecto | Almacén de datos | Lago de datos | *Lakehouse* |
| --- | --- | --- | --- |
| Esquema | Al escribir | Al leer | Al escribir, con evolución controlada |
| Formato | Propietario del motor | Ficheros abiertos (CSV, JSON, Parquet…) | Ficheros abiertos + metadatos de tabla (Iceberg) |
| Transacciones | Sí | No | Sí |
| Coste del almacenamiento | Más alto | Muy bajo (S3) | Muy bajo (S3) |
| Servicio de AWS | Amazon Redshift | S3 + Glue Data Catalog + Athena | S3 + Iceberg + Glue Data Catalog |

En esta unidad se utilizan los tres: el **lago** recibe los datos en bruto, las **tablas Iceberg** guardan los datos depurados y **Redshift** sirve los informes con mayor exigencia de rendimiento.

---

## 4. Modelado dimensional

Los sistemas analíticos suelen organizar los datos en un **modelo dimensional**, que separa dos tipos de tablas:

- **Tabla de hechos:** registra los acontecimientos medibles del negocio. Cada fila es un hecho (una línea de venta) y contiene **medidas** numéricas (unidades, importe) y **claves** hacia las dimensiones.
- **Tablas de dimensiones:** describen el contexto de los hechos: qué producto, qué categoría, qué cliente, cuándo, dónde. Contienen los atributos por los que se filtra y agrupa.

Cuando las dimensiones se relacionan directamente con la tabla de hechos se obtiene un **esquema en estrella**. En el ejemplo de la unidad:

```text
                  ┌──────────────┐
                  │  categoria   │
                  └──────┬───────┘
                         │
┌────────────┐    ┌──────┴───────┐    ┌──────────────┐
│ proveedor  ├────┤   producto   ├────┤    ventas    │  ← tabla de hechos
└────────────┘    └──────────────┘    │ unidades     │
                                      │ importe      │
                                      │ fecha_venta  │
                                      │ canal        │
                                      │ provincia    │
                                      └──────────────┘
```

Las tablas `producto`, `categoria` y `proveedor` son las de la base de datos `tienda` utilizada en la UD4 y la UD5. La tabla `ventas` registra cada línea de venta de la tienda en línea, en la tienda física y por teléfono.

!!! info "Desnormalizar no es un error en OLAP"
    En un sistema transaccional se normaliza para evitar anomalías de actualización. En un sistema analítico los datos apenas se actualizan y se leen constantemente, por lo que se admite cierta redundancia si ahorra uniones. Por ejemplo, la tabla de ventas depurada incluirá la categoría del producto para no tener que unir tres tablas en cada informe.

---

## 5. Almacenamiento por columnas y formatos abiertos

Una base de datos transaccional guarda **filas completas** juntas: es eficiente leer o modificar un pedido entero. Un sistema analítico, en cambio, suele leer **pocas columnas de muchas filas**: para sumar el importe por provincia solo interesan dos columnas de la tabla.

En el **almacenamiento por columnas**, los valores de cada columna se guardan juntos. Esto aporta tres ventajas:

1. **Se lee menos:** el motor solo lee las columnas que usa la consulta.
2. **Se comprime mejor:** los valores de una misma columna son del mismo tipo y se repiten mucho (`web`, `web`, `tienda`…).
3. **Se filtra antes:** cada bloque guarda estadísticas (mínimo y máximo), y el motor puede saltarse los bloques que no cumplen la condición.

Amazon Redshift almacena sus tablas por columnas. En el lago de datos, los formatos por columnas más habituales son **Apache Parquet** y **Apache ORC**. Los formatos de texto (CSV, JSON) son cómodos para intercambiar datos, pero obligan a leer el fichero completo.

| Formato | Tipo | Compresión | Uso en la unidad |
| --- | --- | --- | --- |
| CSV | Texto, por filas | Opcional (fichero completo) | Datos en bruto exportados de la tienda |
| JSON | Texto, por filas | Opcional (fichero completo) | Registros y eventos |
| Parquet | Binario, por columnas | Por columna (Snappy, ZSTD…) | Ficheros de las tablas Iceberg |
| ORC | Binario, por columnas | Por columna | Alternativa a Parquet (ecosistema Hive) |

En Athena, el coste depende de los **datos escaneados**: convertir CSV a Parquet reduce a menudo el volumen leído en un orden de magnitud y, con él, el tiempo y el coste de las consultas (documento 4).

---

## 6. ETL y ELT

El proceso de llevar los datos de las fuentes al sistema analítico tiene tres fases: **extraer** (*extract*) los datos del origen, **transformarlos** (*transform*: limpiar, convertir tipos, unir, agregar) y **cargarlos** (*load*) en el destino.

- **ETL:** la transformación se realiza **antes** de cargar, en un motor de procesamiento separado. En AWS, el servicio es **AWS Glue**, que ejecuta trabajos de Apache Spark o Python sin servidores que administrar.
- **ELT:** primero se cargan los datos en bruto y después se transforman **con el propio motor analítico**, normalmente con SQL: una sentencia `INSERT INTO … SELECT` en Athena o en Redshift.

Ambos enfoques conviven. En la unidad, Athena realiza la **carga inicial** de la tabla depurada con SQL (ELT) y un trabajo de Glue incorpora cada mes las **ventas nuevas** (ETL). En los dos casos, la administración exige **supervisar** los trabajos: comprobar que terminan sin errores y que su duración no se degrada (criterio e, documento 6).

---

## 7. Servicios analíticos de AWS

| Servicio | Función en la arquitectura | Documento |
| --- | --- | --- |
| **Amazon S3** | Almacenamiento del lago de datos | 3 |
| **AWS Glue Data Catalog** | Catálogo de metadatos: bases de datos y tablas del lago | 3 |
| **Rastreadores de AWS Glue** | Descubren el esquema de los ficheros y crean las tablas del catálogo | 3 |
| **Amazon Athena** | Consultas SQL sin servidor sobre el lago | 4 |
| **Trabajos de AWS Glue** | Transformación de datos (ETL) sin servidor | 5, 6 |
| **Amazon Redshift Serverless** | Almacén de datos sin servidor | 7, 8 |
| **AWS Lake Formation** | Permisos detallados (por columna y por fila) sobre el lago | 12 |
| **AWS KMS** | Claves de cifrado | 11 |
| **Amazon CloudWatch** | Métricas, registros y alarmas | 6, 13 |
| **AWS CloudTrail** | Auditoría de las llamadas a la API | 12 |

Otros servicios relacionados, como **Amazon EMR** (clústeres de Spark, Hive o Trino administrados) o **Amazon QuickSight** (cuadros de mando), se presentan en la sección **Ampliación (opcional)**.

---

## 8. Arquitectura de referencia de la unidad

![Arquitectura de referencia de la UD7](img/ud7-arquitectura-referencia.png)

*Figura 1. Arquitectura de referencia de la unidad. Las ventas exportadas llegan a la zona `raw/` del lago; un rastreador las registra en el Data Catalog; Athena y un trabajo de Glue las transforman en la tabla Iceberg de la zona `curated/`, que consultan Athena y Redshift Serverless. Lake Formation controla el acceso, KMS cifra los datos y CloudWatch y CloudTrail supervisan y auditan.*

El flujo de los datos es el siguiente:

1. La tienda exporta cada mes sus ventas en CSV a la zona **`raw/`** del *bucket* del lago.
2. Un **rastreador** de Glue descubre el esquema de los ficheros y crea las tablas `raw_*` en la base de datos del catálogo.
3. **Athena** crea la tabla Iceberg `ventas` en la zona **`curated/`** y realiza la carga inicial. Un **trabajo de Glue** añade después las ventas de cada mes nuevo.
4. Los analistas consultan la tabla con **Athena**. Los informes recurrentes se sirven desde **Redshift Serverless**, que carga los datos con `COPY` o los lee directamente del lago con **Redshift Spectrum**.
5. **Lake Formation** decide qué columnas ve cada perfil; **KMS** cifra el *bucket*, los resultados y el almacén; **CloudWatch** y **CloudTrail** registran la actividad.

Todos los recursos se crean en la región **Europa (España)** (`eu-south-2`), en la cuenta de AWS de la empresa. Redshift Serverless se despliega en las subredes privadas de la VPC `vpc-abdan`.

---

## 9. Ideas clave

- OLTP registra operaciones; OLAP analiza el histórico. Se separan para que el análisis no degrade las transacciones.
- El almacén de datos aplica el esquema al escribir; el lago de datos, al leer; el *lakehouse* une el lago con tablas transaccionales en formatos abiertos (Iceberg).
- El modelo dimensional separa hechos (medidas) y dimensiones (contexto).
- El almacenamiento por columnas lee menos, comprime mejor y permite saltar bloques.
- ETL transforma antes de cargar (Glue); ELT carga y transforma con el motor analítico (Athena, Redshift).

---

## 10. Preguntas de autoevaluación

1. La tienda quiere conocer cada mañana las ventas del día anterior por provincia. Un compañero propone lanzar la consulta directamente contra la base de datos MySQL de producción. ¿Qué inconvenientes tiene?

    ??? success "Solución"

        La consulta recorre y agrega muchas filas, por lo que compite por CPU, memoria y E/S con las transacciones de la tienda y puede ralentizarlas. Además, la base de datos transaccional está normalizada y almacena por filas, lo que hace la consulta menos eficiente. Lo adecuado es copiar los datos a un sistema analítico y consultar allí.

2. ¿Por qué una consulta que suma el importe por provincia lee mucho menos en Parquet que en CSV?

    ??? success "Solución"

        Parquet almacena por columnas: el motor lee solo las columnas `importe` y `provincia`. Además, cada columna se comprime por separado y los bloques incluyen estadísticas que permiten saltar los que no interesan. En CSV hay que leer todas las columnas de todas las filas.

3. Clasifica como hecho, medida o dimensión: `unidades`, `provincia`, una línea de venta, `nombre_categoria`, `importe`.

    ??? success "Solución"

        Una línea de venta es un **hecho** (una fila de la tabla de hechos). `unidades` e `importe` son **medidas**. `provincia` y `nombre_categoria` son atributos de **dimensión** (contexto por el que se filtra o agrupa).

4. ¿Qué aporta Apache Iceberg frente a guardar ficheros Parquet en una carpeta de S3?

    ??? success "Solución"

        Iceberg añade metadatos de tabla sobre los ficheros: transacciones atómicas, inserciones, actualizaciones y borrados, versiones (instantáneas) para consultar el pasado, evolución del esquema y de las particiones, y la posibilidad de que varios motores (Athena, Glue, Redshift) lean y escriban la misma tabla de forma coherente.

---

## Referencias

- AWS. *What is OLAP?* <https://aws.amazon.com/what-is/olap/>
- AWS. *What is a data lake?* <https://aws.amazon.com/what-is/data-lake/>
- AWS. *What is a data warehouse?* <https://aws.amazon.com/what-is/data-warehouse/>
- AWS. *What is ETL?* <https://aws.amazon.com/what-is/etl/>
- AWS. *Using Apache Iceberg on AWS* (AWS Prescriptive Guidance). <https://docs.aws.amazon.com/prescriptive-guidance/latest/apache-iceberg-on-aws/introduction.html>
- Apache Software Foundation. *Apache Parquet: File format*. <https://parquet.apache.org/docs/file-format/>
- Kimball, R.; Ross, M. *The Data Warehouse Toolkit*, 3.ª ed. Wiley, 2013.
