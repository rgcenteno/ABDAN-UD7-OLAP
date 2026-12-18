Bienvenid@ a la documentación de la Unidad Didáctica 7 del módulo: Administración de bases de datos y almacenamiento en la nube

# Sistemas de transformación y análisis de datos (OLAP)

En esta unidad se estudian los servicios de AWS para **transformar y analizar** grandes volúmenes de datos, y su **administración**:

- **Fundamentos:** sistemas OLTP y OLAP, almacén de datos, lago de datos y *lakehouse*, modelo dimensional y almacenamiento por columnas.
- **Lago de datos:** organización en Amazon S3, **AWS Glue Data Catalog** y rastreadores, consultas con **Amazon Athena** y tablas **Apache Iceberg**.
- **Transformación (ETL):** trabajos de **AWS Glue** con procesamiento incremental y su supervisión.
- **Almacén de datos:** **Amazon Redshift Serverless**: arquitectura, carga, consulta del lago con Redshift Spectrum.
- **Administración del sistema OLAP:** retención, particionado y compactación; replicación y copias de seguridad; cifrado con AWS KMS; control de acceso con **AWS Lake Formation** y Redshift; auditoría y monitorización.

En las unidades anteriores se administraron sistemas que **registran** las operaciones del negocio (RDS, Aurora, DynamoDB) y se movieron datos entre ellos (UD5). En esta se construye y administra el sistema que **analiza** esos datos, con un ejemplo común a todos los documentos: las ventas de la tienda cuyos productos, categorías y proveedores ya conocéis de la base de datos `tienda`.

![Arquitectura de referencia de la UD7](img/ud7-arquitectura-referencia.png)

---

## Resultado de aprendizaje

**RA7.** Administra sistemas de transformación y análisis de datos (OLAP), utilizando tanto herramientas gráficas como de línea de comandos y/o API y garantizando el almacenamiento, la seguridad, y los patrones de uso.

### Criterios de evaluación y dónde se trabajan

| Criterio | Contenido | Apartados |
| --- | --- | --- |
| **a)** Región geográfica y, en su caso, replicación entre zonas o regiones, con latencia y coste eficientes y respetando la residencia de los datos | Residencia, localidad de los datos, disponibilidad de funciones por región, coste, varias AZ, copia entre regiones | [Criterios para elegir la región](02-region-replicacion.md#2-criterios-para-elegir-la-region), [Alta disponibilidad](02-region-replicacion.md#4-alta-disponibilidad-dentro-de-la-region), [Replicación entre regiones](02-region-replicacion.md#5-replicacion-entre-regiones), [Copia a otra región](10-replicacion-copias-seguridad.md#4-copia-de-las-copias-a-otra-region), [Red de Redshift](07-redshift-arquitectura.md#7-red-el-grupo-de-trabajo-en-vpc-abdan) |
| **b)** Cifrado, incluida la creación de claves, vía IaC | Claves de KMS, SSE-KMS en S3, configuración de seguridad de Glue, resultados de Athena, espacio de nombres de Redshift, TLS, plantilla de CloudFormation | [Claves de AWS KMS](11-cifrado.md#2-claves-de-aws-kms), [Cifrado por servicio](11-cifrado.md#3-cifrado-del-lago-de-datos-s3), [Cifrado mediante IaC](11-cifrado.md#8-cifrado-mediante-iac) |
| **c)** Visibilidad, acceso, seguridad, monitorización, observabilidad y auditoría, para que solo accedan perfiles o aplicaciones concretos | IAM, Lake Formation (columnas y filas), red y permisos de Redshift, grupos de trabajo de Athena, CloudTrail, registros de auditoría | [Lake Formation](12-acceso-visibilidad-auditoria.md#4-aws-lake-formation), [Acceso a Redshift](12-acceso-visibilidad-auditoria.md#5-acceso-a-redshift-serverless), [Auditoría](12-acceso-visibilidad-auditoria.md#6-auditoria), [Grupos de trabajo de Athena](04-amazon-athena.md#3-grupos-de-trabajo) |
| **d)** Retención, particionado y compactación, para equilibrar la información disponible y el coste | Particiones Hive e Iceberg, proyección de particiones, `OPTIMIZE`, `VACUUM`, ciclo de vida de S3, retención y mantenimiento en Redshift | [Particionado tipo Hive](03-lago-datos-catalogo.md#23-particionado-tipo-hive), [Particionado](09-retencion-particionado-compactacion.md#3-particionado), [Compactación](09-retencion-particionado-compactacion.md#4-compactacion), [Retención](09-retencion-particionado-compactacion.md#5-retencion), [Distribución y ordenación](07-redshift-arquitectura.md#6-distribucion-y-ordenacion-de-los-datos) |
| **e)** Supervisión de los trabajos ETL: sin errores en los registros y sin degradación del tiempo de ejecución | Estados, CloudWatch Logs, métricas de observabilidad, tiempo de espera, alarmas y EventBridge | [Marcadores de trabajo](05-etl-aws-glue.md#4-marcadores-de-trabajo), [Supervisión de los trabajos ETL](06-supervision-etl.md), [Errores de carga en Redshift](08-redshift-carga-consulta.md#51-errores-de-carga) |
| **f)** Replicación y copia de seguridad, verificando la recuperación en forma y tiempo | RPO y RTO, puntos de recuperación, instantáneas programadas, restauración de tablas, versionado de S3, *time travel* de Iceberg | [Copias en Redshift Serverless](10-replicacion-copias-seguridad.md#3-copias-de-seguridad-en-redshift-serverless), [Protección del lago](10-replicacion-copias-seguridad.md#5-proteccion-del-lago-de-datos), [Verificar la recuperación](10-replicacion-copias-seguridad.md#6-verificar-la-recuperacion) |
| **g)** Monitorización del rendimiento y del espacio ocupado | Métricas de Redshift Serverless y Athena, vistas del sistema, límites de uso, tamaño del lago y salud de las tablas Iceberg | [Redshift Serverless](13-monitorizacion.md#3-redshift-serverless), [Athena](13-monitorizacion.md#4-amazon-athena), [Espacio en el lago](13-monitorizacion.md#5-espacio-ocupado-en-el-lago), [Alarmas](13-monitorizacion.md#6-alarmas-y-panel) |

---

## Material audiovisual

| Sesión | Apartados relacionados |
| --- | --- |
| *Pendiente de grabación* | — |

!!! info "Núcleo y contenido opcional"
    Las secciones del menú hasta la chuleta forman el **núcleo** de la unidad: lo que piden los criterios de evaluación y usa la práctica. Algunas páginas terminan con un apartado **Para saber más**, con bloques plegables que amplían ese mismo tema. La sección **Ampliación (opcional)** trata temas independientes. Ni lo uno ni lo otro es necesario para la práctica.

!!! tip "Consola AWS y AWS CLI"
    Las operaciones sobre los recursos de AWS se muestran en dos pestañas: **Consola AWS**, con los pasos en la consola web, y **AWS CLI**, con los comandos equivalentes. Al elegir una pestaña, todas las del sitio cambian a la misma opción. Los nombres de menús y botones corresponden a la consola en **español** (entre paréntesis se indica a veces el nombre en inglés) y pueden variar ligeramente cuando AWS actualiza la interfaz.

    Las sentencias **SQL** (Athena, Redshift) y los comandos que se ejecutan **en el equipo local** (descomprimir, copiar ficheros con `aws s3 cp`) se muestran sin pestañas.

!!! note "Nombres de los recursos"
    Todos los recursos de AWS que crea el alumnado se llaman `$username-abdan-<recurso>`, donde `$username` es la primera letra del nombre, la primera letra del primer apellido y el segundo apellido completo, en minúsculas y sin tildes (por ejemplo, `rgcenteno-abdan-datalake`). **Excepción:** en el Glue Data Catalog los nombres se escriben con guion bajo (`rgcenteno_abdan_tienda`), porque el guion no es válido en los identificadores SQL sin comillas. En la AWS CLI se definen antes las variables: `export AWS_REGION=eu-south-2 username=rgcenteno`.

!!! note "Región y entorno de los ejemplos"
    Todos los ejemplos y la práctica se realizan en la **cuenta de AWS de la empresa**, en la región **Europa (España)** (`eu-south-2`). Los recursos con red (Redshift Serverless) se despliegan en la VPC estándar de la unidad, **`vpc-abdan`**, en sus subredes privadas. Los roles de servicio comunes (`ABDAN-Glue`, `ABDAN-Redshift`, `ABDAN-Redshift-Programador`) y los roles de los perfiles de ejemplo (`ABDAN-AnalistaVentas`, `ABDAN-AnalistaGalicia`) los crea el profesorado; el alumnado solo los utiliza.
