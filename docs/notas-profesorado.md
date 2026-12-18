# Notas para el profesorado · UD7

**Documento reservado: no se publica en el sitio (`exclude_docs` en `mkdocs.yml`).**

## 1. Estado de la primera versión (09/12/2026)

- Apuntes completos del núcleo (documentos 01–13), chuleta, dos páginas de ampliación y la página de prácticas vacía.
- Decisiones aplicadas: **Redshift Serverless** como almacén; **Lake Formation** e **Iceberg** en el núcleo; todo en la **cuenta de empresa**, `eu-south-2`, con `vpc-abdan` como VPC estándar de despliegue.
- Las páginas **no empiezan con la imagen de la diapositiva** (no hay presentaciones todavía). Cuando se graben las sesiones, se añadirán la imagen inicial y la tabla de material audiovisual de la portada.
- Datos de ejemplo: `docs/datos/tienda-olap.zip`, generado con `herramientas/generar-datos.py` a partir de `00-ud5.sql` (UD5). Contiene 75 066 ventas (enero de 2025 – noviembre de 2026, semilla fija) y los maestros `producto` (1023), `categoria` (15) y `proveedor` (98, sin el proveedor `test`). Para regenerarlo: `python3 herramientas/generar-datos.py <ruta>/00-ud5.sql docs/datos/tienda-olap.zip`.

## 2. Hallazgo importante de la región

Los **optimizadores de tablas del Glue Data Catalog** (compactación, retención de instantáneas y borrado de huérfanos automáticos) **no están disponibles en `eu-south-2`** (comprobado en diciembre de 2026 en *Supported Regions for table optimizers*). Los apuntes lo usan como ejemplo del criterio a) y resuelven el criterio d) con `OPTIMIZE`/`VACUUM` de Athena y con los procedimientos de Iceberg en el trabajo de Glue. Si AWS los publica en la región, hay que revisar el documento 2 (tabla del apartado 2.3) y el 9 (apartado 4.3).

## 3. Recursos comunes que debe crear el profesorado

| Recurso | Uso | Confianza | Permisos principales |
| --- | --- | --- | --- |
| Rol `ABDAN-Glue` | Rastreadores y trabajos ETL | `glue.amazonaws.com` | `AWSGlueServiceRole`; S3 lectura/escritura en `*-abdan-datalake` y `*-abdan-datalake/*` (incluido `s3:DeleteObject` en `curated/` para la compactación y la retención); `lakeformation:GetDataAccess`; KMS (vía política de cada clave) |
| Rol `ABDAN-Redshift` | `COPY`, `UNLOAD` y Spectrum | `redshift.amazonaws.com` y `redshift-serverless.amazonaws.com` | S3 lectura en `*-abdan-datalake/*`, escritura en `*-abdan-datalake/exportaciones/*`; `glue:Get*`; `lakeformation:GetDataAccess`; KMS |
| Rol `ABDAN-Redshift-Programador` | Instantáneas programadas | `scheduler.redshift.amazonaws.com` | `redshift-serverless:CreateSnapshot` |
| Rol `ABDAN-AnalistaVentas` | Perfil de ejemplo de Lake Formation y Redshift | Cuenta (el alumnado puede asumirlo) | Athena en `*-abdan-athena`; `glue:Get*`; `lakeformation:GetDataAccess`; S3 en `*-abdan-datalake/athena-resultados/*`; `redshift-serverless:GetCredentials` |
| Rol `ABDAN-AnalistaGalicia` | Filtro de datos por filas | Igual | Igual |
| Registro de CloudTrail `abdan-trail` | Auditoría común | — | Ya existente (UD5) |
| Retención de `/aws-glue/jobs/*` y `/aws-glue/crawlers` | Grupos compartidos | — | 30 días |

El alumnado necesita además permisos IAM para administrar sus propios recursos `*-abdan-*` de S3, Glue, Athena, Redshift Serverless, KMS (crear claves y alias `alias/*-abdan-*`), Lake Formation (`RegisterResource`, `GrantPermissions`, `RevokePermissions`, `CreateDataCellsFilter`, `ListPermissions`), EC2 (grupos de seguridad en `vpc-abdan`), SNS, EventBridge, CloudWatch y `iam:PassRole` sobre los roles `ABDAN-*` anteriores y sobre `AWSServiceRoleForLakeFormationDataAccess`.

## 4. Lake Formation en la cuenta compartida

- Mantener en **Configuración del Data Catalog** las opciones predeterminadas (*Use only IAM access control for new databases/tables*): así las bases de datos de cada alumno nacen gobernadas por IAM y solo pasan a Lake Formation las tablas que cada uno decide gobernar (documento 12). No afecta al resto de la cuenta.
- Designar al profesorado como **administrador del lago de datos**. El alumnado, como creador de su base de datos y de sus tablas, tiene permisos implícitos con opción de concesión sobre ellas.
- Hay un máximo de 30 administradores del lago por catálogo: no hacer administradores al alumnado.
- El **cifrado del Data Catalog** es una opción de cuenta y región. Si se activa, los optimizadores de catálogo no se heredan (irrelevante en `eu-south-2`) y todos los roles que leen el catálogo necesitan permiso sobre esa clave.

## 5. Puntos que hay que verificar en el piloto

1. **Glue 5.1 escribiendo en una tabla Iceberg gobernada por Lake Formation** (`MERGE INTO` tras revocar `IAMAllowedPrincipals`): comprobar si basta con los permisos de Lake Formation concedidos a `ABDAN-Glue` o si el trabajo necesita habilitar el control de acceso de tabla completa de Lake Formation en Spark. Si da problemas, alternativa: modo de acceso híbrido (documento 12, «Para saber más») con `ABDAN-Glue` fuera de los participantes.
2. **Redshift Spectrum leyendo la tabla Iceberg gobernada** con `ABDAN-Redshift` y el esquema externo `lago`.
3. Tipos que deduce el rastreador para `raw_ventas` (`fecha_venta`, `precio_unitario`) y que la carga inicial de Athena funciona con los `CAST`.
4. **Proyección de particiones** de tipo `integer` sobre las columnas de partición `anio` y `mes` registradas como `string` por el rastreador.
5. Nombre de los grupos de registros cuando la configuración de seguridad de Glue cifra CloudWatch Logs (documento 11, apartado 4).
6. Disponibilidad de la **configuración *express*** de Redshift Serverless en `eu-south-2` (página de ampliación).
7. Acceso del editor de consultas v2 al grupo de trabajo privado sin reglas de entrada en el grupo de seguridad.
8. Coste por alumno: 4 RPU con capacidad máxima 8 y límite de uso de 4 RPU-hora diarias; calcular con el precio de `eu-south-2` y añadirlo a la planificación.
9. El parámetro `max_query_execution_time` del grupo de trabajo (documento 13) y los límites de uso con acción `deactivate`.

## 6. Tamaño

| Bloque | Palabras (aprox.) |
| --- | --- |
| Núcleo (portada y documentos 01–13) | ver la tabla del mensaje de entrega |
| Ampliación | ≈ 1 000 |
| Chuleta | ≈ 700 |
