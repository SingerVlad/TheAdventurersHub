# Índices y consultas MongoDB

Los índices se justifican por filtros que aparecen en las rutas actuales. Los campos `_id` tienen el índice único predeterminado de MongoDB.

| Colección | Claves y opciones | Consulta atendida | Justificación |
| --- | --- | --- | --- |
| `usuarios` | `{username: 1}`, único | Registro y login por username | Impide cuentas duplicadas y resuelve acceso. |
| `usuarios` | `{email: 1}`, único, sparse | Búsqueda/actualización de email | Permite usuarios sin email; rechaza emails repetidos si están definidos. |
| `campanas` | `{codigo_invitacion: 1}`, único | Incorporación por invitación y control de duplicados | Garantiza una sola campaña por código. Requiere reparar datos sin código/duplicados antes de migrar. |
| `campanas` | `{dm_id: 1}` | Rama DM del `$or` en `GET /api/campanas` | Índice sencillo para las campañas fundadas por el usuario. |
| `campanas` | `{jugadores: 1}` | Rama jugador del `$or` en `GET /api/campanas` | Índice multikey para buscar el usuario dentro del array de miembros. No reemplaza el índice de `dm_id`. |
| `assets` | `{usuario_id: 1}` | `GET /api/assets`, recursos propios | Evita recorrer toda la colección al cargar galería personal. |
| `assets` | `{campana_id: 1, estado_aprobacion: 1}` | `GET /api/campanas/<id>`; filtro por campaña y, para jugadores, estado aprobado | El prefijo cubre la búsqueda DM por campaña; ambas claves cubren el filtro de jugador. El campo se omite en legacy si se consulta el conjunto completo como DM. |
| `rate_limits` | `{expires_at: 1}`, TTL `expireAfterSeconds: 0` | Limpieza de contadores expirados | MongoDB elimina documentos en segundo plano al vencer `expires_at`; no garantiza borrado en el segundo exacto. |

`logs_generacion` no recibe índice secundario: el código actual solo inserta logs y no tiene una consulta de lectura que justifique el costo de escritura y almacenamiento. Añadirlo cuando exista un consumidor de auditoría y medir su filtro y ordenamiento reales.

Las combinaciones de igualdad de la consulta de assets permiten que `{campana_id: 1, estado_aprobacion: 1}` sirva tanto al filtro de campaña solo (prefijo) como a campaña más estado. No se recomienda un índice global adicional por `estado_aprobacion`: sin el `campana_id` no corresponde a una ruta vigente.

## Preparación y migración

1. Hacer respaldo de la base antes de cambiar índices únicos.
2. Revisar documentos legacy sin `codigo_invitacion` y códigos repetidos. El chequeo de formato de 8 caracteres alfanuméricos en mayúscula lo incorpora el PR #17; no se atribuye a este cambio y debe estar integrado para que esa validación se ejecute al arrancar. La migración de valores debe ser explícita, preservar trazabilidad y coordinarse con el dueño del producto; el arranque no cambia códigos.
3. Crear/verificar índices únicos luego de corregir conflictos. Si MongoDB no puede construir el índice, el despliegue debe fallar de forma visible.
4. Comprobar el inventario con `db.<coleccion>.getIndexes()` y guardar resultados sintéticos en el plan de verificación.

La presencia del índice no prueba por sí sola que el planificador lo utilice en cada volumen de datos. Con datos representativos se deben revisar `explain("executionStats")` y latencias antes de declarar una ganancia de rendimiento.
