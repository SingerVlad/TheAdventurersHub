# Línea base de rendimiento: campañas y assets

Fecha de medición: 8 de diciembre de 2026. La base se levantó en un contenedor MongoDB efímero, dentro de una red Docker interna sin salida ni volúmenes. No se consultó ni modificó la base persistente del producto.

## Entorno

- Equipo host: AMD Ryzen 7 7800X3D (8 núcleos / 16 hilos), 31,1 GiB RAM, Windows 11.
- Docker Engine: 29.9.3; 16 CPU y 16.301.019.136 bytes visibles para el motor Docker.
- Servidor: MongoDB 8.0.38. Cliente: Python 3.12.16, PyMongo 4.16.0.
- API: imagen local del backend, Gunicorn con 2 workers y 4 threads por worker. La base y la API usaron aliases en una red Docker interna.
- El stack local del producto permaneció activo durante la prueba, por lo que compartió CPU, RAM y disco del motor Docker. Su MongoDB no se usó.

## Dataset y método

El generador `tools/perf/benchmark_campaign_queries.py` usa IDs BSON deterministas y genera 2.000 usuarios, 10.000 campañas y 100.000 assets (10 por campaña). Cada campaña tiene un DM y cinco jugadores; los estados de assets se distribuyen en ciclo entre `Aprobado`, `Pendiente` y `Rechazado`. Cada usuario tiene 50 assets en promedio. El dataset y el nombre de base son exclusivos del benchmark.

Se midieron las tres lecturas actuales sin añadir ordenamiento ni paginación:

1. Lista de campañas por `{dm_id}` o `{jugadores}` (`GET /api/campanas`).
2. Galería por `{usuario_id}` (`GET /api/assets`).
3. Assets de campaña por `{campana_id, estado_aprobacion: "Aprobado"}` y detalle como jugador (`GET /api/campanas/<id>`).

Cada serie tiene 200 solicitudes totales, cinco clientes concurrentes y ocho calentamientos por cliente. Se alternó línea base → índices → línea base sin índices → índices reconstruidos. El p95 usa el rango más cercano. Para MongoDB se materializó el cursor completo; para HTTP se incluyeron autenticación, ruta Flask, serialización JSON, transporte dentro del bridge de Docker y lectura del JSON del cliente.

La línea base conserva `_id` y el índice único existente de `campanas.codigo_invitacion`; no tiene los índices secundarios medidos. El candidato añade `campanas.dm_id`, `campanas.jugadores`, `assets.usuario_id` y `assets.campana_id + estado_aprobacion`.

## p95 medido

Valores en milisegundos. Las columnas muestran las dos corridas de 200 solicitudes antes y después de añadir/reconstruir los índices; no son p95 agrupados.

| Consulta | MongoDB sin índices (1 / 2) | MongoDB con índices (1 / 2) | HTTP sin índices (1 / 2) | HTTP con índices (1 / 2) |
| --- | ---: | ---: | ---: | ---: |
| Lista campañas DM/jugador | 20,599 / 20,665 | 3,315 / 3,269 | 19,488 / 19,628 | 5,351 / 5,409 |
| Assets personales | 96,526 / 97,614 | 3,330 / 3,354 | 95,580 / 98,096 | 5,635 / 5,467 |
| Assets aprobados de campaña | 96,356 / 95,971 | 2,937 / 2,834 | 96,077 / 95,453* | 7,521 / 12,697* |

\* En HTTP se midió `GET /api/campanas/<id>` como jugador; incluye lectura de campaña, nombres de miembros y assets aprobados. La medición MongoDB de esa fila mide solo el filtro de assets de campaña.

## Uso del índice y costo

`explain("executionStats")` antes de los índices eligió `COLLSCAN` para los tres filtros: 10.000 documentos para devolver 30 campañas; 100.000 para devolver 50 assets personales; y 100.000 para devolver cuatro assets aprobados. Con los candidatos, el plan de campañas usó `IXSCAN` en `dm_id_1` y `jugadores_1`; los assets personales usaron `usuario_id_1`; el detalle usó `campana_id_1_estado_aprobacion_1`. Los documentos examinados fueron 30, 50 y 4, respectivamente, iguales a los retornados.

| Índice añadido | Tamaño con dataset de prueba | Tiempo de construcción (corrida 1 / 2) |
| --- | ---: | ---: |
| `campanas.dm_id` | 102.400 bytes | 41,106 / 39,130 ms |
| `campanas.jugadores` (multikey) | 405.504 bytes | 61,850 / 60,271 ms |
| `assets.usuario_id` | 802.816 bytes | 128,685 / 117,952 ms |
| `assets.campana_id + estado_aprobacion` | 811.008 bytes | 121,480 / 119,847 ms |
| **Total incremental** | **2.121.728 bytes (~2,02 MiB)** | **353,121 / 337,200 ms** |

No se añade índice secundario a `logs_generacion`: actualmente se insertan eventos, pero no hay consulta de lectura en el repositorio que lo aproveche. El índice supondría escritura y almacenamiento adicionales sin beneficio de lectura demostrado; el PR de índices se actualizó para diferirlo hasta que exista una consulta real.

## Hallazgos, límites y siguientes mediciones

- Los filtros por propietario y campaña, y las dos ramas de membresía, justifican los cuatro índices candidatos: el plan cambia de escaneo completo a acceso indexado y reduce documentos examinados y p95 en ambas repeticiones.
- La galería personal y el detalle no tienen `limit` ni ordenamiento y serializan todos los resultados. El fixture devuelve 50 assets por usuario y cinco miembros por campaña; no demuestra el costo para cuentas o campañas con crecimiento prolongado. No se cambió el contrato ni se añadió paginación porque no hay umbral de producto ni evidencia de cardinalidad real para decidirla.
- `campanas.jugadores` es un arreglo embebido sin máximo de negocio. El índice multikey funciona con cinco jugadores por campaña en este dataset, pero no se midieron campañas grandes ni el crecimiento del documento. Mantener observación de cardinalidad; evaluar una colección de membresías solo con datos reales que muestren esa necesidad.
- `RNF-03` fija p95 HTTP menor de 150 ms y consulta MongoDB menor de 1,5 s con hasta cinco usuarios. En este bridge local, todos los p95 observados quedan bajo esos valores. Esto **no valida el umbral LAN**: cliente, API y MongoDB corrieron en el mismo equipo, no hubo cliente remoto ni medición de red física, y el backend HTTP se midió en una sola configuración.
- Para cerrar la medición LAN falta repetir con cliente en otro equipo de la LAN, mismo dataset, hardware del host servidor documentado y cinco usuarios concurrentes; medir p95 HTTP y de MongoDB por separado. No se afirma un resultado LAN ni se extrapola a producción.

Para repetir el generador, levantar MongoDB y API efímeros con aliases `perf-mongo-p1` y `perf-api-p1` en una red aislada y ejecutar:

```powershell
python tools/perf/benchmark_campaign_queries.py --mongo-uri mongodb://perf-mongo-p1:27017 --api-url http://perf-api-p1:5000 --database benchmark_campaign_reads --users 2000 --campaigns 10000 --assets-per-campaign 10 --concurrency 5 --requests 200
```