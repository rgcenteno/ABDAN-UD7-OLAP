"""Trabajo de AWS Glue: carga incremental de ventas en la tabla Iceberg `ventas`.

Lee solo los ficheros nuevos de raw_ventas (marcador de trabajo), los une con
los maestros de producto y categoría y los inserta en la tabla depurada con
MERGE INTO, de modo que una venta ya cargada no se duplica.
"""
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

args = getResolvedOptions(sys.argv, ["JOB_NAME", "GLUE_DB"])
glue = GlueContext(SparkContext())
spark = glue.spark_session
log = glue.get_logger()
job = Job(glue)
job.init(args["JOB_NAME"], args)
db = args["GLUE_DB"]

# 1. Extracción incremental: transformation_ctx activa el marcador de trabajo
nuevas = glue.create_dynamic_frame.from_catalog(
    database=db, table_name="raw_ventas", transformation_ctx="raw_ventas"
).toDF()

if nuevas.isEmpty():
    log.info("ETL ventas: no hay ficheros nuevos")
else:
    # Maestros: se leen completos (sin transformation_ctx, sin marcador)
    for tabla in ("raw_producto", "raw_categoria"):
        glue.create_dynamic_frame.from_catalog(database=db, table_name=tabla) \
            .toDF().createOrReplaceTempView(tabla)
    nuevas.createOrReplaceTempView("nuevas")

    # 2. Transformación: tipos definitivos, importe y datos de la categoría
    origen = spark.sql("""
        SELECT CAST(v.id_venta AS bigint)                     AS id_venta,
               CAST(v.fecha_venta AS timestamp)               AS fecha_venta,
               CAST(v.id_producto AS int)                     AS id_producto,
               CAST(p.id_categoria AS int)                    AS id_categoria,
               c.nombre_categoria                             AS nombre_categoria,
               CAST(v.id_cliente AS int)                      AS id_cliente,
               CAST(v.unidades AS int)                        AS unidades,
               CAST(v.precio_unitario AS decimal(10,2))       AS precio_unitario,
               CAST(p.coste AS decimal(10,2))                 AS coste_unitario,
               CAST(v.descuento_pct AS int)                   AS descuento_pct,
               CAST(v.unidades * v.precio_unitario * (100 - v.descuento_pct) / 100
                    AS decimal(12,2))                         AS importe,
               v.canal                                        AS canal,
               v.provincia                                    AS provincia
        FROM nuevas v
        JOIN raw_producto p       ON p.id_producto  = v.id_producto
        LEFT JOIN raw_categoria c ON c.id_categoria = p.id_categoria
    """)
    origen.createOrReplaceTempView("origen")
    log.info(f"ETL ventas: {origen.count()} filas leídas de ficheros nuevos")

    # 3. Carga: solo se insertan las ventas que no estaban en la tabla
    spark.sql(f"""
        MERGE INTO glue_catalog.{db}.ventas t
        USING origen s
        ON t.id_venta = s.id_venta
        WHEN NOT MATCHED THEN INSERT *
    """)

# Guarda el marcador: la próxima ejecución empezará tras los ficheros ya procesados
job.commit()
