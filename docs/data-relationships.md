# Relaciones del modelo

El esquema prioriza referencias `ObjectId` para vínculos que cruzan colecciones y datos embebidos solo para listas pequeñas, acotadas y leídas junto al documento padre.

```mermaid
erDiagram
    USUARIOS ||--o{ CAMPANAS : "crea como DM"
    USUARIOS }o--o{ CAMPANAS : "participa como jugador"
    USUARIOS ||--o{ ASSETS : "posee"
    CAMPANAS o|--o{ ASSETS : "agrupa"
    USUARIOS ||--o{ LOGS_GENERACION : "origina"

    USUARIOS {
        ObjectId _id PK
        string username UK
        string password_hash
        date fecha_registro
        string email UK
    }
    CAMPANAS {
        ObjectId _id PK
        string nombre
        string codigo_invitacion UK
        ObjectId dm_id FK
        ObjectId[] jugadores FK
    }
    ASSETS {
        ObjectId _id PK
        ObjectId usuario_id FK
        ObjectId campana_id FK
        string tipo
        string estado_aprobacion
    }
    LOGS_GENERACION {
        ObjectId _id PK
        ObjectId usuario_id FK
        date fecha
    }
    RATE_LIMITS {
        string _id PK
        long count
        date expires_at
    }
```

`RATE_LIMITS` es independiente de `USUARIOS`: su `_id` HMAC puede representar una cuenta o una dirección de red y no permite resolver la identidad original.

## Referencias frente a datos embebidos

- `campanas.dm_id` y `campanas.jugadores[]` referencian cuentas. El usuario se consulta por separado para mostrar el nombre actual; copiar usernames dentro de la campaña produciría datos obsoletos. `jugadores[]` se mantiene embebido porque es una lista de membresía pequeña y acotada por el tamaño máximo de documento de MongoDB; `$addToSet` mantiene unicidad por campaña. Si se incorporan campañas públicas grandes o membresías sin límite práctico, mover la relación a una colección puente.
- `assets.usuario_id` y `assets.campana_id` son referencias porque propiedad, membresía y aprobación se comprueban en solicitudes separadas, y un usuario o campaña puede tener muchos recursos. El contenido NPC sí puede guardarse como documento BSON embebido en `prompt_original`: es el contenido propio del recurso, se lee y actualiza con él y no tiene identidad ni ciclo de vida independiente.
- `logs_generacion.usuario_id` es una referencia para atribución y filtrado por actor; el evento de auditoría conserva su contenido de entrada/salida como snapshot. No se embebe un historial creciente dentro del usuario: eso haría crecer el documento y complicaría retención y consultas.
- `rate_limits` son documentos independientes, de vida corta y actualización atómica. Se usa un HMAC como `_id` y TTL para caducidad; no se embeben contadores mutables en usuario, ya que también hay límites anónimos y ventanas concurrentes.
- No hay referencias almacenadas desde `usuarios` a campañas para evitar duplicar `campanas.dm_id`/`jugadores[]`; los datos de suscripción sí viven en el usuario porque son estado de cuenta acotado y se consultan con el perfil.

## Reglas de integridad de aplicación

MongoDB no aplica claves foráneas. Al crear una campaña, `dm_id` debe ser el usuario autenticado; al unir, la API agrega el usuario solo si existe la campaña y no es DM ni miembro previo. Antes de usar un `campana_id` entrante para guardar un asset, la API debe confirmar que la campaña existe y que el actor participa. La eliminación de cuentas/campañas requiere una política explícita de limpieza o retención; no se debe asumir borrado en cascada.
