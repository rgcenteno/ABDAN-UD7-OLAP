from svg import D
# --- Athena ---
d = D(1240, 560, "Funcionamiento de Amazon Athena", "Consulta SQL sin servidor sobre el lago de datos")
d.svc(90, 300, "user", "USR", ["Usuario", "(consola, CLI, API)"])
d.group(260, 130, 330, 380, "Grupo de trabajo rgcenteno-abdan-athena", "#8C4FFF", dash=True)
d.svc(425, 260, "analytics", "Athena", ["Amazon Athena", "(motor Trino)"])
d.note(280, 360, 290, 132, ["Motor: Athena engine version 3", "Resultados: athena-resultados/", "Cifrado de resultados: SSE-KMS", "Límite: 1 GB por consulta",
       "Métricas en CloudWatch: activadas", "Anular configuración del cliente: sí"])
d.svc(820, 180, "analytics", "Glue", ["AWS Glue Data Catalog", "(tablas y particiones)"])
d.group(700, 330, 500, 180, "Amazon S3 · rgcenteno-abdan-datalake", "#3F8624", icon="S3")
d.svc(820, 400, "storage", "S3", ["raw/ y curated/", "(solo particiones y columnas", "necesarias)"])
d.svc(1080, 400, "storage", "S3", ["athena-resultados/"])
d.arrow([(125, 295), (390, 265)], "#232F3E", label="1 · consulta SQL", lpos=(255, 270))
d.arrow([(460, 245), (785, 190)], "#8C4FFF", both=True, label="2 · definición de la tabla", lpos=(620, 205))
d.arrow([(460, 280), (785, 392)], "#3F8624", label="3 · lectura", lpos=(600, 345))
d.arrow([(460, 265), (1045, 385)], "#3F8624", label="4 · resultado", lpos=(940, 352))
d.arrow([(390, 290), (125, 320)], "#232F3E", dash=True, label="5 · filas", lpos=(250, 322))
d.save("ud7-04-athena.svg")

# --- Redshift Serverless ---
d = D(1300, 660, "Componentes de Amazon Redshift Serverless", "El espacio de nombres guarda los datos; el grupo de trabajo aporta el cómputo y la red")
d.group(40, 120, 400, 500, "Espacio de nombres · rgcenteno-abdan-ns", "#8C4FFF", fill="#FAF7FF")
d.note(60, 160, 360, 135, ["Base de datos tienda_dw · esquemas · tablas", "Usuarios y roles de base de datos", "Administrador admin (AWS Secrets Manager)",
       "Clave de AWS KMS", "Roles IAM: ABDAN-Redshift (predeterminado)", "Exportación de registros de auditoría", "Instantáneas y puntos de recuperación"])
d.svc(240, 450, "analytics", "RMS", ["Almacenamiento gestionado", "de Redshift (RMS)", "respaldado por S3"])
d.group(480, 120, 780, 420, "vpc-abdan · eu-south-2", "#8C4FFF", icon="VPC")
d.group(500, 160, 740, 250, "Grupo de trabajo · rgcenteno-abdan-wg", "#7D3AC1", dash=True, fill="#FBF9FF")
for i, (x, az) in enumerate([(510, "a"), (755, "b"), (1000, "c")]):
    d.group(x, 200, 230, 190, f"AZ {az} · PrivateSubnet{'' if i == 0 else i + 1}", "#00A4A6", dash=True, fill="#F4FBFB")
    d.svc(x + 115, 290, "analytics", "ENI", ["Interfaz del punto", "de enlace (5439)"], size=46)
d.note(500, 430, 440, 92, ["Capacidad base 4 RPU · máxima 8 RPU", "Grupo de seguridad rgcenteno-abdan-redshift-sg", "Acceso público: desactivado · EVR: activado",
       "Límites de uso y de consulta"])
d.svc(1110, 460, "storage", "GW", ["Endpoint de puerta", "de enlace de S3"], size=46)
d.svc(1110, 600, "storage", "S3", ["Lago de datos (fuera de la VPC)"], size=36)
d.arrow([(500, 300), (330, 450)], "#8C4FFF", both=True, label="1 : 1", lpos=(410, 362))
d.arrow([(1110, 410), (1110, 435)], "#3F8624", label="COPY · UNLOAD · Spectrum", lpos=(1030, 428))
d.arrow([(1110, 518), (1110, 580)], "#3F8624")
d.save("ud7-07-redshift-serverless.svg")

# --- Lake Formation ---
d = D(1300, 600, "Acceso a una tabla gobernada por AWS Lake Formation",
      "El analista no tiene permisos sobre S3: Lake Formation autoriza y entrega credenciales temporales al motor")
d.svc(95, 300, "user", "ROL", ["Rol ABDAN-", "AnalistaVentas"])
d.svc(420, 300, "analytics", "Athena", ["Amazon Athena"])
d.svc(760, 180, "analytics", "LF", ["AWS Lake Formation"])
d.svc(1080, 180, "analytics", "Glue", ["Glue Data Catalog", "tabla ventas"])
d.group(880, 330, 380, 170, "Ubicación registrada · curated/ventas/", "#3F8624", icon="S3")
d.svc(1070, 420, "storage", "S3", ["Ficheros Parquet", "de la tabla Iceberg"])
d.note(40, 400, 300, 150, ["Permisos concedidos en ventas", "", "ABDAN-AnalistaVentas: SELECT", "   sin coste_unitario", "ABDAN-Glue: SELECT, INSERT, DELETE,", "   ALTER, DESCRIBE",
       "ABDAN-Redshift: SELECT, DESCRIBE", "IAMAllowedPrincipals: revocado"])
d.arrow([(130, 295), (385, 295)], "#232F3E", label="1 · SELECT * FROM ventas", lpos=(265, 285))
d.arrow([(455, 285), (727, 185)], "#DD344C", label="2 · ¿permisos?", lpos=(585, 228), lcolor="#DD344C")
d.arrow([(790, 180), (1045, 180)], "#8C4FFF", both=True, label="metadatos", lpos=(915, 172))
d.arrow([(732, 202), (470, 310)], "#DD344C", dash=True, label=["3 · credenciales temporales", "y columnas permitidas"], lpos=(640, 285), lcolor="#DD344C")
d.arrow([(455, 320), (520, 380), (520, 560), (1210, 560), (1210, 420), (1103, 420)], "#3F8624", label="4 · lectura con las credenciales", lpos=(800, 552))
d.arrow([(385, 320), (130, 320)], "#232F3E", dash=True, label="5 · filas sin coste_unitario", lpos=(265, 342))
d.save("ud7-12-lake-formation.svg")
