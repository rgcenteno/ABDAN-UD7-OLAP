# UD7 · 12. Control de acceso, visibilidad y auditoría

## 1. Introducción

En un sistema analítico confluyen datos de toda la organización, y no todos los perfiles deben verlo todo. En la tienda, por ejemplo, el **equipo de ventas** analiza unidades e importes, pero el **coste** de cada producto (y, por tanto, el margen) solo debe verlo **dirección**; y la delegación de Galicia solo debe ver las ventas de sus provincias.

El criterio c) del RA7 pide configurar la **visibilidad, el acceso, la seguridad, la monitorización, la observabilidad y la auditoría** de forma que la información solo sea accesible por **unos perfiles o aplicaciones concretos**. En el lago, esa granularidad (por columna y por fila) la aporta **AWS Lake Formation**; en el almacén, los **permisos de la base de datos** de Redshift. Todo ello se apoya en IAM y en la red, y se audita con CloudTrail y los registros de Redshift.

### Objetivos

- Identificar las capas de control de acceso de un sistema OLAP.
- Gobernar una tabla del lago con Lake Formation y conceder permisos por columna y por fila.
- Restringir la visibilidad de red y los permisos de base de datos de Redshift Serverless.
- Activar y consultar los registros de auditoría de Redshift y los eventos de CloudTrail.

---

## 2. Capas de control

| Capa | Pregunta | Mecanismo en la unidad |
| --- | --- | --- |
| **Red (visibilidad)** | ¿Desde dónde se puede llegar al servicio? | Redshift en subredes privadas, sin acceso público, grupo de seguridad propio; *bucket* sin acceso público |
| **Identidad (IAM)** | ¿Quién puede llamar a cada API? | Políticas IAM limitadas a los recursos propios (`*-abdan-*`) |
| **Datos del lago** | ¿Qué bases de datos, tablas, columnas y filas puede leer cada perfil? | **AWS Lake Formation** |
| **Datos del almacén** | ¿Qué esquemas, tablas y columnas de Redshift puede consultar cada usuario? | Roles y `GRANT` de Redshift |
| **Cifrado** | ¿Quién puede descifrar? | Política de la clave de KMS (documento 11) |
| **Auditoría** | ¿Quién ha hecho qué y cuándo? | CloudTrail, registros de auditoría de Redshift, historial de Athena |

Ninguna capa basta por sí sola. Por ejemplo, IAM puede permitir `athena:StartQueryExecution`, pero si Lake Formation no concede `SELECT` sobre la columna `coste_unitario`, la consulta que la pide falla.

---

## 3. IAM: límites por recurso

Los permisos IAM de los perfiles se limitan a sus **recursos**, usando los ARN y la convención de nombres. Por ejemplo, una política que solo permite usar el grupo de trabajo de Athena propio:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "SoloMiGrupoDeTrabajo",
    "Effect": "Allow",
    "Action": ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:StopQueryExecution"],
    "Resource": "arn:aws:athena:eu-south-2:<id-cuenta>:workgroup/rgcenteno-abdan-athena"
  }]
}
```

Del mismo modo, el acceso a Redshift Serverless se limita con las acciones `redshift-serverless:GetCredentials` (credenciales temporales de base de datos) y `redshift-data:*` (Data API) sobre el ARN del grupo de trabajo. En la cuenta de empresa, estas políticas las administra el profesorado; en los apuntes se usan para entender **por qué** una operación se permite o se deniega.

---

## 4. AWS Lake Formation

### 4.1. El modelo de permisos

Sin Lake Formation, el acceso al lago se decide con **dos** permisos IAM: sobre el catálogo (`glue:GetTable`…) y sobre S3 (`s3:GetObject`). Ese modelo no permite decir «esta tabla sí, pero esta columna no»: quien puede leer el fichero Parquet puede leer todas sus columnas.

**AWS Lake Formation** añade una capa de permisos sobre el Glue Data Catalog, con una sintaxis similar a la de una base de datos (`GRANT`/`REVOKE`), a nivel de **base de datos, tabla, columna, fila y celda**. Cuando una tabla está gobernada por Lake Formation:

![Acceso a una tabla gobernada por Lake Formation](img/ud7-12-lake-formation.png)

*Figura 1. El analista consulta `ventas` en Athena. Athena pide a Lake Formation la autorización y unas credenciales temporales para la ubicación registrada; Lake Formation comprueba los permisos del rol y solo devuelve las columnas y filas permitidas. El analista no necesita permisos directos sobre el bucket.*

1. El motor (Athena, Redshift Spectrum, Glue, EMR) pide a Lake Formation permiso para acceder a la tabla en nombre del usuario.
2. Lake Formation comprueba los **permisos concedidos** al principal (usuario o rol IAM).
3. Si están concedidos, entrega al motor **credenciales temporales** para leer la ubicación de S3 registrada (*credential vending*) e indica qué columnas y filas puede devolver.
4. El motor aplica el filtro: el usuario solo ve lo permitido.

| Permiso de Lake Formation | Sobre | Permite |
| --- | --- | --- |
| `DESCRIBE` | Base de datos, tabla | Ver que existe y su definición |
| `SELECT` | Tabla, columnas, filtro de datos | Leer las columnas o filas concedidas |
| `INSERT`, `DELETE`, `ALTER`, `DROP` | Tabla | Escribir, borrar, modificar o eliminar |
| `CREATE_TABLE` | Base de datos | Crear tablas |
| `DATA_LOCATION_ACCESS` | Ubicación registrada | Crear tablas que apunten a esa ubicación |
| *Grant option* | Cualquiera de los anteriores | Conceder ese permiso a otros |

### 4.2. Compatibilidad con IAM: `IAMAllowedPrincipals`

Para no romper los sistemas que ya usan IAM, Lake Formation concede por defecto todos los permisos de las bases de datos y tablas nuevas a un grupo especial, **`IAMAllowedPrincipals`**: mientras ese permiso exista, el acceso a la tabla se sigue decidiendo **solo con IAM**. Para que Lake Formation gobierne una tabla hay que:

1. **Registrar** la ubicación de S3 de la tabla en Lake Formation.
2. **Revocar** el permiso de `IAMAllowedPrincipals` sobre la tabla.
3. **Conceder** los permisos de Lake Formation a cada perfil que deba acceder.

!!! warning "Todos los accesos pasan a necesitar permiso"
    En cuanto se revoca `IAMAllowedPrincipals`, **cualquier** principal que acceda a la tabla necesita permisos de Lake Formation, incluidos los roles de servicio: `ABDAN-Glue` (el trabajo ETL que escribe en `ventas`) y `ABDAN-Redshift` (Spectrum). El creador de la tabla conserva sus permisos de forma implícita. Olvidar los roles de servicio es el error más habitual: el trabajo mensual fallaría con un error de permisos.

### 4.3. Ejemplo: ocultar el coste a ventas

Se gobierna la tabla Iceberg `ventas` y se conceden estos permisos:

| Principal | Permisos | Resultado |
| --- | --- | --- |
| `ABDAN-AnalistaVentas` (equipo de ventas) | `DESCRIBE` en la base de datos; `SELECT` en `ventas` **excepto** `coste_unitario` | Consulta todo salvo el coste |
| `ABDAN-Glue` (trabajo ETL) | `SELECT`, `INSERT`, `DELETE`, `ALTER`, `DESCRIBE` en `ventas` | El trabajo mensual sigue funcionando |
| `ABDAN-Redshift` (Spectrum) | `SELECT`, `DESCRIBE` en `ventas` | Redshift puede leer la tabla del lago |

=== "Consola AWS"

    1. **AWS Lake Formation → Administración → Ubicaciones del lago de datos** (*Data lake locations*) → **Registrar ubicación**. **Ruta de S3**: `s3://rgcenteno-abdan-datalake/curated/ventas/`. **Rol de IAM**: `AWSServiceRoleForLakeFormationDataAccess`. **Modo de permisos**: **Lake Formation**. **Registrar ubicación**.
    2. **Permisos → Permisos del lago de datos** (*Data lake permissions*): filtrar por la tabla `ventas`, seleccionar el permiso de `IAMAllowedPrincipals` y pulsar **Revocar**.
    3. **Conceder** (*Grant*): **Principales**: rol `ABDAN-AnalistaVentas`. **Recursos con nombre del Data Catalog**: base de datos `rgcenteno_abdan_tienda`, tabla `ventas`. **Permisos de tabla**: `SELECT`. En **Permisos de datos**, elegir **Acceso basado en columnas** → **Excluir columnas** → `coste_unitario`. **Conceder**.
    4. Repetir **Conceder** para el rol `ABDAN-AnalistaVentas` con `DESCRIBE` sobre la **base de datos**, y para `ABDAN-Glue` y `ABDAN-Redshift` con los permisos de la tabla anterior.

=== "AWS CLI"

    ```bash
    T="{\"Table\":{\"DatabaseName\":\"$GLUE_DB\",\"Name\":\"ventas\"}}"
    rol() { echo "DataLakePrincipalIdentifier=arn:aws:iam::$ACCOUNT_ID:role/$1"; }

    # 1. Registrar la ubicación de la tabla
    aws lakeformation register-resource \
        --resource-arn arn:aws:s3:::$BUCKET/curated/ventas --use-service-linked-role

    # 2. Revocar el acceso basado solo en IAM
    aws lakeformation revoke-permissions \
        --principal DataLakePrincipalIdentifier=IAM_ALLOWED_PRINCIPALS \
        --permissions ALL --resource "$T"

    # 3. Conceder: ventas sin coste, ETL y Spectrum
    aws lakeformation grant-permissions --principal $(rol ABDAN-AnalistaVentas) \
        --permissions DESCRIBE --resource "{\"Database\":{\"Name\":\"$GLUE_DB\"}}"
    aws lakeformation grant-permissions --principal $(rol ABDAN-AnalistaVentas) \
        --permissions SELECT --resource "{\"TableWithColumns\":{\"DatabaseName\":\"$GLUE_DB\",\"Name\":\"ventas\",\"ColumnWildcard\":{\"ExcludedColumnNames\":[\"coste_unitario\"]}}}"
    aws lakeformation grant-permissions --principal $(rol ABDAN-Glue) \
        --permissions SELECT INSERT DELETE ALTER DESCRIBE --resource "$T"
    aws lakeformation grant-permissions --principal $(rol ABDAN-Redshift) \
        --permissions SELECT DESCRIBE --resource "$T"

    # Comprobación
    aws lakeformation list-permissions --resource "$T" \
        --query "PrincipalResourcePermissions[].{Principal:Principal.DataLakePrincipalIdentifier,Permisos:Permissions}"
    ```

**Comprobación.** Con el rol `ABDAN-AnalistaVentas`, en Athena:

```sql
SELECT * FROM ventas LIMIT 5;            -- Devuelve todas las columnas salvo coste_unitario
SELECT sum(coste_unitario) FROM ventas;  -- Error: la columna no existe para este usuario
```

### 4.4. Filtros de datos: permisos por fila

Un **filtro de datos** (*data cells filter*) combina una condición sobre las filas y una selección de columnas. Se concede `SELECT` sobre el filtro en lugar de sobre la tabla. Para la delegación de Galicia:

=== "Consola AWS"

    1. **Lake Formation → Data Catalog → Filtros de datos** (*Data filters*) → **Crear filtro nuevo**.
    2. **Nombre**: `galicia`. **Base de datos**: `rgcenteno_abdan_tienda`; **Tabla**: `ventas`. **Acceso a columnas**: excluir `coste_unitario`. **Expresión de filtro de filas**: `provincia IN ('A Coruña','Lugo','Ourense','Pontevedra')`. **Crear**.
    3. Seleccionar el filtro → **Conceder** → principal `ABDAN-AnalistaGalicia`, permiso `SELECT`.

=== "AWS CLI"

    ```bash
    aws lakeformation create-data-cells-filter --table-data "{
      \"TableCatalogId\": \"$ACCOUNT_ID\", \"DatabaseName\": \"$GLUE_DB\", \"TableName\": \"ventas\",
      \"Name\": \"galicia\",
      \"RowFilter\": {\"FilterExpression\": \"provincia IN ('A Coruña','Lugo','Ourense','Pontevedra')\"},
      \"ColumnWildcard\": {\"ExcludedColumnNames\": [\"coste_unitario\"]}}"

    aws lakeformation grant-permissions --principal $(rol ABDAN-AnalistaGalicia) \
        --permissions SELECT --resource "{\"DataCellsFilter\":{\"TableCatalogId\":\"$ACCOUNT_ID\",\"DatabaseName\":\"$GLUE_DB\",\"TableName\":\"ventas\",\"Name\":\"galicia\"}}"
    ```

---

## 5. Acceso a Redshift Serverless

### 5.1. Visibilidad de red

| Control | Configuración |
| --- | --- |
| Acceso público | Desactivado: el punto de enlace solo tiene direcciones privadas de `vpc-abdan` |
| Subredes | Privadas (`PrivateSubnet`, `PrivateSubnet2`, `PrivateSubnet3`) |
| Grupo de seguridad `rgcenteno-abdan-redshift-sg` | Sin reglas de entrada, o solo TCP 5439 **desde el grupo de seguridad** del cliente que lo necesite (por ejemplo, una instancia de informes), nunca desde `0.0.0.0/0` |
| Conexiones cifradas | `require_ssl = true` (valor predeterminado en los grupos de trabajo nuevos) |

```bash
# Permitir el puerto 5439 solo desde el grupo de seguridad de un cliente concreto
aws ec2 authorize-security-group-ingress --group-id $SG_ID \
    --protocol tcp --port 5439 --source-group <sg-del-cliente>
```

### 5.2. Autenticación

| Método | Usuario de base de datos | Recomendación |
| --- | --- | --- |
| Credenciales IAM (`GetCredentials`, Data API, editor de consultas v2 federado) | `IAM:<usuario>` o `IAMR:<rol>`, creado automáticamente | Para todos los usuarios y aplicaciones |
| Usuario y contraseña de base de datos | Usuario creado con `CREATE USER` | Evitar; si se usa, contraseña en Secrets Manager |
| Administrador (`admin`) | Superusuario del espacio de nombres | Solo administración; contraseña gestionada por Secrets Manager |

Con IAM, la identidad que se conecta es la misma que audita CloudTrail y no existen contraseñas que filtrar.

### 5.3. Roles y permisos de la base de datos

Redshift implementa **control de acceso basado en roles** (RBAC): los permisos se conceden a **roles** y los roles a usuarios. Los permisos de `SELECT` pueden concederse **por columnas**. Para reproducir el modelo de Lake Formation en el almacén:

```sql
-- Rol del equipo de ventas: todo salvo el coste
CREATE ROLE analista_ventas;
GRANT USAGE ON SCHEMA dw TO ROLE analista_ventas;
GRANT SELECT (id_venta, fecha_venta, id_producto, id_categoria, nombre_categoria, id_cliente,
              unidades, precio_unitario, descuento_pct, importe, canal, provincia)
    ON dw.ventas TO ROLE analista_ventas;

-- Rol de dirección: todo
CREATE ROLE direccion;
GRANT USAGE ON SCHEMA dw TO ROLE direccion;
GRANT SELECT ON ALL TABLES IN SCHEMA dw TO ROLE direccion;

-- Asignación al usuario que crea Redshift al conectarse con el rol IAM
GRANT ROLE analista_ventas TO "IAMR:ABDAN-AnalistaVentas";

-- Comprobación
SELECT * FROM svv_column_privileges WHERE relation_name = 'ventas' AND identity_name = 'analista_ventas';
```

!!! tip "Roles de base de datos desde IAM"
    En lugar de asignar los roles a mano, puede añadirse a la identidad IAM la **etiqueta** `RedshiftDbRoles` con el nombre de los roles de base de datos separados por dos puntos (por ejemplo, `analista_ventas`). Al conectarse con credenciales IAM, Redshift asigna esos roles automáticamente.

---

## 6. Auditoría

### 6.1. AWS CloudTrail

CloudTrail registra las **llamadas a la API** de todos los servicios: quién (identidad), qué (acción y parámetros), cuándo, desde dónde y con qué resultado. En el sistema OLAP son especialmente relevantes:

| Servicio | Eventos de interés |
| --- | --- |
| AWS Glue | `CreateTable`, `UpdateTable`, `DeleteTable`, `StartJobRun`, `CreateCrawler` |
| Amazon Athena | `StartQueryExecution` (incluye el texto de la consulta), `UpdateWorkGroup` |
| Lake Formation | `GrantPermissions`, `RevokePermissions`, `GetDataAccess` (cada acceso a datos de una tabla gobernada) |
| Redshift Serverless | `CreateWorkgroup`, `UpdateNamespace`, `GetCredentials`, `CreateSnapshot`, `RestoreTableFromRecoveryPoint` |
| AWS KMS | `Decrypt`, `GenerateDataKey` (uso de la clave), `DisableKey`, `ScheduleKeyDeletion` |

El **historial de eventos** conserva los eventos de administración de los últimos 90 días; para conservarlos más tiempo, la cuenta de empresa tiene el registro común **`abdan-trail`**, y cada alumno o alumna filtra sus eventos por el prefijo de sus recursos.

=== "Consola AWS"

    1. **CloudTrail → Historial de eventos** (*Event history*).
    2. Filtrar por **Nombre de evento** = `GrantPermissions` o por **Nombre del recurso** que contenga `rgcenteno-abdan`.
    3. Abrir un evento para ver la identidad (`userIdentity`), los parámetros (`requestParameters`) y el resultado.

=== "AWS CLI"

    ```bash
    aws cloudtrail lookup-events \
        --lookup-attributes AttributeKey=EventName,AttributeValue=GrantPermissions \
        --max-results 10 \
        --query "Events[].{Hora:EventTime,Usuario:Username,Recursos:Resources[].ResourceName}"

    # Consultas de Athena lanzadas en mi grupo de trabajo
    aws cloudtrail lookup-events \
        --lookup-attributes AttributeKey=EventName,AttributeValue=StartQueryExecution \
        --max-results 20 --query "Events[].CloudTrailEvent" --output text \
        | grep -o '"workGroup":"[^"]*"\|"queryString":"[^"]\{0,80\}' | head
    ```

### 6.2. Registros de auditoría de Redshift

CloudTrail registra las llamadas a la API de Redshift, pero **no lo que ocurre dentro de la base de datos** (quién se conecta, qué consultas ejecuta, qué permisos cambia). Para eso están los **registros de auditoría**, que el espacio de nombres exporta a CloudWatch Logs:

| Registro | Contenido |
| --- | --- |
| `connectionlog` | Conexiones y desconexiones: usuario, origen, autenticación |
| `userlog` | Cambios en los usuarios: creación, modificación, eliminación |
| `useractivitylog` | Cada consulta antes de ejecutarse. Requiere además el parámetro `enable_user_activity_logging = true` en el grupo de trabajo |

Los registros se escriben en los grupos `/aws/redshift/<espacio-de-nombres>/<registro>`, por ejemplo `/aws/redshift/rgcenteno-abdan-ns/connectionlog`, que se crean **sin caducidad**.

=== "Consola AWS"

    1. **Redshift sin servidor → Configuración del espacio de nombres** → `rgcenteno-abdan-ns` → **Seguridad y cifrado** → **Editar** → **Exportaciones de registros de auditoría**: marcar los tres registros. **Guardar cambios**.
    2. **Configuración del grupo de trabajo** → `rgcenteno-abdan-wg` → **Parámetros** → **Editar**: `enable_user_activity_logging` = `true`. **Guardar**.

=== "AWS CLI"

    ```bash
    aws redshift-serverless update-namespace --namespace-name $NS \
        --log-exports connectionlog userlog useractivitylog

    aws redshift-serverless update-workgroup --workgroup-name $WG \
        --config-parameters parameterKey=enable_user_activity_logging,parameterValue=true

    for l in connectionlog userlog useractivitylog; do
        aws logs put-retention-policy --log-group-name /aws/redshift/$NS/$l --retention-in-days 90
    done
    ```

!!! note "Una modificación cada vez"
    `update-namespace` no permite cambiar la clave de KMS y las exportaciones de registros en la misma petición: si se configuran ambas, se hacen en dos llamadas.

Además de los registros exportados, las **vistas del sistema** `SYS_QUERY_HISTORY` (consultas) y `SYS_USERLOG` (cambios de usuarios) permiten consultar la actividad reciente con SQL.

### 6.3. Monitorización y observabilidad

El criterio c) incluye también la **monitorización** y la **observabilidad**. En esta unidad se reparten así:

| Aspecto | Documento |
| --- | --- |
| Trabajos ETL: estados, registros, métricas, alarmas y eventos | 6 |
| Rendimiento de las consultas y espacio ocupado en Redshift, Athena y S3 | 13 |
| Actividad de los usuarios y cambios de configuración | Este documento (apartado 6) |

---

## 7. Ideas clave

- El acceso se controla en capas: red, IAM, Lake Formation (lago), permisos de Redshift (almacén), clave de KMS y auditoría.
- Lake Formation concede permisos por base de datos, tabla, columna y fila sobre el catálogo; los motores reciben credenciales temporales y aplican los filtros.
- Para gobernar una tabla con Lake Formation se registra su ubicación, se revoca `IAMAllowedPrincipals` y se conceden permisos a **todos** los perfiles, incluidos los roles de servicio.
- Redshift Serverless se mantiene privado; los usuarios se autentican con IAM y los permisos se conceden por roles y por columnas.
- CloudTrail audita las llamadas a la API; los registros de auditoría de Redshift, la actividad dentro de la base de datos.

---

## 8. Preguntas de autoevaluación

1. Tras revocar `IAMAllowedPrincipals` sobre `ventas` y conceder permisos al rol del equipo de ventas, el trabajo ETL mensual falla. ¿Por qué?

    ??? success "Solución"

        Porque la tabla pasa a estar gobernada por Lake Formation y el rol del trabajo (`ABDAN-Glue`) necesita permisos de Lake Formation sobre ella (`SELECT`, `INSERT`, `DELETE`, `ALTER`, `DESCRIBE`). Antes los obtenía implícitamente a través de `IAMAllowedPrincipals`.

2. Un usuario tiene `s3:GetObject` sobre todo el *bucket*, pero Lake Formation no le concede `coste_unitario`. ¿Puede obtener el coste?

    ??? success "Solución"

        A través de Athena, Spectrum o Glue, no: los motores aplican los permisos de Lake Formation. Pero con `s3:GetObject` podría descargar los ficheros Parquet directamente de S3 y leer todas las columnas. Por eso, al gobernar el lago con Lake Formation, los usuarios **no** deben tener permisos directos sobre S3: el acceso a los datos lo concede Lake Formation con credenciales temporales.

3. ¿Por qué no basta CloudTrail para saber qué consultas ha ejecutado un usuario en Redshift?

    ??? success "Solución"

        CloudTrail registra las llamadas a la API de AWS (crear el grupo de trabajo, obtener credenciales, usar la Data API), pero no las sentencias SQL ejecutadas a través de una conexión a la base de datos. Para eso hay que activar el registro `useractivitylog` (con `enable_user_activity_logging`) o consultar `SYS_QUERY_HISTORY`.

4. Diseña los permisos para que la delegación de Galicia vea las ventas de sus provincias con todas las columnas salvo el coste, tanto en el lago como en el almacén.

    ??? success "Solución"

        En el lago, un filtro de datos de Lake Formation sobre `ventas` con la expresión de fila `provincia IN ('A Coruña','Lugo','Ourense','Pontevedra')` y la columna `coste_unitario` excluida, con `SELECT` concedido al rol de la delegación. En Redshift, un rol de base de datos con `SELECT` por columnas (sin `coste_unitario`) y una política de seguridad de filas (RLS) que filtre por provincia, asociada a ese rol.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Seguridad de filas en Redshift (RLS)"

    Una **política de seguridad de filas** define una condición que Redshift añade automáticamente a las consultas de los roles a los que se asocia:

    ```sql
    CREATE RLS POLICY solo_galicia
    WITH (provincia varchar(30))
    USING (provincia IN ('A Coruña', 'Lugo', 'Ourense', 'Pontevedra'));

    ATTACH RLS POLICY solo_galicia ON dw.ventas TO ROLE analista_galicia;
    ALTER TABLE dw.ventas ROW LEVEL SECURITY ON;
    ```

    Redshift también ofrece **enmascaramiento dinámico de datos** (DDM), que muestra un valor alterado (por ejemplo, `****`) en lugar de denegar la columna.

??? info "Control de acceso basado en etiquetas (LF-TBAC)"

    Con muchas tablas, conceder permisos tabla a tabla no escala. Lake Formation permite definir **etiquetas** (*LF-Tags*), por ejemplo `confidencialidad = publica | interna | restringida`, asignarlas a bases de datos, tablas y columnas, y conceder los permisos sobre **expresiones de etiquetas** («`SELECT` en todo lo `interna`»). Las tablas nuevas heredan las etiquetas de su base de datos y quedan protegidas sin nuevas concesiones.

??? info "Modo de acceso híbrido"

    El **modo de acceso híbrido** de Lake Formation permite que, sobre una misma tabla, unos principales usen permisos de Lake Formation (los que se declaran como «participantes») y el resto siga usando IAM. Facilita la adopción gradual de Lake Formation en una cuenta con muchos procesos existentes, como la cuenta compartida de la unidad.

---

## Referencias

- AWS. *What is AWS Lake Formation?* <https://docs.aws.amazon.com/lake-formation/latest/dg/what-is-lake-formation.html>
- AWS. *Lake Formation permissions reference*. <https://docs.aws.amazon.com/lake-formation/latest/dg/lf-permissions-reference.html>
- AWS. *Changing the default settings for your data lake* (`IAMAllowedPrincipals`). <https://docs.aws.amazon.com/lake-formation/latest/dg/change-settings.html>
- AWS. *Adding an Amazon S3 location to your data lake*. <https://docs.aws.amazon.com/lake-formation/latest/dg/register-data-lake.html>
- AWS. *Data filtering and cell-level security in Lake Formation*. <https://docs.aws.amazon.com/lake-formation/latest/dg/data-filtering.html>
- AWS. *Implicit Lake Formation permissions*. <https://docs.aws.amazon.com/lake-formation/latest/dg/implicit-permissions.html>
- AWS. *Hybrid access mode*. <https://docs.aws.amazon.com/lake-formation/latest/dg/hybrid-access-mode.html>
- AWS. *Role-based access control (RBAC)* (Amazon Redshift). <https://docs.aws.amazon.com/redshift/latest/dg/t_Roles.html>
- AWS. *Row-level security* (Amazon Redshift). <https://docs.aws.amazon.com/redshift/latest/dg/t_rls.html>
- AWS. *Connecting to Amazon Redshift Serverless* (credenciales IAM y `RedshiftDbRoles`). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-connecting.html>
- AWS. *Audit logging for Amazon Redshift Serverless*. <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-audit-logging.html>
- AWS. *Logging AWS Lake Formation API calls using AWS CloudTrail*. <https://docs.aws.amazon.com/lake-formation/latest/dg/logging-using-cloudtrail.html>
- AWS. *Viewing events with CloudTrail Event history*. <https://docs.aws.amazon.com/awscloudtrail/latest/userguide/view-cloudtrail-events.html>
