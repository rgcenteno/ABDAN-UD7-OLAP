# UD7 · 11. Cifrado

## 1. Introducción

Un sistema OLAP guarda datos en muchos lugares: los ficheros del lago, los resultados de Athena, los ficheros temporales y los registros de Glue, los marcadores de los trabajos, el almacenamiento gestionado de Redshift y sus instantáneas. **Todos** deben estar cifrados, y en un sistema con datos personales lo habitual es exigir que lo estén con una **clave propia**, cuyo uso queda auditado y cuyo acceso se controla con una política.

El criterio b) del RA7 pide configurar los parámetros de cifrado, **incluyendo la creación de claves de cifrado, vía IaC**. Este documento recorre los parámetros de cifrado de cada servicio y termina con una plantilla de CloudFormation que los configura todos.

### Objetivos

- Distinguir los tipos de claves de AWS KMS y justificar el uso de una clave administrada por el cliente.
- Configurar el cifrado del lago, de Glue, de Athena y de Redshift Serverless con la misma clave.
- Asegurar el cifrado en tránsito.
- Interpretar una plantilla de CloudFormation que crea la clave y aplica el cifrado.

---

## 2. Claves de AWS KMS

| Tipo de clave | Quién la administra | Política de la clave | Auditoría en CloudTrail | Ejemplo |
| --- | --- | --- | --- | --- |
| **Propiedad de AWS** (*AWS owned key*) | AWS, compartida entre cuentas | No visible | No | Cifrado predeterminado de Redshift Serverless |
| **Administrada por AWS** (*AWS managed key*) | AWS, una por servicio y cuenta | No modificable | Sí | `aws/s3`, `aws/glue` |
| **Administrada por el cliente** (*customer managed key*) | El cliente | Propia y modificable | Sí | `alias/rgcenteno-abdan-olap` |

Una **clave administrada por el cliente** permite:

- Decidir con su **política** qué roles pueden cifrar y descifrar: aunque alguien obtenga acceso al *bucket*, no podrá leer los datos sin permiso sobre la clave.
- **Auditar** cada uso de la clave en CloudTrail (qué servicio y qué rol la usó, y cuándo).
- Activar la **rotación automática** del material de la clave.
- **Desactivar** la clave para bloquear de inmediato el acceso a todos los datos que protege.

Las claves de KMS son **regionales**: la clave del sistema OLAP se crea en `eu-south-2`, junto a los datos (documento 2).

=== "Consola AWS"

    1. **AWS KMS → Claves administradas por el cliente → Crear clave**. **Tipo**: **Simétrica**; **Uso**: **Cifrar y descifrar**. **Siguiente**.
    2. **Alias**: `rgcenteno-abdan-olap`. **Descripción**: `Clave del sistema OLAP de rgcenteno`. **Siguiente**.
    3. **Administradores de la clave**: el propio usuario. **Usuarios de la clave**: los roles `ABDAN-Glue` y `ABDAN-Redshift`. **Siguiente** y **Finalizar**.
    4. Abrir la clave → pestaña **Rotación de claves** → activar la **rotación automática** (anual por defecto).

=== "AWS CLI"

    ```bash
    KEY_ID=$(aws kms create-key --description "Clave del sistema OLAP de $username" \
        --query KeyMetadata.KeyId --output text)
    aws kms create-alias --alias-name alias/$username-abdan-olap --target-key-id $KEY_ID
    aws kms enable-key-rotation --key-id $KEY_ID
    KEY_ARN=$(aws kms describe-key --key-id $KEY_ID --query KeyMetadata.Arn --output text)

    # La política predeterminada solo autoriza a la cuenta: hay que añadir los roles
    # de servicio (ver la plantilla del apartado 8) con aws kms put-key-policy
    aws kms get-key-rotation-status --key-id $KEY_ID
    ```

---

## 3. Cifrado del lago de datos (S3)

Desde 2023, S3 cifra todos los objetos nuevos con **SSE-S3** de forma predeterminada. Para usar la clave propia se cambia el **cifrado predeterminado** del *bucket* a **SSE-KMS** y se activa la **clave de bucket** (*S3 Bucket Key*), que reduce drásticamente el número de llamadas a KMS y, con ellas, su coste.

=== "Consola AWS"

    1. **S3 → `rgcenteno-abdan-datalake` → Propiedades → Cifrado predeterminado → Editar**.
    2. **Tipo de cifrado**: **Cifrado del lado del servidor con claves de AWS KMS (SSE-KMS)**. **Clave**: `rgcenteno-abdan-olap`.
    3. **Clave de bucket**: **Habilitar**. **Guardar cambios**.

=== "AWS CLI"

    ```bash
    aws s3api put-bucket-encryption --bucket $BUCKET --server-side-encryption-configuration "{
      \"Rules\": [{
        \"ApplyServerSideEncryptionByDefault\": {\"SSEAlgorithm\": \"aws:kms\", \"KMSMasterKeyID\": \"$KEY_ARN\"},
        \"BucketKeyEnabled\": true }]}"

    aws s3api get-bucket-encryption --bucket $BUCKET
    ```

!!! warning "Los objetos existentes no se vuelven a cifrar"
    El cifrado predeterminado se aplica a los objetos **nuevos**. Los ficheros subidos antes siguen cifrados con SSE-S3. Para cifrarlos con la clave propia hay que copiarlos sobre sí mismos (`aws s3 cp s3://$BUCKET/raw/ s3://$BUCKET/raw/ --recursive --sse aws:kms --sse-kms-key-id $KEY_ARN`) o recrearlos. En las tablas Iceberg, los ficheros nuevos (cargas y compactaciones) ya usarán la clave.

Todos los roles que leen el lago (Glue, Athena a través del usuario, Redshift Spectrum) necesitan ahora `kms:Decrypt` sobre la clave, y los que escriben, `kms:GenerateDataKey`.

---

## 4. Cifrado en AWS Glue

Glue escribe datos en tres sitios además del destino del trabajo: **S3** (ficheros temporales y de salida), **CloudWatch Logs** (registros) y los **marcadores**. Su cifrado se configura en una **configuración de seguridad** (*security configuration*) que se asocia a los trabajos y rastreadores:

| Opción | Valor | Protege |
| --- | --- | --- |
| Cifrado de S3 | SSE-KMS con `rgcenteno-abdan-olap` | Datos que el trabajo escribe en S3 |
| Cifrado de CloudWatch Logs | SSE-KMS con `rgcenteno-abdan-olap` | Registros de los trabajos y rastreadores |
| Cifrado de los marcadores de trabajo | CSE-KMS con `rgcenteno-abdan-olap` | Estado de los marcadores |

=== "Consola AWS"

    1. **AWS Glue → Data Catalog → Configuraciones de seguridad** (*Security configurations*) → **Agregar configuración de seguridad**.
    2. **Nombre**: `rgcenteno-abdan-segcfg`. Activar **Cifrado de S3** (SSE-KMS), **Cifrado de CloudWatch Logs** y **Cifrado de marcadores de trabajo**, con la clave `rgcenteno-abdan-olap`. **Crear**.
    3. En el trabajo `rgcenteno-abdan-etl-ventas` → **Detalles del trabajo** → **Propiedades avanzadas** → **Configuración de seguridad**: `rgcenteno-abdan-segcfg`. **Guardar**. Igual en el rastreador (**Editar → Configuración de seguridad**).

=== "AWS CLI"

    ```bash
    aws glue create-security-configuration --name $username-abdan-segcfg \
      --encryption-configuration "{
        \"S3Encryption\": [{\"S3EncryptionMode\": \"SSE-KMS\", \"KmsKeyArn\": \"$KEY_ARN\"}],
        \"CloudWatchEncryption\": {\"CloudWatchEncryptionMode\": \"SSE-KMS\", \"KmsKeyArn\": \"$KEY_ARN\"},
        \"JobBookmarksEncryption\": {\"JobBookmarksEncryptionMode\": \"CSE-KMS\", \"KmsKeyArn\": \"$KEY_ARN\"}}"

    aws glue update-crawler --name $username-abdan-crawler-raw \
        --crawler-security-configuration $username-abdan-segcfg
    # En el trabajo: añadir "SecurityConfiguration" en el JSON de update-job (documento 6)
    ```

!!! info "Registros cifrados en otro grupo"
    Para cifrar los registros, la **política de la clave** debe permitir su uso al servicio CloudWatch Logs de la región (ver la plantilla del apartado 8). Con el cifrado de registros activado, Glue escribe los registros en grupos cuyo nombre **incluye el de la configuración de seguridad**, distintos de los grupos predeterminados del documento 6: hay que tenerlo en cuenta al buscar los errores y al fijar la retención.

**Cifrado del catálogo.** Los metadatos del Glue Data Catalog (definiciones de tablas) también pueden cifrarse con una clave de KMS. Es una opción **de la cuenta y la región**, no de cada base de datos: en la cuenta de empresa la configura el profesorado para todo el catálogo.

---

## 5. Cifrado en Athena

Athena escribe los **resultados** de las consultas en S3. Su cifrado se impone en el **grupo de trabajo** (documento 4), que se cambia de SSE-S3 a SSE-KMS con la clave propia. Los datos que escriben `INSERT`, `CTAS`, `OPTIMIZE` o `MERGE` en las tablas siguen el cifrado predeterminado del *bucket*.

=== "Consola AWS"

    1. **Athena → Grupos de trabajo** → `rgcenteno-abdan-athena` → **Editar**.
    2. **Cifrar los resultados de las consultas**: **SSE_KMS**, clave `rgcenteno-abdan-olap`. **Guardar cambios**.

=== "AWS CLI"

    ```bash
    aws athena update-work-group --work-group $WG_ATHENA --configuration-updates "{
      \"ResultConfigurationUpdates\": {
        \"EncryptionConfiguration\": {\"EncryptionOption\": \"SSE_KMS\", \"KmsKey\": \"$KEY_ARN\"}}}"
    ```

---

## 6. Cifrado en Redshift Serverless

Redshift Serverless cifra **siempre** los datos y las instantáneas; por defecto, con una clave propiedad de AWS. La clave se configura en el **espacio de nombres** y puede cambiarse a una clave administrada por el cliente sin que cambien los datos. El cambio tarda del orden de 15 minutos por cada 8 TB y, mientras dura, no pueden realizarse otras operaciones en el espacio de nombres.

=== "Consola AWS"

    1. **Redshift sin servidor → Configuración del espacio de nombres** → `rgcenteno-abdan-ns` → pestaña **Seguridad y cifrado** → **Editar**.
    2. **Personalizar la configuración de cifrado** → clave `rgcenteno-abdan-olap`. **Guardar cambios**.

=== "AWS CLI"

    ```bash
    aws redshift-serverless update-namespace --namespace-name $NS --kms-key-id $KEY_ARN

    aws redshift-serverless get-namespace --namespace-name $NS \
        --query "namespace.{Estado:status,Clave:kmsKeyId}"
    ```

!!! danger "No hay vuelta atrás a la clave de AWS"
    Una vez que el espacio de nombres usa una clave administrada por el cliente, **no puede volver** a una clave propiedad de AWS: habría que crear un espacio de nombres nuevo. Además, si la clave se desactiva o se programa su eliminación, el almacén y sus instantáneas quedan **inaccesibles**.

Las exportaciones con `UNLOAD` pueden cifrarse con una clave concreta:

```sql
UNLOAD ('SELECT * FROM dw.ventas WHERE fecha_venta >= ''2026-01-01''')
TO 's3://rgcenteno-abdan-datalake/exportaciones/ventas_2026_'
IAM_ROLE default
FORMAT AS PARQUET
KMS_KEY_ID '<arn-de-la-clave>' ENCRYPTED;
```

---

## 7. Cifrado en tránsito

| Conexión | Mecanismo |
| --- | --- |
| Clientes ↔ S3, Glue, Athena, Redshift Data API | HTTPS (TLS) |
| Clientes ↔ punto de enlace de Redshift (5439) | TLS. En los grupos de trabajo nuevos, el parámetro `require_ssl` vale `true` por defecto y Redshift exige TLS 1.2 como mínimo |
| Redshift ↔ S3 (`COPY`, `UNLOAD`, Spectrum) | TLS, por la VPC gracias al enrutamiento mejorado |
| Glue (Spark) entre trabajadores | Tráfico dentro de la red administrada por AWS |

Para garantizar que **nadie** accede al lago sin cifrar, se añade al *bucket* la política que deniega las peticiones sin TLS, la misma que se usó en la UD5:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "DenegarSinTLS",
    "Effect": "Deny",
    "Principal": "*",
    "Action": "s3:*",
    "Resource": ["arn:aws:s3:::rgcenteno-abdan-datalake", "arn:aws:s3:::rgcenteno-abdan-datalake/*"],
    "Condition": { "Bool": { "aws:SecureTransport": "false" } }
  }]
}
```

---

## 8. Cifrado mediante IaC

!!! warning "Contenido informativo"
    La infraestructura como código **no se evalúa en este módulo**: se trabaja en el módulo *Despliegue de servicios administrados en la nube*. Aquí se muestra para cumplir el criterio b), que pide crear las claves y configurar el cifrado mediante IaC, y para ver en un solo fichero todos los parámetros de este documento.

La plantilla [`scripts/ud7-olap-cifrado.yaml`](scripts/ud7-olap-cifrado.yaml) crea, en una pila independiente, los recursos con el sufijo `-iac` para no interferir con los creados a mano:

| Recurso de la plantilla | Tipo | Parámetros de cifrado |
| --- | --- | --- |
| `ClaveOlap` | `AWS::KMS::Key` | `EnableKeyRotation: true`; política que autoriza a la cuenta, a los roles `ABDAN-Glue` y `ABDAN-Redshift` y a CloudWatch Logs para los grupos `/aws-glue/*` |
| `AliasClaveOlap` | `AWS::KMS::Alias` | `alias/rgcenteno-abdan-olap-iac` |
| `BucketLago` | `AWS::S3::Bucket` | `SSEAlgorithm: aws:kms` con la clave y `BucketKeyEnabled: true` |
| `PoliticaBucketLago` | `AWS::S3::BucketPolicy` | Denegación sin TLS (`aws:SecureTransport`) |
| `ConfiguracionSeguridadGlue` | `AWS::Glue::SecurityConfiguration` | SSE-KMS en S3 y CloudWatch, CSE-KMS en los marcadores |
| `GrupoTrabajoAthena` | `AWS::Athena::WorkGroup` | Resultados con `SSE_KMS` y la clave |
| `EspacioNombresRedshift` | `AWS::RedshiftServerless::Namespace` | `KmsKeyId` con la clave. Sin grupo de trabajo, para no generar coste de cómputo |

Fragmento de la clave y del cifrado del *bucket*:

```yaml
ClaveOlap:
  Type: AWS::KMS::Key
  Properties:
    Description: !Sub "Clave del sistema OLAP de ${Username} (UD7)"
    EnableKeyRotation: true
    KeyPolicy:
      Version: "2012-10-17"
      Statement:
        - Sid: AdministracionDeLaCuenta
          Effect: Allow
          Principal: { AWS: !Sub "arn:aws:iam::${AWS::AccountId}:root" }
          Action: "kms:*"
          Resource: "*"
        # ... uso por ABDAN-Glue, ABDAN-Redshift y CloudWatch Logs

BucketLago:
  Type: AWS::S3::Bucket
  Properties:
    BucketName: !Sub "${Username}-abdan-datalake-iac"
    BucketEncryption:
      ServerSideEncryptionConfiguration:
        - ServerSideEncryptionByDefault:
            SSEAlgorithm: aws:kms
            KMSMasterKeyID: !GetAtt ClaveOlap.Arn
          BucketKeyEnabled: true
```

=== "Consola AWS"

    1. **CloudFormation → Pilas → Crear pila → Con recursos nuevos**. **Cargar un archivo de plantilla**: `ud7-olap-cifrado.yaml`. **Siguiente**.
    2. **Nombre de la pila**: `rgcenteno-abdan-cifrado`. Parámetros: `Username` = `rgcenteno`; `GlueRoleArn` y `RedshiftRoleArn` = los ARN de `ABDAN-Glue` y `ABDAN-Redshift`. **Siguiente**, **Siguiente** y **Enviar**.
    3. En la pestaña **Salidas**, consultar el ARN de la clave y el nombre del *bucket*.

=== "AWS CLI"

    ```bash
    aws cloudformation deploy --stack-name $username-abdan-cifrado \
        --template-file ud7-olap-cifrado.yaml \
        --parameter-overrides Username=$username \
            GlueRoleArn=arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Glue \
            RedshiftRoleArn=arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Redshift

    aws cloudformation describe-stacks --stack-name $username-abdan-cifrado \
        --query "Stacks[0].Outputs" --output table
    ```

!!! note "Eliminación de la pila"
    Al eliminar la pila, CloudFormation **programa la eliminación** de la clave de KMS con un periodo de espera (entre 7 y 30 días) en lugar de borrarla de inmediato, y no puede borrar el *bucket* si contiene objetos. Ambos comportamientos protegen frente a la pérdida accidental de datos.

---

## 9. Ideas clave

- Una clave administrada por el cliente controla con su política quién puede descifrar, audita cada uso y puede rotarse o desactivarse.
- En el lago: cifrado predeterminado SSE-KMS con clave de bucket; los objetos existentes no se recifran solos.
- En Glue: una configuración de seguridad cifra S3, los registros y los marcadores.
- En Athena: el grupo de trabajo impone el cifrado SSE-KMS de los resultados.
- En Redshift Serverless: la clave se configura en el espacio de nombres; una vez propia, no puede volver a la de AWS.
- El cifrado en tránsito se garantiza con TLS y con la política que deniega el acceso sin TLS.

---

## 10. Preguntas de autoevaluación

1. Tras cambiar el cifrado del *bucket* a SSE-KMS, el trabajo de Glue falla con `AccessDenied` al leer `raw/` aunque el rol tiene `s3:GetObject`. ¿Cuál es la causa probable?

    ??? success "Solución"

        Los objetos nuevos (o recifrados) están cifrados con la clave propia, y el rol `ABDAN-Glue` no tiene permiso `kms:Decrypt` sobre ella (ni en su política IAM ni en la política de la clave). Hay que autorizarlo como usuario de la clave.

2. ¿Qué ventaja tiene usar una clave administrada por el cliente en lugar de la clave propiedad de AWS para Redshift Serverless? ¿Qué riesgo añade?

    ??? success "Solución"

        Permite controlar con la política de la clave quién puede usarla, auditar su uso en CloudTrail, rotarla y desactivarla para bloquear el acceso. El riesgo es que, si la clave se desactiva o se elimina, el almacén y sus instantáneas quedan inaccesibles, y que no se puede volver a la clave de AWS.

3. ¿Por qué se activa la clave de *bucket* al usar SSE-KMS en el lago?

    ??? success "Solución"

        Porque sin ella cada objeto que se escribe o se lee requiere una llamada a KMS. Con muchos ficheros (consultas de Athena, trabajos de Spark) el número de llamadas y su coste crecen mucho, e incluso pueden alcanzarse las cuotas de KMS. La clave de *bucket* genera claves de datos a nivel de *bucket* y reduce esas llamadas.

4. En la plantilla, ¿por qué la política de la clave incluye al servicio `logs.eu-south-2.amazonaws.com`?

    ??? success "Solución"

        Porque la configuración de seguridad de Glue cifra los registros de CloudWatch Logs con la clave, y es el servicio CloudWatch Logs quien la usa. La condición limita ese uso a los grupos de registros `/aws-glue/*` de la cuenta.

---

## Referencias

- AWS. *AWS KMS keys* (tipos de clave). <https://docs.aws.amazon.com/kms/latest/developerguide/concepts.html#kms_keys>
- AWS. *Rotate AWS KMS keys*. <https://docs.aws.amazon.com/kms/latest/developerguide/rotate-keys.html>
- AWS. *Using server-side encryption with AWS KMS keys (SSE-KMS)* y *Reducing the cost of SSE-KMS with Amazon S3 Bucket Keys*. <https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-key.html>
- AWS. *Encrypting data written by AWS Glue* (configuraciones de seguridad). <https://docs.aws.amazon.com/glue/latest/dg/encryption-security-configuration.html>
- AWS. *Encrypting your Data Catalog*. <https://docs.aws.amazon.com/glue/latest/dg/encrypt-glue-data-catalog.html>
- AWS. *Encrypt Athena query results stored in Amazon S3*. <https://docs.aws.amazon.com/athena/latest/ug/encrypting-query-results-stored-in-s3.html>
- AWS. *Changing the AWS KMS key for a namespace* (Amazon Redshift Serverless). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-workgroups-and-namespaces-rotate-kms-key.html>
- AWS. *Amazon Redshift announces enhanced default security configurations for new warehouses* (28/01/2025). <https://aws.amazon.com/about-aws/whats-new/2025/01/amazon-redshift-default-security-configurations-new-warehouses>
- AWS. *AWS::KMS::Key*, *AWS::Glue::SecurityConfiguration*, *AWS::RedshiftServerless::Namespace* (AWS CloudFormation Template Reference). <https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-kms-key.html>
