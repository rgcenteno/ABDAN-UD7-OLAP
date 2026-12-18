# UD7 · Ampliación: Amazon EMR

!!! info "Contenido de ampliación"
    Esta página es **opcional**: no forma parte del núcleo de la unidad ni es necesaria para las prácticas.

## 1. Qué es Amazon EMR

**Amazon EMR** es la plataforma administrada de AWS para ejecutar marcos de procesamiento de datos de código abierto: Apache Spark, Hive, Trino, HBase, Flink, Iceberg, entre otros. Donde AWS Glue ofrece trabajos de Spark sin servidor con una configuración mínima, EMR ofrece **más control** sobre las versiones, la configuración y la infraestructura, a cambio de más administración.

## 2. Opciones de despliegue

| Opción | Infraestructura | Caso de uso |
| --- | --- | --- |
| **EMR en EC2** | Clúster de instancias EC2 (nodo principal, nodos principales y de tarea) que el cliente dimensiona | Cargas grandes y continuas; necesidad de acceso al sistema operativo o de componentes específicos |
| **EMR Serverless** | Sin servidor: se envían trabajos a una aplicación y EMR asigna la capacidad | Trabajos de Spark o Hive puntuales sin administrar clústeres |
| **EMR en EKS** | Pods de un clúster de Kubernetes existente | Organizaciones que ya ejecutan sus cargas en Kubernetes |

## 3. EMR frente a Glue

| Aspecto | AWS Glue | Amazon EMR |
| --- | --- | --- |
| Administración | Mínima | De mínima (Serverless) a alta (EC2) |
| Marcos | Spark, Python, Ray | Spark, Hive, Trino, Flink, HBase, Presto… |
| Integración con el catálogo | Nativa | Configurable (Glue Data Catalog como *metastore*) |
| Coste | DPU-hora | Instancias EC2 + recargo EMR, o vCPU/GB-hora en Serverless |
| Elección típica | ETL periódico de tamaño pequeño o medio | Grandes volúmenes, cargas continuas, ajuste fino |

Ambos usan el **Glue Data Catalog** y pueden leer y escribir las mismas tablas Iceberg, con los permisos de **Lake Formation**. Un mismo lago puede procesarse con Glue y con EMR.

## 4. Administración

Los criterios del RA7 se aplican igual: región y subredes del clúster, cifrado en reposo y en tránsito mediante **configuraciones de seguridad** de EMR, roles IAM del servicio y de las instancias, registros en S3 o CloudWatch, y supervisión con las métricas de CloudWatch (`IsIdle`, `YARNMemoryAvailablePercentage`…). En EMR en EC2 es especialmente importante la **terminación automática** de los clústeres ociosos para no pagar instancias sin uso.

## Referencias

- AWS. *What is Amazon EMR?* <https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-what-is-emr.html>
- AWS. *What is Amazon EMR Serverless?* <https://docs.aws.amazon.com/emr/latest/EMR-Serverless-UserGuide/emr-serverless.html>
- AWS. *Use the AWS Glue Data Catalog with Spark on Amazon EMR*. <https://docs.aws.amazon.com/emr/latest/ReleaseGuide/emr-spark-glue.html>
