# UD7 · 7. Arquitectura de Amazon Redshift Serverless

## 1. Introducción

**Amazon Redshift** es el almacén de datos de AWS: una base de datos analítica, compatible con SQL de PostgreSQL, que almacena las tablas **por columnas** y reparte cada consulta entre muchos nodos que trabajan **en paralelo** (arquitectura MPP, *massively parallel processing*). Está pensado para consultas analíticas complejas y repetidas sobre volúmenes de gigabytes a petabytes, con tiempos de respuesta estables.

Redshift se ofrece en dos modalidades: **clústeres aprovisionados**, en los que se eligen el tipo y el número de nodos, y **Redshift Serverless**, en la que AWS gestiona la capacidad y se paga por uso. La unidad utiliza **Redshift Serverless**. Este documento presenta sus componentes y los conceptos de diseño que condicionan el rendimiento y el coste; el documento 8 recorre su creación y uso.

### Objetivos

- Comparar Redshift aprovisionado y Redshift Serverless.
- Distinguir el espacio de nombres del grupo de trabajo y qué se configura en cada uno.
- Relacionar la capacidad en RPU con el rendimiento y el coste.
- Explicar la distribución y la ordenación de los datos en Redshift.
- Describir el despliegue de red del grupo de trabajo en `vpc-abdan`.

---

## 2. Redshift aprovisionado y Redshift Serverless

| Aspecto | Clúster aprovisionado | Redshift Serverless |
| --- | --- | --- |
| Capacidad | Tipo y número de nodos (RA3, RG…) | RPU, con una capacidad base y escalado automático |
| Facturación del cómputo | Por hora de nodo mientras el clúster existe (salvo pausa) | Por RPU-hora **solo mientras hay consultas**, por segundos |
| Escalado | Redimensionado manual o *concurrency scaling* | Automático |
| Alta disponibilidad | Opción Multi-AZ (RA3/RG) | Subredes en varias AZ |
| Copias automáticas | Instantáneas automáticas con retención configurable | Puntos de recuperación cada 30 min, retenidos 24 h |
| Mantenimiento | Ventana de mantenimiento | Sin ventana: AWS aplica las actualizaciones |
| Caso típico | Carga estable y predecible 24×7 | Carga variable, intermitente o difícil de prever |

Para un sistema que se consulta en horario laboral y se carga una vez al mes, como el de la tienda, **Serverless** evita pagar por un clúster ocioso por la noche y los fines de semana.

---

## 3. Espacio de nombres y grupo de trabajo

![Componentes de Amazon Redshift Serverless](img/ud7-07-redshift-serverless.png)

*Figura 1. Redshift Serverless separa el espacio de nombres (los datos y su seguridad) del grupo de trabajo (el cómputo y la red). El grupo de trabajo se despliega en las tres subredes privadas de `vpc-abdan`; los datos residen en el almacenamiento gestionado de Redshift (RMS).*

Redshift Serverless separa **los datos** de **el cómputo** en dos recursos que se crean juntos y se asocian uno a uno:

| Recurso | Qué contiene | Parámetros principales | En la unidad |
| --- | --- | --- | --- |
| **Espacio de nombres** (*namespace*) | Bases de datos, esquemas, tablas, usuarios y permisos | Usuario administrador y su contraseña (en Secrets Manager), base de datos inicial, **clave de KMS**, **roles IAM** asociados, **exportación de registros de auditoría**, instantáneas | `rgcenteno-abdan-ns` |
| **Grupo de trabajo** (*workgroup*) | Recursos de cómputo y punto de enlace de conexión | **Capacidad base y máxima** en RPU, VPC, subredes, grupo de seguridad, **acceso público**, **enrutamiento de VPC mejorado**, **límites de uso y de consulta**, parámetros de configuración | `rgcenteno-abdan-wg` |

Esta separación tiene consecuencias administrativas: el **cifrado**, la **auditoría** y las **copias de seguridad** se configuran en el espacio de nombres (documentos 10, 11 y 12), mientras que la **capacidad**, la **red** y los **límites de coste** se configuran en el grupo de trabajo (documentos 8 y 13).

---

## 4. Capacidad: las RPU

La capacidad de Redshift Serverless se mide en **RPU** (*Redshift Processing Units*). **Una RPU proporciona 16 GB de memoria** y la capacidad de cómputo asociada.

| Parámetro | Descripción | Valores |
| --- | --- | --- |
| **Capacidad base** (*base capacity*) | RPU con las que el grupo de trabajo empieza a atender las consultas | De 4 a 512 RPU (4, y de 8 en 8 a partir de 8). **Predeterminado: 128** |
| **Capacidad máxima** (*maximum capacity*) | Límite superior del escalado automático | Opcional. Limita el coste máximo por hora |

La capacidad base mínima de **4 RPU** (64 GB de memoria) está pensada para almacenes de menos de 32 TB y es la más económica; está disponible en `eu-south-2`. Es la que se usa en la unidad, con una capacidad máxima de **8 RPU** para acotar el gasto.

!!! warning "El valor predeterminado es 128 RPU"
    Si se crea el grupo de trabajo con la configuración predeterminada, la capacidad base es de **128 RPU**: treinta y dos veces más que la necesaria para los datos de la unidad, con un coste por hora proporcional mientras haya consultas. Hay que **personalizar** la capacidad al crear el grupo de trabajo.

**Facturación.** El cómputo se cobra en **RPU-hora** únicamente mientras se ejecutan consultas, por segundos y con un mínimo de 60 segundos. Cuando no hay actividad, el cómputo no se cobra. El **almacenamiento** gestionado se cobra aparte, por GB-mes, igual que las instantáneas manuales.

---

## 5. Arquitectura MPP y almacenamiento gestionado

Aunque en Serverless no se ven los nodos, internamente Redshift sigue la arquitectura MPP:

1. Un **nodo líder** recibe la consulta, genera el plan de ejecución y lo divide en pasos.
2. Los **nodos de cómputo** ejecutan los pasos en paralelo sobre su parte de los datos, divididos a su vez en **porciones** (*slices*).
3. El líder combina los resultados parciales y devuelve el resultado.

Los datos se guardan en el **almacenamiento gestionado de Redshift** (RMS, *Redshift Managed Storage*), respaldado por S3, con una caché en SSD local en los nodos. Dentro de RMS, cada columna se divide en **bloques de 1 MB** comprimidos. Para cada bloque, Redshift guarda el valor mínimo y el máximo (**mapas de zona**, *zone maps*), lo que le permite **saltarse** los bloques que no pueden contener filas de la consulta, igual que hacen Parquet e Iceberg en el lago.

---

## 6. Distribución y ordenación de los datos

Dos decisiones de diseño de cada tabla influyen directamente en el rendimiento.

### 6.1. Estilo de distribución

El **estilo de distribución** determina cómo se reparten las filas entre las porciones de los nodos. Si dos tablas que se unen tienen sus filas relacionadas en porciones distintas, Redshift debe **redistribuirlas** por la red durante la consulta.

| Estilo | Reparto | Adecuado para |
| --- | --- | --- |
| `AUTO` | Redshift elige y cambia el estilo según el tamaño y el uso de la tabla | **Predeterminado.** Recomendable salvo que se conozca bien la carga |
| `EVEN` | En turno rotatorio | Tablas que no se unen con otras |
| `KEY` | Según el valor de una columna: las filas con el mismo valor van a la misma porción | Tablas de hechos grandes que se unen siempre por la misma columna |
| `ALL` | Copia completa de la tabla en cada nodo | Tablas de dimensiones pequeñas que se unen con frecuencia |

En el ejemplo de la unidad, `ventas` (tabla de hechos) podría distribuirse por `KEY` sobre `id_producto`, y `producto` (dimensión pequeña) con `ALL`. Así la unión entre ambas no necesita mover datos.

### 6.2. Clave de ordenación

La **clave de ordenación** (*sort key*) establece el orden físico de las filas en los bloques. Si las consultas filtran por rangos de fecha y la tabla está ordenada por fecha, los mapas de zona permiten descartar la mayoría de los bloques. Se puede declarar una clave **compuesta** de varias columnas o dejar `AUTO` para que Redshift la elija.

```sql
CREATE TABLE dw.ventas (
    id_venta      bigint,
    fecha_venta   timestamp,
    id_producto   int,
    ...
)
DISTSTYLE KEY DISTKEY (id_producto)
SORTKEY (fecha_venta);
```

!!! tip "Optimización automática de tablas"
    Con `DISTSTYLE AUTO` y `SORTKEY AUTO` (los valores predeterminados), Redshift observa las consultas y **ajusta automáticamente** la distribución y la ordenación en segundo plano. Para un administrador que empieza, es la opción más segura; las claves explícitas se reservan para tablas grandes con patrones de consulta bien conocidos.

---

## 7. Red: el grupo de trabajo en `vpc-abdan`

El grupo de trabajo se despliega en subredes de una VPC y crea en ellas las interfaces de red de su **punto de enlace** (puerto **5439**). En la unidad:

| Elemento | Valor | Motivo |
| --- | --- | --- |
| VPC | `vpc-abdan` | VPC estándar de despliegue de la unidad |
| Subredes | `PrivateSubnet`, `PrivateSubnet2`, `PrivateSubnet3` | Tres AZ; necesarias con el enrutamiento de VPC mejorado |
| Grupo de seguridad | `rgcenteno-abdan-redshift-sg`, propio del grupo de trabajo | Cada recurso tiene su grupo de seguridad |
| Acceso público | **Desactivado** (valor predeterminado) | El punto de enlace no es accesible desde Internet |
| **Enrutamiento de VPC mejorado** (EVR) | **Activado** | El tráfico de `COPY`, `UNLOAD` y Spectrum con S3 circula por la VPC |

Con **EVR**, el tráfico entre Redshift y S3 sale por la VPC y obedece a sus tablas de rutas, grupos de seguridad y *endpoints*. En `vpc-abdan`, las subredes privadas tienen un ***endpoint* de puerta de enlace de S3** (el mismo que se usó en la UD5), de modo que los datos no salen a Internet; el resto de las llamadas a la API (por ejemplo, al catálogo de Glue desde Spectrum) salen por el NAT.

!!! note "Requisitos de las subredes"
    Sin EVR, a un grupo de trabajo le bastan dos subredes en dos AZ. Con EVR necesita **tres subredes en tres AZ** y suficientes direcciones IP libres, que aumentan con la capacidad máxima en RPU. Las tres subredes privadas de `vpc-abdan` cumplen el requisito.

El grupo de seguridad solo debe admitir conexiones al puerto 5439 desde los orígenes que lo necesiten (documento 12). El **editor de consultas v2** de la consola se conecta a través del propio servicio, por lo que no hace falta exponer el punto de enlace a Internet para usarlo.

---

## 8. Ideas clave

- Redshift almacena por columnas y procesa en paralelo (MPP); en Serverless, AWS gestiona la capacidad y solo se cobra el cómputo mientras hay consultas.
- El espacio de nombres guarda los datos y su seguridad (KMS, roles, registros, instantáneas); el grupo de trabajo, el cómputo y la red (RPU, VPC, acceso público, límites).
- Una RPU son 16 GB de memoria; la capacidad base va de 4 a 512 RPU y la predeterminada es 128: hay que personalizarla.
- La distribución reparte las filas entre nodos y la ordenación permite saltar bloques; `AUTO` es la opción recomendada por defecto.
- En la unidad, el grupo de trabajo está en las tres subredes privadas de `vpc-abdan`, sin acceso público y con EVR.

---

## 9. Preguntas de autoevaluación

1. ¿En qué recurso de Redshift Serverless configurarías la clave de KMS? ¿Y el límite de RPU-hora diario?

    ??? success "Solución"

        La clave de KMS se configura en el **espacio de nombres**, porque protege los datos. El límite de uso de RPU-hora se configura en el **grupo de trabajo**, porque controla el cómputo.

2. Un compañero crea el grupo de trabajo con la configuración predeterminada y, tras una tarde de pruebas, el coste es mucho mayor del esperado. ¿Cuál es la causa más probable?

    ??? success "Solución"

        La capacidad base predeterminada de 128 RPU. Cada consulta se ejecuta con esa capacidad y se factura por RPU-hora. Debe reducirse a 4 RPU y fijarse una capacidad máxima y un límite de uso.

3. La tabla `producto` tiene 1023 filas y se une en todas las consultas con `ventas`, que tiene millones. ¿Qué estilo de distribución propondrías para cada una?

    ??? success "Solución"

        `ALL` para `producto` (pequeña: se copia en todos los nodos y la unión es local) y `KEY` sobre `id_producto` o `AUTO` para `ventas`. Con `AUTO`, Redshift probablemente llegaría a una configuración similar por sí mismo.

4. ¿Por qué el grupo de trabajo de la unidad necesita tres subredes y el *endpoint* de puerta de enlace de S3?

    ??? success "Solución"

        Porque tiene activado el enrutamiento de VPC mejorado, que exige subredes en tres AZ y hace que el tráfico con S3 (`COPY`, `UNLOAD`, Spectrum) pase por la VPC. El *endpoint* de puerta de enlace permite que ese tráfico llegue a S3 sin salir a Internet.

---

## Para saber más

Contenido **opcional** que amplía este apartado. No es necesario para las prácticas: despliega cada bloque si te interesa.

??? info "Escalado y optimización con IA"

    Además de fijar una capacidad base, un grupo de trabajo puede configurarse con un **objetivo de precio y rendimiento**: en lugar de indicar RPU, se elige un punto entre «optimizar el coste» y «optimizar el rendimiento», y Redshift ajusta la capacidad según la complejidad y el volumen de las consultas. Es útil cuando la carga varía mucho; con datos pequeños, como los de la unidad, la capacidad base de 4 RPU es más predecible.

??? info "Tipos de nodo de los clústeres aprovisionados"

    Los clústeres aprovisionados actuales usan nodos **RA3**, que separan el cómputo del almacenamiento gestionado (RMS), y la familia más reciente **RG**. Los nodos de generaciones anteriores (DC2, DS2) almacenaban los datos en discos locales. Un clúster RA3 puede **pausarse** para no pagar el cómputo y **redimensionarse** cambiando el número o el tipo de nodos.

---

## Referencias

- AWS. *What is Amazon Redshift Serverless?* <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-whatis.html>
- AWS. *Amazon Redshift Serverless feature overview* (espacios de nombres, grupos de trabajo y puntos de recuperación). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-considerations.html>
- AWS. *Compute capacity for Amazon Redshift Serverless*. <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-capacity.html>
- AWS. *Considerations when using Amazon Redshift Serverless* (subredes, EVR y direcciones IP). <https://docs.aws.amazon.com/redshift/latest/mgmt/serverless-usage-considerations.html>
- AWS. *Data distribution for query optimization*. <https://docs.aws.amazon.com/redshift/latest/dg/t_Distributing_data.html>
- AWS. *Sort keys*. <https://docs.aws.amazon.com/redshift/latest/dg/t_Sorting_data.html>
- AWS. *Automatic table optimization*. <https://docs.aws.amazon.com/redshift/latest/dg/t_Creating_tables.html>
- AWS. *Enhanced VPC routing in Amazon Redshift*. <https://docs.aws.amazon.com/redshift/latest/mgmt/enhanced-vpc-routing.html>
- AWS. *Amazon Redshift pricing*. <https://aws.amazon.com/redshift/pricing/>
