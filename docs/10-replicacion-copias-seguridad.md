# UD7 · 10. Replicación y copias de seguridad

## 1. Introducción

Los datos de un sistema analítico parecen menos críticos que los de una base de datos transaccional, porque «se pueden volver a cargar». En la práctica, recargar un almacén puede llevar horas o días, los datos en bruto pueden haber caducado y algunos datos (correcciones, tablas derivadas, permisos) solo existen en el sistema analítico.

El criterio f) del RA7 pide configurar las políticas de **replicación y copia de seguridad** del sistema OLAP, **verificando** que, ante una pérdida accidental, la información se recupera **en una forma y un tiempo concretos**. Este documento trata las copias de Redshift Serverless, su copia a otra región, la protección del lago de datos y, sobre todo, cómo comprobar que la recuperación funciona.

### Objetivos

- Definir los objetivos de recuperación (RPO y RTO) de un sistema OLAP.
- Distinguir los puntos de recuperación y las instantáneas de Redshift Serverless.
- Programar instantáneas, configurar su retención y su copia a otra región.
- Restaurar una tabla y medir el tiempo de recuperación.
- Proteger el lago con el versionado de S3 y el *time travel* de Iceberg.

---

## 2. Objetivos de recuperación

| Concepto | Pregunta | Ejemplo para la tienda |
| --- | --- | --- |
| **RPO** (*Recovery Point Objective*) | ¿Cuántos datos se pueden perder como máximo? | 1 hora de cambios en el almacén |
| **RTO** (*Recovery Time Objective*) | ¿Cuánto puede tardar la recuperación? | 2 horas para una tabla; 1 día para el sistema completo |

La **forma** de recuperación también debe concretarse: no es lo mismo restaurar una tabla borrada por error que recuperar todo el almacén tras un incidente o volver a una región tras un desastre. Cada caso usa un mecanismo distinto:

| Situación | Mecanismo | Documento / apartado |
| --- | --- | --- |
| Borrado o carga errónea en una tabla del almacén | Restaurar la tabla desde un punto de recuperación o una instantánea | 3.3 |
| Corrupción del almacén completo | Restaurar el espacio de nombres | 3.3 |
| Carga errónea en una tabla Iceberg | *Time travel* y reescritura | 5.2 |
| Borrado de ficheros del lago | Versionado de S3 | 5.1 |
| Pérdida de la región | Copias entre regiones (instantáneas y replicación de S3) | 4 |

---

## 3. Copias de seguridad en Redshift Serverless

Redshift Serverless guarda dos tipos de copia del **espacio de nombres** (todas sus bases de datos):

| Tipo | Quién la crea | Frecuencia | Retención | Coste |
| --- | --- | --- | --- | --- |
| **Punto de recuperación** (*recovery point*) | Automático | Cada 30 minutos o cada 5 GB de cambios por nodo, lo que ocurra antes | **24 horas**, no configurable | Incluido |
| **Instantánea** (*snapshot*) | Manual, programada o creada desde un punto de recuperación | A demanda o según una programación | Configurable (días) o indefinida | Almacenamiento de las instantáneas |

Los puntos de recuperación ofrecen un **RPO de 30 minutos** durante el último día sin configurar nada. Para conservar copias más antiguas hay que crear **instantáneas**.

### 3.1. Instantáneas manuales y desde un punto de recuperación

=== "Consola AWS"

    1. **Redshift sin servidor → Copia de seguridad de datos** (*Data backup*).
    2. Para una instantánea manual: **Crear instantánea**, elegir el espacio de nombres `rgcenteno-abdan-ns`, nombre `rgcenteno-abdan-snap-inicial` y **Periodo de retención**: 30 días.
    3. Para conservar un punto de recuperación: en **Puntos de recuperación**, seleccionar uno y pulsar **Crear instantánea a partir del punto de recuperación**.

=== "AWS CLI"

    ```bash
    aws redshift-serverless create-snapshot --namespace-name $NS \
        --snapshot-name $username-abdan-snap-inicial --retention-period 30

    aws redshift-serverless list-recovery-points --namespace-name $NS \
        --query "recoveryPoints[].{Id:recoveryPointId,Hora:recoveryPointCreateTime}" --output table

    aws redshift-serverless convert-recovery-point-to-snapshot \
        --recovery-point-id <id> --snapshot-name $username-abdan-snap-rp --retention-period 7

    aws redshift-serverless list-snapshots --namespace-name $NS \
        --query "snapshots[].{Nombre:snapshotName,Estado:status,Retencion:snapshotRetentionPeriod,MB:totalBackupSizeInMegaBytes}"
    ```

### 3.2. Instantáneas programadas

Una **acción programada** de Redshift Serverless crea instantáneas según una expresión cron, con un prefijo de nombre y una retención. Para la tienda se programa una instantánea **diaria** con retención de **35 días**: junto con los puntos de recuperación, permite volver a cualquier día del último mes.

=== "Consola AWS"

    1. **Redshift sin servidor → Configuración del espacio de nombres** → `rgcenteno-abdan-ns` → pestaña **Copia de seguridad de datos** → **Crear programación de instantáneas** (*Create snapshot schedule*).
    2. **Nombre**: `rgcenteno-abdan-snap-diaria`. **Programación**: expresión cron `0 3 * * ? *` (todos los días a las 03:00 UTC). **Prefijo de la instantánea**: `rgcenteno-abdan-diaria`. **Retención**: 35 días.
    3. **Rol de IAM**: `ABDAN-Redshift-Programador`. **Crear**.

=== "AWS CLI"

    ```bash
    aws redshift-serverless create-scheduled-action \
        --scheduled-action-name $username-abdan-snap-diaria \
        --namespace-name $NS \
        --role-arn arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Redshift-Programador \
        --schedule '{"cron": "(0 3 * * ? *)"}' \
        --target-action "{\"createSnapshot\":{\"namespaceName\":\"$NS\",\"snapshotNamePrefix\":\"$username-abdan-diaria\",\"retentionPeriod\":35}}"
    ```

El rol `ABDAN-Redshift-Programador` es común y lo crea el profesorado: debe confiar en el principal de servicio `scheduler.redshift.amazonaws.com` y tener permiso para crear instantáneas. Las horas de la programación son UTC y dos ejecuciones deben estar separadas al menos una hora.

### 3.3. Restauración

Redshift Serverless ofrece dos alcances de restauración:

| Alcance | Operación | Efecto |
| --- | --- | --- |
| **Una tabla** | Restaurar tabla desde una instantánea o un punto de recuperación | Crea una **tabla nueva** con el contenido de la tabla en ese momento. El resto del almacén no cambia |
| **El espacio de nombres completo** | Restaurar desde una instantánea o un punto de recuperación | **Sustituye** todos los datos del espacio de nombres por los de la copia. Durante la restauración el grupo de trabajo no está disponible |

!!! danger "Restaurar el espacio de nombres sobrescribe todo"
    Restaurar el espacio de nombres reemplaza **todas** las bases de datos, incluidos los cambios posteriores a la copia en tablas que no tenían ningún problema. Ante el borrado de una tabla, lo adecuado es restaurar **solo esa tabla** con un nombre nuevo y, tras comprobarla, sustituir la dañada o copiar las filas que faltan.

**Ejemplo: recuperar unas ventas borradas por error.** Un administrador ejecuta `DELETE FROM dw.ventas WHERE provincia = 'Lugo'` sin querer. Se restaura la tabla desde el punto de recuperación anterior al borrado como `dw.ventas_restaurada`:

=== "Consola AWS"

    1. **Redshift sin servidor → Copia de seguridad de datos → Puntos de recuperación**, seleccionar el punto anterior al borrado → **Restaurar tabla** (*Restore table*).
    2. **Origen**: base de datos `tienda_dw`, esquema `dw`, tabla `ventas`. **Destino**: grupo de trabajo `rgcenteno-abdan-wg`, base de datos `tienda_dw`, esquema `dw`, tabla nueva `ventas_restaurada`. **Restaurar**.

=== "AWS CLI"

    ```bash
    aws redshift-serverless restore-table-from-recovery-point \
        --namespace-name $NS --workgroup-name $WG \
        --recovery-point-id <id-anterior-al-borrado> \
        --source-database-name tienda_dw --source-schema-name dw --source-table-name ventas \
        --target-database-name tienda_dw --target-schema-name dw \
        --new-table-name ventas_restaurada

    aws redshift-serverless list-table-restore-status --namespace-name $NS \
        --query "tableRestoreStatuses[].{Tabla:newTableName,Estado:status,Solicitud:requestTime,Mensaje:message}"
    ```

Una vez terminada la restauración, se recuperan las filas que faltan:

```sql
INSERT INTO dw.ventas
SELECT r.* FROM dw.ventas_restaurada r
WHERE r.provincia = 'Lugo'
  AND NOT EXISTS (SELECT 1 FROM dw.ventas v WHERE v.id_venta = r.id_venta);

DROP TABLE dw.ventas_restaurada;
```

---

## 4. Copia de las copias a otra región

Las copias de seguridad están en la misma región que el almacén: protegen frente a errores y fallos, pero no frente a la pérdida de la región. Redshift Serverless puede **copiar automáticamente las instantáneas y los puntos de recuperación** a **una** región de destino, donde tienen su propia retención. Desde octubre de 2026, la copia es continua e incremental y se realiza sin intervención en cuanto se crea cada copia.

| Parámetro | Valor de ejemplo | Comentario |
| --- | --- | --- |
| Región de destino | `eu-west-1` (Irlanda) | Debe cumplir la residencia de los datos (UE) |
| Retención de las instantáneas copiadas | 35 días | Independiente de la retención en el origen |
| Retención de los puntos de recuperación copiados | 1 día | No modificable |
| Clave de KMS de destino | Clave de la región de destino | Necesaria si el espacio de nombres usa una clave propia (documento 11) |

=== "Consola AWS"

    1. **Redshift sin servidor → Configuración del espacio de nombres** → `rgcenteno-abdan-ns` → **Acciones → Configurar la copia de seguridad entre regiones** (*Configure cross-Region backup*).
    2. **Región de destino**: **Europa (Irlanda)**. **Retención**: 35 días. Si se usa una clave propia, elegir la clave de la región de destino. **Guardar**.

=== "AWS CLI"

    ```bash
    aws redshift-serverless create-snapshot-copy-configuration \
        --namespace-name $NS \
        --destination-region eu-west-1 \
        --snapshot-retention-period 35

    aws redshift-serverless list-snapshot-copy-configurations --namespace-name $NS
    ```

!!! warning "Coste y residencia"
    La copia entre regiones duplica el almacenamiento de las copias y genera transferencia entre regiones. Además, las copias viajan a la región de destino: si los datos deben permanecer en España, **no** debe configurarse. En la unidad se explica, pero no se activa.

---

## 5. Protección del lago de datos

### 5.1. Versionado de S3

Con el **versionado** activado, S3 conserva las versiones anteriores de cada objeto al sobrescribirlo y, al borrarlo, solo añade un **marcador de eliminación**. Un borrado accidental de `raw/` se deshace eliminando los marcadores. Es además un requisito de la replicación de S3.

=== "Consola AWS"

    1. **S3 → `rgcenteno-abdan-datalake` → Propiedades → Control de versiones de bucket → Editar → Habilitar → Guardar cambios**.

=== "AWS CLI"

    ```bash
    aws s3api put-bucket-versioning --bucket $BUCKET \
        --versioning-configuration Status=Enabled

    # Ver versiones y marcadores de eliminación de un prefijo
    aws s3api list-object-versions --bucket $BUCKET --prefix raw/producto/ \
        --query "{Versiones:Versions[].[Key,VersionId,IsLatest],Marcadores:DeleteMarkers[].[Key,VersionId]}"
    ```

!!! warning "Versionado e Iceberg"
    Con versionado, los ficheros que `VACUUM` borra de una tabla Iceberg pasan a ser **versiones no actuales** y siguen ocupando espacio. Hay que añadir al ciclo de vida del documento 9 una regla que elimine las **versiones no actuales** pasados unos días (por ejemplo, 30), para que la retención de Iceberg se traduzca de verdad en ahorro:

    ```json
    { "ID": "versiones-antiguas", "Status": "Enabled", "Filter": {},
      "NoncurrentVersionExpiration": { "NoncurrentDays": 30 } }
    ```

### 5.2. *Time travel* de Iceberg

Mientras una instantánea no haya expirado, una tabla Iceberg puede consultarse **tal como estaba** en un momento o en una versión concretos:

```sql
-- La tabla como estaba ayer a las 07:00 (hora UTC)
SELECT count(*) FROM ventas FOR TIMESTAMP AS OF TIMESTAMP '2026-12-08 07:00:00 UTC';

-- La tabla en una instantánea concreta (snapshot_id de ventas$snapshots)
SELECT count(*) FROM ventas FOR VERSION AS OF 5381271936424553901;
```

Si una carga ha introducido filas erróneas, se puede **reconstruir** la tabla con el contenido de la versión anterior, por ejemplo borrando las filas afectadas y reinsertándolas desde la versión correcta:

```sql
DELETE FROM ventas WHERE fecha_venta >= TIMESTAMP '2026-11-01';

INSERT INTO ventas
SELECT * FROM ventas FOR VERSION AS OF 5381271936424553901
WHERE fecha_venta >= TIMESTAMP '2026-11-01';
```

En Spark (por ejemplo, en un trabajo de Glue), el procedimiento `CALL glue_catalog.system.rollback_to_snapshot('<bd>.ventas', <snapshot_id>)` devuelve la tabla completa a una instantánea anterior.

### 5.3. El catálogo de datos

Las definiciones del Glue Data Catalog no tienen copias de seguridad propiamente dichas, pero Glue guarda las **versiones** anteriores de cada tabla (`aws glue get-table-versions`), que permiten recuperar una definición modificada por error. La protección más sólida es tener las definiciones como **código** (sentencias `CREATE TABLE` o plantillas de IaC) y, para el lago en bruto, poder volver a ejecutar el rastreador.

---

## 6. Verificar la recuperación

Una copia que nunca se ha restaurado no es una garantía. El criterio f) pide **verificar** que la recuperación se cumple en una forma y un tiempo concretos. Una prueba de recuperación documentada incluye:

| Paso | Ejemplo |
| --- | --- |
| 1. Objetivo | Recuperar `dw.ventas` tras un borrado: RPO ≤ 1 h, RTO ≤ 2 h |
| 2. Estado inicial | `SELECT count(*), sum(importe) FROM dw.ventas` → anotar los valores y la hora |
| 3. Incidente simulado | Borrar las filas de una provincia y anotar la hora |
| 4. Recuperación | Restaurar la tabla desde el último punto de recuperación anterior al borrado y reinsertar las filas |
| 5. Comprobación | Repetir la consulta del paso 2 y comparar recuento y suma |
| 6. Medición | RPO real = hora del borrado − hora del punto de recuperación usado; RTO real = fin de la comprobación − inicio de la recuperación |
| 7. Conclusión | ¿Se cumplen los objetivos? Si no, ajustar (instantáneas más frecuentes, procedimiento automatizado…) |

!!! tip "Instantáneas manuales antes de cambios importantes"
    Antes de una operación arriesgada (un `DELETE` masivo de retención, un cambio de esquema, un cambio de clave de KMS), conviene crear una **instantánea manual**. Es la forma más simple de asegurar un punto de vuelta conocido.

---

## 7. Ideas clave

- RPO (datos que se pueden perder) y RTO (tiempo de recuperación) concretan la «forma y tiempo» del criterio f).
- Redshift Serverless crea puntos de recuperación cada 30 minutos, retenidos 24 horas; para periodos más largos se usan instantáneas manuales o programadas.
- Restaurar una tabla crea una tabla nueva; restaurar el espacio de nombres sobrescribe todo el almacén.
- La copia entre regiones protege frente a la pérdida de la región, pero tiene coste y debe respetar la residencia de los datos.
- En el lago, el versionado de S3 protege los ficheros y el *time travel* de Iceberg permite volver a versiones de la tabla dentro de la retención.
- La recuperación solo está garantizada si se prueba y se mide.

---

## 8. Preguntas de autoevaluación

1. El lunes a las 10:00 se detecta que el viernes a las 18:00 alguien vació una tabla de Redshift. No hay instantáneas manuales ni programadas. ¿Puede recuperarse?

    ??? success "Solución"

        No con las copias de Redshift: los puntos de recuperación solo se conservan 24 horas y han pasado más de dos días. Habría que recargar la tabla desde el lago (Spectrum, `COPY`). Por eso se programan instantáneas diarias con una retención de varias semanas.

2. ¿Por qué no conviene restaurar el espacio de nombres completo para recuperar una tabla borrada?

    ??? success "Solución"

        Porque la restauración del espacio de nombres sustituye todas las bases de datos por el contenido de la copia: se perderían todos los cambios posteriores en el resto de las tablas y el grupo de trabajo estaría inaccesible durante la operación. Restaurar solo la tabla con otro nombre no afecta a nada más.

3. Se han configurado `VACUUM` con una retención de 14 días y el versionado del *bucket*, pero el espacio ocupado por `curated/ventas/` no deja de crecer. ¿Por qué?

    ??? success "Solución"

        Con el versionado activado, los ficheros que `VACUUM` elimina se convierten en versiones no actuales y siguen ocupando espacio. Falta una regla de ciclo de vida que expire las versiones no actuales (`NoncurrentVersionExpiration`).

4. ¿Qué datos anotarías en una prueba de recuperación para demostrar que se cumple un RTO de 2 horas?

    ??? success "Solución"

        La hora de inicio y de fin de la recuperación (desde que se lanza la restauración hasta que se comprueba que los datos son correctos), el punto de recuperación usado y su hora, y el resultado de las consultas de comprobación (recuento y suma) antes del incidente y después de recuperar.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Replicación entre regiones de S3"

    La **replicación entre regiones** (CRR) copia automáticamente los objetos nuevos de un *bucket* (o de un prefijo) a otro *bucket* de otra región. Requiere versionado en ambos *buckets* y un rol IAM que S3 asume para replicar; con SSE-KMS hay que indicar la clave de destino. Con **S3 Replication Time Control** (RTC), AWS se compromete a replicar el 99,99 % de los objetos en 15 minutos. Los objetos existentes antes de configurar la regla se copian con **S3 Batch Replication**.

??? info "AWS Backup"

    AWS Backup centraliza las políticas de copia de muchos servicios (EBS, RDS, EFS, S3, Redshift…) en **planes de copia de seguridad** con frecuencia, retención y copia entre regiones o cuentas, y permite **probar restauraciones** de forma programada. En esta unidad se usan los mecanismos propios de cada servicio, coherentes con el resto del módulo.

---

## Referencias

- AWS. *Snapshots and recovery points* (Amazon Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-snapshots-recovery-points.html>
- AWS. *Amazon Redshift Serverless feature overview* (puntos de recuperación). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-considerations.html>
- AWS. *Scheduling snapshots in Amazon Redshift Serverless*. <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-snapshot-schedule.html>
- AWS. *Restoring a table from a snapshot* (Amazon Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-snapshot-restore.html>
- AWS. *Copying backups to another AWS Region* (Amazon Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-backup-copy.html>
- AWS. *Amazon Redshift announces hands-off automated cross-region backups* (29/10/2026). <https://aws.amazon.com/about-aws/whats-new/2026/10/redshift-automated-cross-region-backups/>
- AWS. *Using versioning in S3 buckets*. <https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html>
- AWS. *Replicating objects within and across Regions* (Amazon S3). <https://docs.aws.amazon.com/AmazonS3/latest/userguide/replication.html>
- AWS. *Query Iceberg table data: time travel and version travel* (Amazon Athena). <https://docs.aws.amazon.com/athena/latest/ug/querying-iceberg-time-travel-and-version-travel-queries.html>
- Apache Iceberg. *Spark Procedures: rollback_to_snapshot*. <https://iceberg.apache.org/docs/latest/spark-procedures/>
