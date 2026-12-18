from svg import D
d = D(1400, 800, "Arquitectura de referencia de la UD7",
      "Lago de datos, transformación y almacén de datos en la cuenta de empresa · región eu-south-2")
# Región
d.group(190, 110, 1050, 650, "Región Europa (España) · eu-south-2", "#00A4A6", dash=True, fill="#FBFEFE")
# Origen
d.svc(95, 400, "database", "BD", ["Base de datos", "tienda"])
d.note(30, 470, 140, 52, ["Exportación", "mensual en CSV"])
# Fila superior: rastreador, catálogo, Lake Formation
d.svc(330, 210, "analytics", "Glue", ["Rastreador", "de AWS Glue"])
d.svc(560, 210, "analytics", "Glue", ["AWS Glue", "Data Catalog"])
d.svc(790, 210, "analytics", "LF", ["AWS Lake", "Formation"])
# Bucket del lago
d.group(240, 320, 640, 170, "Amazon S3 · rgcenteno-abdan-datalake", "#3F8624", icon="S3")
d.svc(330, 400, "storage", "S3", ["Zona raw/", "CSV (anio=/mes=)"])
d.svc(790, 400, "storage", "S3", ["Zona curated/", "tabla Iceberg ventas"])
# ETL entre zonas (fuera del bucket, debajo)
d.svc(560, 570, "analytics", "ETL", ["Trabajo ETL de Glue", "(mensual, incremental)"])
# Athena
d.svc(1020, 210, "analytics", "Athena", ["Amazon Athena", "grupo de trabajo"])
# VPC con Redshift
d.group(920, 330, 300, 250, "vpc-abdan · subredes privadas", "#8C4FFF", icon="VPC")
d.svc(1000, 440, "analytics", "RS", ["Redshift", "Serverless"])
d.svc(1140, 440, "storage", "GW", ["Endpoint de", "puerta de enlace S3"], size=44)
d.note(940, 520, 260, 44, ["4–8 RPU · sin acceso público", "enrutamiento de VPC mejorado"])
# Usuarios
d.svc(1320, 300, "user", "USR", ["Analistas y", "cuadros de mando"])
# Barra inferior
d.group(240, 650, 980, 95, "Seguridad, supervisión y auditoría", "#DD344C", dash=True)
d.svc(330, 700, "security", "KMS", ["AWS KMS"], size=40)
d.svc(520, 700, "mgmt", "CW", ["CloudWatch"], size=40)
d.svc(710, 700, "mgmt", "CT", ["CloudTrail"], size=40)
d.svc(900, 700, "integration", "EB", ["EventBridge"], size=40)
d.svc(1090, 700, "integration", "SNS", ["Amazon SNS"], size=40)
# Flechas
d.arrow([(125, 400), (300, 400)], "#3F8624", label="1 · CSV", lpos=(200, 392))
d.arrow([(330, 370), (330, 280)], "#8C4FFF", dash=True, label="2 · esquema", lpos=(385, 318))
d.arrow([(360, 210), (530, 210)], "#8C4FFF")
d.arrow([(330, 466), (330, 570), (530, 570)], "#8C4FFF", label="3 · ventas nuevas", lpos=(420, 562))
d.arrow([(590, 570), (790, 570), (790, 470)], "#8C4FFF", label="MERGE INTO", lpos=(690, 562))
d.arrow([(760, 210), (590, 210)], "#DD344C", both=True, label="permisos", lpos=(675, 202), lcolor="#DD344C")
d.arrow([(990, 210), (820, 210)], "#DD344C", dash=True)
d.arrow([(1000, 280), (822, 390)], "#8C4FFF", label="4 · SQL", lpos=(930, 318))
d.arrow([(970, 445), (822, 412)], "#8C4FFF", label="5 · Spectrum / COPY", lpos=(1060, 392))
d.arrow([(1290, 290), (1050, 215)], "#232F3E", label="consultas", lpos=(1180, 245))
d.arrow([(1290, 315), (1030, 430)], "#232F3E", label="6 · informes", lpos=(1180, 372))
d.save("ud7-arquitectura-referencia.svg")
