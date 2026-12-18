# UD7 · 2. Elección de la región y replicación

## 1. Introducción

Antes de crear el primer recurso de un sistema analítico hay que decidir **dónde** se despliega. La decisión condiciona el cumplimiento normativo, la latencia, el coste y, como se verá, **qué funciones están disponibles**: no todos los servicios ni todas sus opciones se ofrecen en todas las regiones.

El criterio a) del RA7 pide seleccionar la región y, en su caso, la replicación entre zonas o regiones, asegurando la latencia y el coste y respetando la residencia de los datos. En la UD4 se aplicó el mismo razonamiento a las bases de datos transaccionales; aquí se adapta a un sistema compuesto por varios servicios que deben estar en la misma región.

### Objetivos

- Aplicar los criterios de residencia, latencia, disponibilidad de funciones y coste a un sistema OLAP.
- Comprobar la disponibilidad regional de un servicio y de sus funciones.
- Distinguir la alta disponibilidad dentro de la región de la replicación entre regiones.
- Justificar la región elegida para la unidad.

---

## 2. Criterios para elegir la región

### 2.1. Residencia de los datos

Los datos de ventas incluyen identificadores de clientes y su provincia: son **datos personales** sujetos al Reglamento General de Protección de Datos (RGPD). El RGPD no prohíbe almacenar datos fuera de la Unión Europea, pero las transferencias internacionales exigen garantías adicionales. Muchas organizaciones (y muchos contratos con la Administración) establecen además que los datos **residan en la UE o en España**.

Con AWS, los datos almacenados en una región **no salen de ella** salvo que el cliente lo configure (por ejemplo, con replicación entre regiones). Elegir una región europea es, por tanto, la forma más directa de cumplir un requisito de residencia. La región **Europa (España)** (`eu-south-2`), situada en Aragón, mantiene los datos en territorio español.

!!! warning "La residencia afecta también a las copias"
    Si los datos deben permanecer en la UE, **las copias de seguridad y las réplicas también**. Una copia de instantáneas a `us-east-1` incumpliría el requisito aunque el sistema principal esté en Madrid o en Aragón. Por eso la región de destino de la replicación (apartado 5) se elige con los mismos criterios.

### 2.2. Latencia y localidad de los datos

En un sistema OLAP la latencia de red con los usuarios importa menos que en una aplicación web: una consulta analítica tarda segundos y su resultado ocupa poco. Lo que sí importa es la **localidad entre los servicios**:

- **Athena, Glue y Redshift Spectrum leen los datos de S3.** Si el *bucket* está en otra región, cada consulta transfiere los datos entre regiones: es más lento y se paga la transferencia.
- **El catálogo de Glue es regional.** Las tablas de una región no se ven desde otra.
- **Las claves de KMS son regionales.** Un servicio solo puede usar una clave de su misma región (salvo las claves multirregión).

La regla práctica es desplegar **todos los componentes del sistema analítico en la misma región** que los datos de origen.

### 2.3. Disponibilidad de los servicios y funciones

Un servicio puede estar disponible en una región y **algunas de sus funciones no**. Antes de diseñar hay que comprobar cada función que se va a usar:

| Comprobación | Dónde consultarla |
| --- | --- |
| El servicio existe en la región | *AWS Services by Region* (Lista de servicios por región) |
| Puntos de enlace y cuotas del servicio | *AWS General Reference → Service endpoints and quotas* |
| Funciones concretas | Página «Supported Regions» o «Considerations» de la documentación de cada servicio |

En la región de España, por ejemplo:

| Servicio o función | Disponible en `eu-south-2` |
| --- | --- |
| AWS Glue, Amazon Athena, AWS Lake Formation | Sí |
| Amazon Redshift Serverless | Sí |
| Capacidad base mínima de 4 RPU en Redshift Serverless | Sí (desde noviembre de 2025) |
| **Optimizadores de tablas del Glue Data Catalog** (compactación, retención de instantáneas y borrado de huérfanos automáticos) | **No** (consultado en diciembre de 2026) |
| Uso compartido de datos de Redshift **entre regiones** | No |

La ausencia de los optimizadores automáticos no impide trabajar con Iceberg: la compactación y la retención se realizan con las sentencias `OPTIMIZE` y `VACUUM` de Athena, como se explica en el documento 9. Es un ejemplo real de cómo la región condiciona el diseño.

### 2.4. Coste

Los precios de un mismo servicio **varían entre regiones**. Para comparar se utiliza la página de precios de cada servicio (seleccionando la región) o **AWS Pricing Calculator**. En un sistema OLAP conviene revisar:

- **Athena:** precio por TB escaneado.
- **Glue:** precio por DPU-hora de los trabajos y de los rastreadores; almacenamiento y peticiones del catálogo por encima del nivel gratuito.
- **Redshift Serverless:** precio por RPU-hora y por GB-mes de almacenamiento gestionado.
- **S3:** almacenamiento por GB-mes según la clase, peticiones y **transferencia entre regiones**.

Una región más económica puede salir cara si obliga a mover datos entre regiones o incumple la residencia. El coste es el último criterio, no el primero.

---

## 3. La región en la consola y en la AWS CLI

La región se elige **antes** de crear cada recurso: en la consola, en el selector de la esquina superior derecha; en la AWS CLI, con la opción `--region` o con la variable de entorno `AWS_REGION`.

=== "Consola AWS"

    1. Abrir el **selector de región** de la barra superior.
    2. Elegir **Europa (España) eu-south-2**.
    3. Comprobar que la región se mantiene al cambiar de servicio: el catálogo de Glue, Athena y Redshift muestran solo los recursos de la región seleccionada.

=== "AWS CLI"

    ```bash
    # Variables utilizadas en todos los ejemplos de la unidad
    export AWS_REGION=eu-south-2
    export username=rgcenteno

    # Comprobar la región efectiva y la identidad
    aws configure get region
    aws sts get-caller-identity

    # Listar las regiones habilitadas en la cuenta
    aws ec2 describe-regions --query "Regions[].RegionName" --output text
    ```

Para comprobar desde la CLI si un servicio está disponible en una región, se puede consultar el parámetro público que AWS mantiene en Systems Manager:

```bash
aws ssm get-parameters-by-path \
    --path /aws/service/global-infrastructure/regions/eu-south-2/services \
    --query "Parameters[].Value" --output text | tr '\t' '\n' | grep -E "glue|athena|redshift|lakeformation"
```

---

## 4. Alta disponibilidad dentro de la región

Una región está formada por varias **zonas de disponibilidad** (AZ). Los servicios del sistema OLAP protegen los datos frente al fallo de una AZ de forma distinta:

| Componente | Comportamiento ante el fallo de una AZ |
| --- | --- |
| Amazon S3 (clases estándar) | Los objetos se almacenan de forma redundante en al menos tres AZ. |
| Glue Data Catalog, Athena, trabajos de Glue | Servicios regionales administrados: AWS gestiona su disponibilidad. |
| Redshift Serverless | Los datos están en el almacenamiento gestionado de Redshift (RMS), respaldado por S3. El grupo de trabajo se despliega en subredes de **varias AZ** (dos como mínimo; tres si se activa el enrutamiento de VPC mejorado). |
| Redshift aprovisionado | Opción **Multi-AZ** para clústeres RA3: el cómputo se aprovisiona en dos AZ con un único punto de enlace. |

Para la unidad, la disponibilidad multi-AZ se obtiene al desplegar Redshift Serverless en las **tres subredes privadas** de `vpc-abdan` (`PrivateSubnet`, `PrivateSubnet2` y `PrivateSubnet3`), cada una en una AZ distinta. Son tres porque el grupo de trabajo utiliza el enrutamiento de VPC mejorado (documento 7).

---

## 5. Replicación entre regiones

La replicación a otra región protege frente a un desastre que afecte a toda la región o permite acercar los datos a usuarios de otro continente. Tiene coste (almacenamiento duplicado y transferencia) y debe respetar la residencia.

| Componente | Mecanismo de replicación entre regiones |
| --- | --- |
| Lago de datos (S3) | **Replicación entre regiones de S3** (CRR), con versionado activado en ambos *buckets*. |
| Redshift Serverless | **Copia automática de instantáneas y puntos de recuperación** a otra región, con su propio periodo de retención. |
| Glue Data Catalog | No se replica de forma nativa: las definiciones de las tablas se recrean en la otra región (con IaC o un rastreador sobre el *bucket* replicado). |
| Claves de KMS | Claves **multirregión** o una clave distinta en la región de destino. |

Con un requisito de residencia en la UE, la región de destino debe ser también europea; por ejemplo, **Europa (Irlanda)** (`eu-west-1`) o **Europa (Fráncfort)** (`eu-central-1`). La configuración de las copias entre regiones se detalla en el documento 10.

---

## 6. Decisión para la unidad

| Criterio | Valoración |
| --- | --- |
| Residencia | Los datos de clientes de la tienda deben quedarse en España → `eu-south-2`. |
| Latencia | Las fuentes (la base de datos de la tienda) y los usuarios están en España. Todos los servicios se despliegan en la misma región. |
| Funciones | Glue, Athena, Lake Formation y Redshift Serverless con 4 RPU están disponibles. Los optimizadores automáticos de Iceberg **no**: se sustituyen por `OPTIMIZE` y `VACUUM` programados. |
| Coste | Se acepta el precio de la región. Se evitan las transferencias entre regiones. |
| Replicación | No se exige recuperación ante la pérdida de la región. Si se exigiera, se copiarían las instantáneas de Redshift y se replicaría el *bucket* a una región de la UE. |

---

## 7. Ideas clave

- Todos los componentes del sistema analítico van en la misma región que los datos: S3, catálogo, motores y claves son regionales.
- La residencia de los datos se aplica también a copias y réplicas.
- Hay que comprobar la disponibilidad regional de cada **función**, no solo del servicio: en `eu-south-2` no hay optimizadores automáticos de tablas Iceberg.
- Dentro de la región, la disponibilidad se obtiene con varias AZ; entre regiones, con replicación de S3 y copia de instantáneas de Redshift.

---

## 8. Preguntas de autoevaluación

1. Un analista propone crear el grupo de trabajo de Athena en `eu-west-1` porque el precio por TB escaneado es algo menor, manteniendo el *bucket* en `eu-south-2`. ¿Qué problemas tiene la propuesta?

    ??? success "Solución"

        Athena lee los datos de S3: cada consulta transferiría los datos entre regiones, con más latencia y con coste de transferencia, que puede anular el ahorro. Además, el catálogo de Glue es regional, así que las tablas tendrían que definirse en `eu-west-1`. Si existe un requisito de residencia en España, los resultados de las consultas (que se guardan en S3) también saldrían del país.

2. Un cliente exige que los datos permanezcan en la UE y que el sistema pueda recuperarse si falla toda la región de España. ¿Qué configurarías y en qué región?

    ??? success "Solución"

        Copia automática de las instantáneas de Redshift Serverless y replicación entre regiones del *bucket* de S3 hacia una región de la UE, por ejemplo Irlanda o Fráncfort, con una clave de KMS en la región de destino. El catálogo de Glue se recrearía en la región de destino mediante IaC o un rastreador.

3. ¿Por qué el grupo de trabajo de Redshift Serverless de la unidad necesita tres subredes?

    ??? success "Solución"

        Porque usa el enrutamiento de VPC mejorado (EVR), que exige subredes en tres zonas de disponibilidad. Sin EVR bastarían dos. Usar varias AZ permite que el servicio siga funcionando si falla una de ellas.

4. ¿Dónde comprobarías si una función concreta (por ejemplo, la compactación automática de tablas Iceberg) está disponible en `eu-south-2`?

    ??? success "Solución"

        En la documentación del servicio, en la página de regiones admitidas de esa función («Supported Regions for table optimizers» en la guía de AWS Glue). La lista general de servicios por región solo indica si el servicio existe, no si están todas sus funciones.

---

## Referencias

- AWS. *AWS Services by Region*. <https://aws.amazon.com/about-aws/global-infrastructure/regional-product-services/>
- AWS. *Supported Regions for table optimizers* (AWS Glue Developer Guide). <https://docs.aws.amazon.com/glue/latest/dg/regions-optimizers.html>
- AWS. *Amazon Redshift Serverless now offers 4-RPU Minimum Capacity across more AWS regions* (20/11/2025). <https://aws.amazon.com/about-aws/whats-new/2025/11/amazon-redshift-serverless-4-rpu-minimum-capacity>
- AWS. *Considerations when using Amazon Redshift Serverless* (requisitos de subredes y EVR). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-usage-considerations.html>
- AWS. *Multi-AZ deployment* (Amazon Redshift Management Guide). <https://docs.aws.amazon.com/redshift/latest/mgmt/managing-cluster-multi-az.html>
- AWS. *AWS Regions where data sharing is available* (Amazon Redshift). <https://docs.aws.amazon.com/redshift/latest/dg/data_sharing_regions.html>
- AWS. *Querying the AWS Systems Manager Parameter Store for AWS Regions and services*. <https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-public-parameters-global-infrastructure.html>
- AWS. *Data privacy: GDPR*. <https://aws.amazon.com/compliance/gdpr-center/>
