# UD7 · Ampliación: modo express, zero-ETL y QuickSight

!!! info "Contenido de ampliación"
    Esta página es **opcional**: no forma parte del núcleo de la unidad ni es necesaria para las prácticas.

## 1. Redshift Serverless con configuración *express*

El 1 de diciembre de 2026 AWS presentó la **configuración *express*** de Redshift Serverless: un punto de enlace regional, administrado por el servicio, contra el que se lanzan consultas SQL **sin crear** grupos de trabajo, espacios de nombres ni configuración de red. Lee los datos donde están (tablas del Glue Data Catalog en S3, incluidas Iceberg, y S3 Tables) con el mismo motor y el mismo SQL que Redshift.

| Aspecto | Redshift Serverless (grupo de trabajo) | Configuración *express* |
| --- | --- | --- |
| Preparación | Espacio de nombres, grupo de trabajo, VPC, subredes | Activación única por cuenta y región |
| Capacidad | Capacidad base configurable (4–512 RPU) | Base fija de 64 RPU gestionada por el servicio |
| Almacenamiento propio | Sí (RMS), con instantáneas | No: lee los datos en su ubicación |
| `COPY` en tablas persistentes, EVR | Sí | No |

Para un administrador, el modo *express* resulta interesante para consultas exploratorias sobre el lago, pero no sustituye al grupo de trabajo cuando se necesitan tablas propias, copias de seguridad o tráfico por la VPC, como en esta unidad. Conviene comprobar su disponibilidad en `eu-south-2` antes de usarlo.

## 2. Integraciones *zero-ETL*

Las integraciones ***zero-ETL*** replican de forma continua y sin procesos ETL que mantener los datos de una base de datos transaccional en Redshift (o en el lago): por ejemplo, de **Aurora MySQL**, **Aurora PostgreSQL**, **RDS for MySQL** o **DynamoDB** a Redshift. En la arquitectura de la unidad, la exportación mensual de ventas a CSV podría sustituirse por una integración *zero-ETL* desde la base de datos de la tienda, con datos disponibles para el análisis en segundos.

Su administración incluye elegir el filtro de tablas, supervisar la latencia de replicación y tener en cuenta que el destino se cifra y se protege como cualquier otra base de datos de Redshift.

## 3. Amazon QuickSight

**Amazon QuickSight** es el servicio de inteligencia de negocio de AWS: cuadros de mando interactivos y análisis visuales que se conectan a Athena, Redshift y otras fuentes. Puede importar los datos a su motor en memoria (SPICE) o consultar la fuente en cada visualización. Respeta los permisos de Lake Formation cuando consulta a través de Athena, de modo que un analista sin acceso a `coste_unitario` tampoco lo verá en un cuadro de mando.

## Referencias

- AWS. *Amazon Redshift Serverless with express configuration*. <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-express-differences.html>
- AWS. *Zero-ETL integrations* (Amazon Redshift). <https://docs.aws.amazon.com/redshift/latest/mgmt/zero-etl-using.html>
- AWS. *What is Amazon QuickSight?* <https://docs.aws.amazon.com/quicksight/latest/user/welcome.html>
