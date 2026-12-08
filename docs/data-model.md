# Modelo de datos MongoDB

Este documento describe las cinco colecciones operativas de cuentas, campañas, recursos, auditoría de IA y límites de solicitudes. Los ejemplos son sintéticos y no representan datos reales.

## Convenciones

- MongoDB agrega `_id` (`ObjectId`) a todos los documentos si no se especifica.
- Los tipos se expresan con tipos BSON (`ObjectId`, `Date`, `Array`, `Document`) o tipos JSON equivalentes.
- “Obligatorio” indica que los flujos actuales lo escriben o lo necesitan para funcionar; MongoDB no valida este esquema en el servidor.
- Las referencias entre colecciones son lógicas: MongoDB no aplica claves foráneas. Las operaciones de escritura deben validar existencia y permisos en la API.
- No se guardan contraseñas en claro ni bytes de imágenes en estas colecciones. Los retratos se guardan como archivos; `file_path` es una ruta relativa interna.

## Diccionario

### `usuarios`

Cuenta de acceso. Los roles DM y jugador son contextuales y se deducen de las campañas, no de un campo de rol global.

| Campo | Tipo BSON | Requerido | Descripción / regla |
| --- | --- | --- | --- |
| `_id` | ObjectId | Sí, generado | Identificador de cuenta y destino de referencias `usuario_id`, `dm_id` y `jugadores`. |
| `username` | String | Sí | Nombre de acceso; 3–32 caracteres `[A-Za-z0-9_-]`; único. |
| `password_hash` | String | Sí | Hash generado por Werkzeug; nunca texto plano. |
| `fecha_registro` | Date | Sí | Instante UTC de creación. |
| `email` | String | No | Correo normalizado en minúsculas cuando se registra; índice único sparse. |
| `suscripcion_activa_hasta` | Date | No | Fin de vigencia de suscripción en UTC. |
| `ordenes_aplicadas` | Array<ObjectId> | No | Órdenes ya acreditadas; se actualiza con `$addToSet` para idempotencia. |

Ejemplo ficticio:

```json
[
  {
    "_id": {"$oid": "665000000000000000000001"},
    "username": "luna_azul",
    "password_hash": "scrypt:32768:8:1$ejemplo$hashficticio",
    "fecha_registro": {"$date": "2026-01-10T12:00:00Z"},
    "email": "luna@example.test",
    "ordenes_aplicadas": []
  },
  {
    "_id": {"$oid": "665000000000000000000002"},
    "username": "runa_cobre",
    "password_hash": "scrypt:32768:8:1$ejemplo$otrohashficticio",
    "fecha_registro": {"$date": "2026-01-11T12:00:00Z"}
  }
]
```

### `campanas`

Mesa creada por un DM. Conserva referencias a cuentas para que sus perfiles puedan cambiar sin duplicar nombres.

| Campo | Tipo BSON | Requerido | Descripción / regla |
| --- | --- | --- | --- |
| `_id` | ObjectId | Sí, generado | Identificador de campaña. |
| `nombre` | String | Sí | Nombre recortado, 1–100 caracteres. |
| `descripcion` | String | Sí en altas nuevas | Texto recortado, hasta 2000 caracteres; puede faltar en registros antiguos. |
| `codigo_invitacion` | String | Sí | Código único, exactamente 8 caracteres alfanuméricos en mayúscula. Los códigos nuevos usan el subconjunto sin caracteres ambiguos `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`. |
| `dm_id` | ObjectId | Sí | Referencia a `usuarios._id` del creador. |
| `jugadores` | Array<ObjectId> | Sí | Referencias a `usuarios._id`; inicia vacío y `$addToSet` evita duplicados. |

Ejemplo ficticio:

```json
{
  "_id": {"$oid": "665000000000000000000010"},
  "nombre": "La torre de cobre",
  "descripcion": "Partida de prueba sin contenido de usuarios reales.",
  "codigo_invitacion": "ABCD2345",
  "dm_id": {"$oid": "665000000000000000000001"},
  "jugadores": [{"$oid": "665000000000000000000002"}]
}
```

### `assets`

NPC estructurado o retrato asociado a una cuenta y, opcionalmente, a una campaña.

| Campo | Tipo BSON | Requerido | Descripción / regla |
| --- | --- | --- | --- |
| `_id` | ObjectId | Sí, generado | Identificador usado por la API para consultar, moderar o borrar el recurso. |
| `usuario_id` | ObjectId | Sí | Referencia a `usuarios._id` del autor/propietario. |
| `campana_id` | ObjectId o null | Sí en altas nuevas | Referencia a `campanas._id`; `null` representa recurso personal. |
| `tipo` | String | Sí | Tipo actual: `NPC` o `Retrato`. |
| `prompt_original` | String o Document | Sí | Texto de entrada o contenido NPC estructurado, según el flujo. |
| `nombre` | String | No | Nombre visible; puede derivarse del contenido del NPC. |
| `file_path` | String | No | Ruta relativa segura del PNG en el almacenamiento interno; nunca ruta absoluta pública. |
| `estado_aprobacion` | String | Sí en altas nuevas | `Pendiente`, `Aprobado` o `Rechazado`; assets personales nuevos quedan `Aprobado`. |
| `fecha_creacion` | Date | Sí en altas nuevas | Instante de creación. Los documentos históricos pueden no tener zona horaria UTC consistente. |

Ejemplo ficticio:

```json
{
  "_id": {"$oid": "665000000000000000000020"},
  "usuario_id": {"$oid": "665000000000000000000002"},
  "campana_id": {"$oid": "665000000000000000000010"},
  "tipo": "NPC",
  "prompt_original": {"nombre": "Iria", "raza": "elfa", "clase": "exploradora"},
  "estado_aprobacion": "Pendiente",
  "fecha_creacion": {"$date": "2026-01-10T13:00:00Z"}
}
```

### `logs_generacion`

Registro de llamadas de generación de imágenes. La ruta actual no guarda bytes de imagen ni claves de proveedores.

| Campo | Tipo BSON | Requerido | Descripción / regla |
| --- | --- | --- | --- |
| `_id` | ObjectId | Sí, generado | Identificador de auditoría. |
| `usuario_id` | ObjectId | Sí | Referencia a `usuarios._id` del solicitante. |
| `prompt_original` | String o Document | Sí en el flujo actual | Entrada NPC/prompt utilizada para generar. Evaluar redacción si pudiera contener información privada. |
| `art_prompt` | String | Sí en el flujo actual | Prompt artístico producido por el flujo. |
| `fecha` | Date | Sí | Instante UTC. |
| `engine_texto` | String | Sí | Identificador descriptivo del motor de texto, sin credenciales. |
| `engine_imagen` | String | Sí | Identificador del motor de imagen. |

Ejemplo ficticio:

```json
{
  "_id": {"$oid": "665000000000000000000030"},
  "usuario_id": {"$oid": "665000000000000000000002"},
  "prompt_original": {"nombre": "Iria"},
  "art_prompt": "Retrato fantástico de una exploradora elfa ficticia",
  "fecha": {"$date": "2026-01-10T13:02:00Z"},
  "engine_texto": "proveedor-texto",
  "engine_imagen": "proveedor-imagen"
}
```

### `rate_limits`

Contadores temporales de solicitudes. La identidad se almacena como HMAC, no como IP ni ID de cuenta en claro.

| Campo | Tipo BSON | Requerido | Descripción / regla |
| --- | --- | --- | --- |
| `_id` | String | Sí | HMAC-SHA256 hexadecimal de ámbito, identidad y ventana temporal; clave natural única de MongoDB. |
| `count` | Int32/Int64 | Sí | Cantidad de solicitudes en la ventana; se incrementa atómicamente. |
| `expires_at` | Date | Sí al insertar | Expiración a dos ventanas; el índice TTL limpia el documento de forma asíncrona. |

Ejemplo ficticio (digest no operativo):

```json
{
  "_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "count": 2,
  "expires_at": {"$date": "2026-01-10T14:00:00Z"}
}
```

## Validación de ejemplos e integridad

Los ejemplos ficticios de cada colección ilustran tipos y referencias; la comprobación automatizada se entrega por separado.
`_id` tiene el índice único implícito de MongoDB.