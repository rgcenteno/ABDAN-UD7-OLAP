# UD7 · 8. Redshift Serverless: creación, carga y consulta

## 1. Introducción

Este documento pone en marcha el almacén de datos de la tienda: se crea el espacio de nombres y el grupo de trabajo de Redshift Serverless en `vpc-abdan`, se conecta con el editor de consultas v2 y con la Data API, se cargan los datos con `COPY` y desde el lago con **Redshift Spectrum**, y se exportan resultados a S3 con `UNLOAD`.

### Objetivos

- Crear un espacio de nombres y un grupo de trabajo con una configuración personalizada.
- Conectarse a Redshift con el editor de consultas v2 y con la Data API.
- Cargar datos desde S3 con `COPY` y comprobar los errores de carga.
- Consultar las tablas del lago, incluida la tabla Iceberg, con Redshift Spectrum.
- Exportar el resultado de una consulta a S3 con `UNLOAD`.

---

## 2. Creación del almacén de datos

### 2.1. Requisitos previos

| Requisito | Valor | Comentario |
| --- | --- | --- |
| Grupo de seguridad | `rgcenteno-abdan-redshift-sg` en `vpc-abdan` | Sin reglas de entrada de momento (documento 12) |
| Rol IAM para acceder a S3 y al catálogo | `ABDAN-Redshift` | Rol común: lectura del lago y del catálogo, escritura en `exportaciones/` |
| Usuario administrador | `admin`, contraseña gestionada por **AWS Secrets Manager** | No se escribe ninguna contraseña |

=== "Consola AWS"

    1. **VPC → Grupos de seguridad → Crear grupo de seguridad**. **Nombre**: `rgcenteno-abdan-redshift-sg`; **Descripción**: `Redshift Serverless de rgcenteno`; **VPC**: `vpc-abdan`. Eliminar las reglas de entrada y **Crear**.

=== "AWS CLI"

    ```bash
    VPC_ID=$(aws ec2 describe-vpcs --filters Name=tag:Name,Values=vpc-abdan \
        --query "Vpcs[0].VpcId" --output text)

    SUBNETS=$(aws ec2 describe-subnets \
        --filters Name=vpc-id,Values=$VPC_ID "Name=tag:Name,Values=*PrivateSubnet*" \
        --query "Subnets[].SubnetId" --output text)

    SG_ID=$(aws ec2 create-security-group --group-name $username-abdan-redshift-sg \
        --description "Redshift Serverless de $username" --vpc-id $VPC_ID \
        --query GroupId --output text)

    echo $VPC_ID $SUBNETS $SG_ID
    ```

### 2.2. Espacio de nombres y grupo de trabajo

La consola crea los dos recursos en el mismo asistente. Hay que elegir **Personalizar la configuración**: la configuración predeterminada usa 128 RPU, la VPC predeterminada y el grupo de seguridad predeterminado.

=== "Consola AWS"

    1. **Amazon Redshift → Redshift sin servidor** (*Redshift Serverless*) → **Crear grupo de trabajo** (*Create workgroup*).
    2. **Nombre del grupo de trabajo**: `rgcenteno-abdan-wg`.
    3. **Capacidad**: **Capacidad base** 4 RPU; activar **Capacidad máxima** y fijar 8 RPU.
    4. **Red y seguridad**: VPC `vpc-abdan`; grupo de seguridad `rgcenteno-abdan-redshift-sg`; subredes `PrivateSubnet`, `PrivateSubnet2` y `PrivateSubnet3`. Marcar **Activar el enrutamiento de VPC mejorado**. Dejar **sin marcar** el acceso público. **Siguiente**.
    5. **Espacio de nombres**: **Crear un espacio de nombres nuevo**, `rgcenteno-abdan-ns`.
    6. **Nombre de la base de datos**: `tienda_dw`. **Credenciales de administrador**: **Personalizar**; usuario `admin`; **Administrar las credenciales de administrador en AWS Secrets Manager**.
    7. **Permisos**: **Asociar roles de IAM** → `ABDAN-Redshift` y **Establecer como predeterminado**.
    8. **Seguridad y cifrado**: de momento, la clave predeterminada (se cambia en el documento 11). **Exportaciones de registros**: se configuran en el documento 12. **Siguiente** y **Crear**.

=== "AWS CLI"

    ```bash
    ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
    export NS=$username-abdan-ns WG=$username-abdan-wg

    aws redshift-serverless create-namespace --namespace-name $NS \
        --db-name tienda_dw --admin-username admin --manage-admin-password \
        --iam-roles arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Redshift \
        --default-iam-role-arn arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Redshift

    aws redshift-serverless create-workgroup --workgroup-name $WG \
        --namespace-name $NS \
        --base-capacity 4 --max-capacity 8 \
        --subnet-ids $SUBNETS --security-group-ids $SG_ID \
        --enhanced-vpc-routing --no-publicly-accessible

    # Esperar a que el estado sea AVAILABLE
    aws redshift-serverless get-workgroup --workgroup-name $WG \
        --query "workgroup.{Estado:status,RPU:baseCapacity,Max:maxCapacity,Publico:publiclyAccessible,EVR:enhancedVpcRouting,Endpoint:endpoint.address}"
    ```

---

## 3. Conexión

### 3.1. Editor de consultas v2

El **editor de consultas v2** (*Query Editor v2*) es la herramienta web de Redshift. Se abre desde **Redshift sin servidor → Grupos de trabajo → `rgcenteno-abdan-wg` → Consultar datos** (*Query data*). Al conectar con el grupo de trabajo ofrece dos modos de autenticación:

| Modo | Usuario de base de datos | Uso |
| --- | --- | --- |
| **Usuario federado** (*Federated user*) | Se crea automáticamente a partir de la identidad IAM | Usuarios habituales: no hay contraseñas de base de datos |
| **Nombre de usuario y contraseña** o **AWS Secrets Manager** | Un usuario de base de datos concreto (por ejemplo, `admin`) | Tareas de administración |

Para las tareas de este documento se conecta como `admin` con el secreto que creó el asistente.

### 3.2. Data API

La **Redshift Data API** ejecuta sentencias SQL mediante llamadas HTTPS, sin controladores ni conexiones persistentes, y con autenticación IAM. Es la forma de automatizar consultas desde la AWS CLI, una función Lambda o un trabajo de Glue de tipo Python shell. Funciona igual que la API de Athena: se envía la sentencia, se consulta su estado y se leen los resultados.

```bash
rs() {
  local id=$(aws redshift-data execute-statement --workgroup-name $WG \
      --database tienda_dw --sql "$1" --query Id --output text)
  while true; do
    local st=$(aws redshift-data describe-statement --id $id --query Status --output text)
    [[ $st == SUBMITTED || $st == PICKED || $st == STARTED ]] || break; sleep 2
  done
  aws redshift-data describe-statement --id $id --query "{Estado:Status,Error:Error,Filas:ResultRows,ms:Duration}"
  [[ $st == FINISHED ]] && aws redshift-data get-statement-result --id $id --output text 2>/dev/null | head -25
}

rs "SELECT current_user, version();"
```

Al usar la Data API con una identidad IAM y sin indicar secreto, Redshift crea un usuario de base de datos con el prefijo `IAM:` o `IAMR:` seguido del nombre del usuario o del rol. Ese usuario no tiene permisos sobre las tablas hasta que se le conceden (documento 12).

---

## 4. Modelo de datos en Redshift

El almacén reproduce el modelo dimensional de la unidad en el esquema `dw`. La tabla de productos es pequeña y se copia en todos los nodos; la de ventas se distribuye por producto y se ordena por fecha:

```sql
CREATE SCHEMA dw;

CREATE TABLE dw.producto (
    id_producto   int PRIMARY KEY,
    codigo        varchar(10),
    nombre        varchar(255),
    proveedor     varchar(9),
    coste         decimal(10,2),
    margen        decimal(10,2),
    stock         int,
    iva           int,
    id_categoria  int)
DISTSTYLE ALL;

CREATE TABLE dw.ventas (
    id_venta          bigint PRIMARY KEY,
    fecha_venta       timestamp,
    id_producto       int,
    id_categoria      int,
    nombre_categoria  varchar(50),
    id_cliente        int,
    unidades          int,
    precio_unitario   decimal(10,2),
    coste_unitario    decimal(10,2),
    descuento_pct     int,
    importe           decimal(12,2),
    canal             varchar(10),
    provincia         varchar(30))
DISTSTYLE KEY DISTKEY (id_producto)
SORTKEY (fecha_venta);
```

!!! info "Las claves primarias no se comprueban"
    En Redshift, `PRIMARY KEY`, `UNIQUE` y `FOREIGN KEY` son **informativas**: el optimizador las usa para planificar, pero no impiden insertar duplicados. La unicidad la garantiza el proceso de carga.

---

## 5. Carga con `COPY`

`COPY` es la forma recomendada de cargar datos en Redshift: lee en paralelo los ficheros de un prefijo de S3 (CSV, JSON, Parquet, ORC, Avro…) usando todos los nodos. La autorización para leer S3 la aporta el **rol IAM asociado** al espacio de nombres (`IAM_ROLE default`).

```sql
COPY dw.producto
FROM 's3://rgcenteno-abdan-datalake/raw/producto/'
IAM_ROLE default
FORMAT AS CSV
IGNOREHEADER 1
REGION 'eu-south-2';

SELECT count(*) FROM dw.producto;   -- 1023
```

### 5.1. Errores de carga

Si alguna fila no puede convertirse (un texto en una columna numérica, una cadena más larga que el tipo…), `COPY` falla y no carga nada. El detalle queda en las vistas del sistema:

```sql
-- Últimas cargas: estado, filas, ficheros y duración
SELECT start_time, table_name, status, loaded_rows, file_format,
       datediff(ms, start_time, end_time) AS ms
FROM sys_load_history
ORDER BY start_time DESC
LIMIT 10;

-- Detalle de los errores: fichero, línea, columna y motivo
SELECT start_time, file_name, line_number, column_name, error_message
FROM sys_load_error_detail
ORDER BY start_time DESC
LIMIT 10;
```

Con la opción `MAXERROR n`, `COPY` tolera hasta `n` filas erróneas, las descarta y las registra en `sys_load_error_detail`. Es útil con datos en bruto de calidad irregular, siempre que se revisen las filas descartadas.

---

## 6. Consultar el lago con Redshift Spectrum

**Redshift Spectrum** permite consultar desde Redshift las tablas del **Glue Data Catalog** sin cargarlas: los datos se leen de S3 en el momento de la consulta. Se define un **esquema externo** que apunta a una base de datos del catálogo:

```sql
CREATE EXTERNAL SCHEMA lago
FROM DATA CATALOG
DATABASE 'rgcenteno_abdan_tienda'
IAM_ROLE default
REGION 'eu-south-2';

-- Las tablas del catálogo aparecen en el esquema lago
SELECT schemaname, tablename FROM svv_external_tables WHERE schemaname = 'lago';
```

Redshift lee tanto las tablas Hive (`raw_*`) como la tabla **Iceberg** `ventas`. Esto permite elegir, para cada informe, entre leer el lago o el almacén:

```sql
-- Consulta directa sobre la tabla Iceberg del lago
SELECT nombre_categoria, sum(importe) AS importe
FROM lago.ventas
WHERE fecha_venta >= '2026-01-01'
GROUP BY nombre_categoria
ORDER BY importe DESC;

-- Carga en el almacén (ELT): las ventas se copian a la tabla local
INSERT INTO dw.ventas
SELECT * FROM lago.ventas;
```

| Opción | Ventaja | Inconveniente |
| --- | --- | --- |
| Consultar el lago con Spectrum | Sin copia: siempre los datos más recientes | Cada consulta lee S3 |
| Cargar en el almacén (`COPY`, `INSERT … SELECT`) | Máximo rendimiento: datos locales, distribuidos y ordenados | Copia que hay que mantener actualizada |

Un diseño habitual combina ambas: los datos recientes y muy consultados se cargan en el almacén, y el histórico completo se consulta en el lago con Spectrum. Ese reparto es una forma de **equilibrar la información disponible y el coste de almacenamiento** (criterio d, documento 9).

!!! warning "Permisos del lago"
    Spectrum accede a S3 y al catálogo con el rol `ABDAN-Redshift`. Si la tabla está protegida por **Lake Formation** (documento 12), además el rol necesita permisos de Lake Formation sobre la tabla y sus columnas.

---

## 7. Exportar con `UNLOAD`

`UNLOAD` escribe en S3 el resultado de una consulta, en paralelo y preferiblemente en Parquet. Sirve para entregar datos a otros sistemas o para archivar en el lago información que ya no se necesita en el almacén:

```sql
UNLOAD ('SELECT date_trunc(''month'', fecha_venta) AS mes, provincia, sum(importe) AS importe
         FROM dw.ventas GROUP BY 1, 2')
TO 's3://rgcenteno-abdan-datalake/exportaciones/resumen_provincias_'
IAM_ROLE default
FORMAT AS PARQUET
ALLOWOVERWRITE;
```

Las comillas simples dentro de la consulta se escriben duplicadas (`''month''`). Con el enrutamiento de VPC mejorado activado, la escritura en S3 circula por el *endpoint* de puerta de enlace de `vpc-abdan`.

---

## 8. Ideas clave

- Al crear Redshift Serverless hay que personalizar la configuración: 4 RPU, `vpc-abdan`, subredes privadas, grupo de seguridad propio, EVR y sin acceso público.
- La contraseña del administrador se gestiona en Secrets Manager; los usuarios habituales se autentican con IAM.
- La Data API permite ejecutar SQL con la AWS CLI sin conexiones persistentes.
- `COPY` carga en paralelo desde S3; los errores se consultan en `sys_load_error_detail`.
- Redshift Spectrum consulta las tablas del catálogo, incluidas las Iceberg, sin cargarlas; `UNLOAD` exporta a S3.

---

## 9. Preguntas de autoevaluación

1. Un `COPY` de 2 millones de filas falla porque una fila tiene `N/D` en la columna `unidades`. ¿Cuántas filas se han cargado? ¿Cómo localizarías el problema?

    ??? success "Solución"

        Ninguna: `COPY` es una operación atómica y, sin `MAXERROR`, un solo error la anula. El fichero, la línea, la columna y el motivo aparecen en `sys_load_error_detail`. Se puede corregir el dato o repetir la carga con `MAXERROR` y revisar después las filas descartadas.

2. ¿Por qué no hace falta abrir el puerto 5439 a Internet para trabajar con el editor de consultas v2?

    ??? success "Solución"

        Porque el editor de consultas v2 se conecta al grupo de trabajo a través del propio servicio, con las credenciales de IAM o de Secrets Manager. El grupo de trabajo puede permanecer sin acceso público y en subredes privadas.

3. Un analista consulta `lago.ventas` desde Redshift y obtiene las ventas cargadas esta mañana por el trabajo de Glue; otro consulta `dw.ventas` y no las ve. ¿Por qué?

    ??? success "Solución"

        `lago.ventas` es la tabla Iceberg del lago, que Spectrum lee en el momento de la consulta. `dw.ventas` es una copia local cargada con `INSERT … SELECT` y no se actualiza sola: hay que añadir las ventas nuevas (por ejemplo, con un `INSERT` de las fechas posteriores a la última cargada o un `MERGE`).

4. ¿Qué ventaja tiene la Data API frente a una conexión JDBC para un proceso automatizado?

    ??? success "Solución"

        No requiere controladores ni mantener conexiones abiertas, se autentica con IAM (sin contraseñas en el código), funciona por HTTPS sin necesidad de conectividad de red con el punto de enlace y ejecuta las sentencias de forma asíncrona.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Copia automática desde S3 (*auto-copy*)"

    Un **trabajo de COPY** (`COPY … JOB CREATE nombre AUTO ON`) vigila un prefijo de S3 y carga automáticamente cada fichero nuevo que aparece, recordando los ya cargados. Es una alternativa sin código a un proceso programado para cargas de ficheros:

    ```sql
    COPY dw.ventas_raw
    FROM 's3://rgcenteno-abdan-datalake/raw/ventas/'
    IAM_ROLE default FORMAT AS CSV IGNOREHEADER 1
    JOB CREATE carga_ventas AUTO ON;
    ```

??? info "Vistas materializadas"

    Una **vista materializada** guarda el resultado de una consulta y Redshift puede actualizarla de forma incremental y automática (`AUTO REFRESH YES`). Los informes que agregan siempre de la misma forma leen la vista en lugar de recalcular:

    ```sql
    CREATE MATERIALIZED VIEW dw.mv_ventas_mes AUTO REFRESH YES AS
    SELECT date_trunc('month', fecha_venta) AS mes, nombre_categoria, sum(importe) AS importe
    FROM dw.ventas GROUP BY 1, 2;
    ```

---

## Referencias

- AWS. *Creating a workgroup with a namespace* (Amazon Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-console-workgroups-create-workgroup-wizard.html>
- AWS. *Managing Amazon Redshift admin passwords using AWS Secrets Manager*. <https://docs.aws.amazon.com/redshift/latest/mgmt/redshift-secrets-manager-integration.html>
- AWS. *Querying a database using the query editor v2*. <https://docs.aws.amazon.com/redshift/latest/mgmt/query-editor-v2.html>
- AWS. *Using the Amazon Redshift Data API*. <https://docs.aws.amazon.com/redshift/latest/mgmt/data-api.html>
- AWS. *COPY* (Amazon Redshift Database Developer Guide). <https://docs.aws.amazon.com/redshift/latest/dg/r_COPY.html>
- AWS. *SYS_LOAD_ERROR_DETAIL*. <https://docs.aws.amazon.com/redshift/latest/dg/SYS_LOAD_ERROR_DETAIL.html>
- AWS. *Querying external data using Amazon Redshift Spectrum*. <https://docs.aws.amazon.com/redshift/latest/dg/c-using-spectrum.html>
- AWS. *Using Apache Iceberg tables with Amazon Redshift*. <https://docs.aws.amazon.com/redshift/latest/dg/querying-iceberg.html>
- AWS. *UNLOAD*. <https://docs.aws.amazon.com/redshift/latest/dg/r_UNLOAD.html>
- AWS. *Defining table constraints*. <https://docs.aws.amazon.com/redshift/latest/dg/t_Defining_constraints.html>
