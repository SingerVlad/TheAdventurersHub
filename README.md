# Adventurers Hub (The Adventurer's Hub)

> **Estado de la versión:** `v1.0` (en fase de cierre y estabilización QA)  
> **Arquitectura aprobada:** Núcleo Soberano On-Premise / LAN + Conectores Externos Desacoplados con Degradación Controlada  
> **Pasarela de pagos:** Integración exclusiva contra **Flow Sandbox** (`FLOW_ENV=sandbox` · `https://sandbox.flow.cl/api`)

---

## Tabla de Contenidos

1. [Resumen Ejecutivo y Propuesta de Valor](#1-resumen-ejecutivo-y-propuesta-de-valor)
2. [Arquitectura del Sistema y Stack Tecnológico Real](#2-arquitectura-del-sistema-y-stack-tecnológico-real)
3. [Estructura del Repositorio](#3-estructura-del-repositorio)
4. [Modelo de Datos en MongoDB (Diseño Híbrido NoSQL)](#4-modelo-de-datos-en-mongodb-diseño-híbrido-nosql)
5. [Seguridad Implementada (Controles Verificados)](#5-seguridad-implementada-controles-verificados)
6. [Integración de Pagos con Flow Sandbox ($1.490 CLP / 30 días)](#6-integración-de-pagos-con-flow-sandbox-1490-clp--30-días)
7. [Instalación, Configuración y Arranque Paso a Paso (Windows / Linux)](#7-instalación-configuración-y-arranque-paso-a-paso-windows--linux)
8. [Referencia Rápida de Endpoints de la API](#8-referencia-rápida-de-endpoints-de-la-api)
9. [Pruebas Automatizadas, CI/CD y Validación QA](#9-pruebas-automatizadas-cicd-y-validación-qa)
10. [Estado Transparente del Proyecto (Implementado vs. Pendiente / Brechas Conocidas)](#10-estado-transparente-del-proyecto-implementado-vs-pendiente--brechas-conocidas)
11. [Solución de Problemas Frecuentes (Troubleshooting)](#11-solución-de-problemas-frecuentes-troubleshooting)
12. [Equipo y Roles Scrum](#12-equipo-y-roles-scrum)

---

## 1. Resumen Ejecutivo y Propuesta de Valor

**Adventurers Hub** (*The Adventurer's Hub*) es una plataforma web híbrida (**On-Premise / LAN** con proyección **SaaS**) diseñada para centralizar la preparación y conducción de campañas de juegos de rol de mesa (*TTRPG*, enfocada en *Dungeons & Dragons* 5ª Edición).

El sistema resuelve tres dolores críticos de Dungeon Masters (DM) y jugadores:
1. **Improvisación asistida por IA en segundos:** Generación estructurada de fichas de Personajes No Jugadores (NPCs en JSON mediante **Groq `openai/gpt-oss-20b`**) y síntesis de retratos ilustrados normalizados a PNG con **Pillow** (**Hugging Face FLUX.1-schnell** con respaldo automático en **Pollinations Flux**), listos para usarse durante una sesión en vivo.
2. **Gobernanza narrativa sin filtraciones (*Muro Anti-Spoilers*):** Roles contextuales por campaña (`dm_id` frente a `jugadores[]`), ocultamiento estricto de códigos de invitación y cola de moderación (`Pendiente` → `Aprobado` / `Rechazado`) que impide a los jugadores ver o descargar recursos secretos antes de que el DM los autorice.
3. **Soberanía local e interoperabilidad con Foundry VTT:** El núcleo de sesiones, campañas, galería personal y moderación opera 100% en red local sin depender de servicios cloud obligatorios, almacenando retratos PNG validados en `FOUNDRY_DATA_PATH` para su uso junto a **Foundry Virtual Tabletop**, mientras que la IA generativa y la suscripción prepago **«Pase Aventurero Total»** (\$1.490 CLP por 30 días vía **Flow Sandbox**) actúan como conectores externos desacoplados con degradación controlada (`HTTP 503/502`) cuando no hay salida a Internet.

La [verificación de integridad referencial](docs/data-integrity.md) explica el alcance del fixture sintético y su prueba.

---

## 2. Arquitectura del Sistema y Stack Tecnológico Real

### 2.1 Diagrama de Arquitectura (`as-built`)

```text
+-----------------------------------------------------------------------------------+
|                        ZONA CLIENTE / ANFITRIÓN LOCAL (HOST)                      |
|                                                                                   |
|   [ Navegador Web ]                                  [ Foundry VTT Server ]       |
|   http://localhost:8080  --------------------------> http://localhost:30000       |
|         |  ^            (Enlace directo VITE_FOUNDRY_URL)         ^               |
+---------|---------------------------------------------------------|---------------+
          |  | Cookie HttpOnly (access_token)                       |
          |  | + Header X-CSRF-Token                                | (Volumen /
          v  |                                                      |  ruta de datos)
+---------|---------------------------------------------------------|---------------+
|         v  |        DOCKER COMPOSE (compose.yaml)                 |               |
|  +----------------------------------------------------+           |               |
|  | frontend (nginx-unprivileged:1.31-alpine :8080)    |           |               |
|  | - Sirve SPA compilada (React 19 + Vite 7) en /     |           |               |
|  | - Proxy reverso /api/* -> http://backend:5000      |           |               |
|  +-------------------------+--------------------------+           |               |
|                            | Red Docker: "app"                    |               |
|                            v                                      |               |
|  +----------------------------------------------------+    +------+------------+  |
|  | backend (python:3.12-slim + Gunicorn 23 :5000)     |    | Bind mount host   |  |
|  | - Flask 3.1 (app.py + backend/app/{auth,pagos})    |<-->| FOUNDRY_DATA_HOST |  |
|  | - CLI arranque: flask --app app preparar-indices   |    | _PATH (/data/     |  |
|  | - FS read_only: true | usuario sin privilegios app |    | foundry/imports)  |  |
|  +------------+----------------------------+----------+    +-------------------+  |
|               | Red interna aislada: "data"|                                      |
|               | (internal: true)           | Salida HTTPS (:443) bajo demanda     |
|               v                            |                                      |
|  +------------------------------------+    |                                      |
|  | mongo (mongo:8.0 :27017 interno)   |    |                                      |
|  | - BD: adventurers_hub              |    |                                      |
|  | - Usuario acotado: adventurers_app |    |                                      |
|  | - Volumen persistente: mongo_data  |    |                                      |
|  +------------------------------------+    |                                      |
+--------------------------------------------|--------------------------------------+
                                             |
          +----------------------------------+----------------------------------+
          |                                                                     |
          v                                                                     v
+----------------------------------------+            +-----------------------------------------+
|     PROVEEDORES CLOUD DE IA (HTTPS)    |            |       PASARELA DE PAGOS (HTTPS)         |
| - Groq API (openai/gpt-oss-20b)        |            | - Flow Sandbox (sandbox.flow.cl/api)    |
| - HF FLUX.1-schnell + Pollinations     |            | - Firma HMAC-SHA256 + payment/getStatus |
| - Google GenAI (diagnóstico modelos)   |            | - Timeout acotado <= 10s (SLA < 15s)    |
+----------------------------------------+            +-----------------------------------------+
```

### 2.2 Stack Tecnológico y Versiones Verificadas

| Capa / Ámbito | Tecnología / Paquete | Versión Exacta en Repositorio | Fuente Verificada |
| :--- | :--- | :--- | :--- |
| **Frontend UI** | React / React DOM | `^19.2.0` | `frontend/package.json` |
| **Bundler / Dev Server** | Vite | `^7.3.1` | `frontend/package.json` |
| **Estilos e Iconografía** | Tailwind CSS v4 + Lucide React | `^4.2.1` / `^0.575.0` | `frontend/package.json` |
| **Estado y Cliente HTTP** | Zustand + Axios | `^5.0.11` / `^1.13.6` | `frontend/package.json` |
| **Build Node (Docker vs. CI)** | Node.js | `22-alpine` (Docker) / `20` (GitHub Actions CI) | `frontend/Dockerfile`, `.github/workflows/ci.yml` |
| **Servidor Web / Proxy** | Nginx Unprivileged | `1.31-alpine` | `frontend/Dockerfile`, `frontend/nginx.conf` |
| **Lenguaje Backend** | Python | `3.12` (`python:3.12-slim`) | `Dockerfile`, `.github/workflows/ci.yml` |
| **Framework y WSGI** | Flask + Flask-Cors + Gunicorn | `3.1.3` / `6.0.2` / `23.0.0` | `requirements.txt`, `Dockerfile` |
| **Seguridad y Criptografía** | PyJWT + Werkzeug | `2.11.0` / `3.1.6` | `requirements.txt` |
| **Driver y Base de Datos** | MongoDB + PyMongo + Flask-PyMongo | `mongo:8.0` / `4.16.0` / `3.0.1` | `compose.yaml`, `requirements.txt` |
| **Conectores IA, Imagen y HTTP** | Groq SDK + Google GenAI + Pillow + Requests | `1.1.2` / `1.66.0` / `13.0.0` / `2.32.5` | `requirements.txt` |
| **Orquestación Local** | Docker Compose v2 | Especificación Compose (`compose.yaml`) | `compose.yaml` |

---

## 3. Estructura del Repositorio

> **Nota sobre el archivo Compose:** El archivo de orquestación en la raíz sigue la convención estándar de Docker Compose v2 y se llama **`compose.yaml`** (no `docker-compose.yml`). Todos los comandos `docker compose ...` lo detectan automáticamente.

```text
TheAdventurersHub/
├── app.py                              # Punto de entrada Flask, seguridad HTTP/CORS, rutas de campañas,
│                                       # galería/assets, IA Lab y comando CLI `preparar-indices`
├── backend/                            # Módulos backend desacoplados por dominio (arquitectura objetivo)
│   └── app/
│       ├── config.py                   # Validación estricta de variables Flow (Sandbox/Prod, HTTPS, timeouts)
│       ├── extensions.py               # Instancia PyMongo, decorador JWT+CSRF (`@token_required`) y `@rate_limit`
│       ├── auth/                       # Dominio de perfil, correo único sparse y consulta de suscripción
│       │   ├── repository.py           # Acceso a datos e índice `email` único sparse en `usuarios`
│       │   ├── routes.py               # Blueprint `auth_bp` (`/api/perfil`, `/api/perfil/email`, `/suscripcion`)
│       │   └── service.py              # Normalización de email, cálculo UTC de vigencia y serialización
│       ├── integrations/
│       │   └── flow_client.py          # Cliente REST aislado para Flow (`payment/create`, `getStatus`, HMAC-SHA256)
│       └── pagos/                      # Dominio comercial «Pase Aventurero Total»
│           ├── catalog.py              # Catálogo interno autoritativo (`pase-aventurero-30d`, $1.490 CLP, 30 días)
│           ├── repository.py           # Persistencia atómica en `ordenes`, `transacciones_pago` e índices
│           ├── routes.py               # Blueprint `pagos_bp` (`/api/planes`, `/iniciar`, `/confirmacion`, `/retorno`)
│           └── service.py              # Máquina de estados, validación de integridad, idempotencia y reconciliación
├── frontend/                           # Single Page Application (React 19 + Vite 7 + Tailwind CSS v4)
│   ├── Dockerfile                      # Build multi-stage (Node 22 -> nginx-unprivileged 1.31 en puerto 8080)
│   ├── nginx.conf                      # SPA fallback (`try_files`) y proxy reverso `/api/` -> `backend:5000`
│   ├── package.json                    # Scripts (`dev`, `build`, `lint`, `preview`) y dependencias npm
│   └── src/
│       ├── App.jsx                     # Enrutamiento de pestañas, rehidratación `/api/csrf` y retorno de pago Flow
│       ├── api.js                      # Instancia Axios (`withCredentials: true`, inyección `X-CSRF-Token`)
│       ├── store/authStore.js          # Estado de autenticación en memoria con Zustand (sin JWT en localStorage)
│       └── components/                 # Vistas: LoginForm, RegisterForm, Dashboard, CampaignCard, CampaignDetails,
│                                       # CreateCampaignModal, JoinCampaignModal, IALab, Gallery, Checkout,
│                                       # ProtectedAssetImage
├── docker/
│   └── mongo/init-app-user.sh          # Crea en el primer arranque el usuario `MONGO_APP_USERNAME` (rol `readWrite`)
├── tests/                              # Suite automatizada con `unittest` (ejecutada en local y en CI)
│   ├── test_security.py                # Pruebas de hardening: SECRET_KEY, JWT HttpOnly, CSRF, CORS, PNG y IDOR
│   └── test_flow_pagos.py              # Pruebas unitarias/integración de firmas HMAC, webhook, retorno e idempotencia
├── docs/                               # Documentación técnica y normativa del proyecto
│   ├── architecture.md                 # Lineamientos arquitectónicos generales
│   ├── security-hardening.md           # Controles de seguridad y endurecimiento
│   ├── estado-main.md                  # Bitácora técnica de integración hacia `main`
│   └── po/                             # Documentación normativa aprobada por el Product Owner
│       ├── alcance_requisitos_aceptacion.md  # Actores, procesos PN-01..PN-10, matriz RF/RNF y brechas GAP-01..16
│       └── flujo_negocio_pagos_flow.md       # Reglas comerciales, estados, SLA <15s y criterios Gherkin de Flow
├── .github/
│   ├── scripts/check-conventional-commits.mjs # Validador automático de Conventional Commits en Pull Requests
│   └── workflows/ci.yml                # Pipeline CI: Conventional Commits + Backend Python 3.12 + Frontend Node 20
├── compose.yaml                        # Orquestación Docker Compose (`mongo`, `backend`, `frontend`, redes y volúmenes)
├── Dockerfile                          # Imagen endurecida del backend Python 3.12 + Gunicorn (`USER app`)
├── requirements.txt                    # Dependencias Python del backend con versiones fijadas
├── .env.example                        # Plantilla base de configuración local (sin secretos)
├── AGENTS.md                           # Reglas de desarrollo, ramas, commits y seguridad del repositorio
├── CONTRIBUTING.md                     # Guía de contribución y flujo Git (`develop` -> PRs)
└── SECURITY.md                         # Política de reporte y manejo de vulnerabilidades
```

---

## 4. Modelo de Datos en MongoDB (Diseño Híbrido NoSQL)

### 4.1 Justificación del Modelado Híbrido

La base de datos `adventurers_hub` en **MongoDB 8.0** aplica un **diseño documental híbrido** que combina referencias normalizadas (`ObjectId`) con arreglos embebidos acotados:
- **Arreglos embebidos acotados con operadores atómicos (`$addToSet`):** En `campanas.jugadores[]` (típicamente 3 a 8 jugadores por mesa de rol) y `usuarios.ordenes_aplicadas[]`, embeber los `ObjectId` permite verificar pertenencia e idempotencia en una sola operación atómica de documento en MongoDB standalone, sin requerir transacciones multi-documento ni tablas intermedias N:M.
- **Referencias por `ObjectId` para colecciones de crecimiento abierto:** Los recursos generados (`assets`), auditorías de IA (`logs_generacion`), órdenes de compra (`ordenes`) y eventos de pasarela (`transacciones_pago`) crecen continuamente con el uso, por lo que se almacenan en colecciones independientes referenciando `usuario_id`, `campana_id` u `orden_id` para evitar superar el límite de 16 MB por documento y aislar contención de escritura.

### 4.2 Las 7 Colecciones Reales e Índices

| # | Colección | Propósito | Campos Principales (`as-built`) | Índices Declarados en Código |
| :---: | :--- | :--- | :--- | :--- |
| 1 | **`usuarios`** | Cuentas de jugadores/DMs y estado de suscripción | `_id`, `username`, `password_hash`, `email` *(opcional, minúsculas)*, `fecha_registro`, `suscripcion_activa_hasta`, `fecha_ultima_renovacion`, `ordenes_aplicadas[]` | • `username` (**único**, creado en `/api/registro`)<br>• `email` (**único + `sparse: true`**, creado en `asegurar_indices_usuarios()`) |
| 2 | **`campanas`** | Mesas creadas, DM propietario y miembros | `_id`, `nombre`, `descripcion`, `codigo_invitacion` *(8 chars sin ambiguos `0/O/1/I`)*, `dm_id` (`ObjectId`), `jugadores[]` (`ObjectId[]`) | • `codigo_invitacion` (**único estricto**, verificado y creado por CLI `preparar-indices`) |
| 3 | **`assets`** | Fichas JSON de NPCs y metadatos de retratos PNG | `_id`, `usuario_id`, `campana_id` *(`ObjectId` o `null`)*, `tipo` (`"NPC"` \| `"Retrato"`), `nombre`, `prompt_original` *(dict JSON o string)*, `file_path` *(ruta relativa PNG)*, `estado_aprobacion` (`"Pendiente"` \| `"Aprobado"` \| `"Rechazado"`), `fecha_creacion` | • `_id` primario *(índices secundarios por `usuario_id` / `campana_id` registrados en `GAP-10`)* |
| 4 | **`logs_generacion`** | Auditoría de síntesis de retratos con IA | `_id`, `usuario_id`, `prompt_original`, `art_prompt`, `fecha` (UTC), `engine_texto` (`"Groq-gpt-oss-20b"`), `engine_imagen` (`"HF-Flux-Schnell"` \| `"Pollinations-Flux"`) | • `_id` primario |
| 5 | **`rate_limits`** | Ventanas deslizantes/fijas contra fuerza bruta y abuso de cuota | `_id` *(digest `HMAC-SHA256` de `scope:identity:window`)*, `count` (entero atómico `$inc`), `expires_at` (UTC) | • `expires_at` (**índice TTL** con `expireAfterSeconds=0`, purga automática en MongoDB) |
| 6 | **`ordenes`** | Órdenes de compra del Pase Aventurero Total | `_id`, `orden_comercio` (`AH-YYYYMMDDHHMMSS-HEX8`), `usuario_id`, `email_pagador`, `plan_id`, `items[]`, `monto_total` (`1490`), `moneda` (`"CLP"`), `duracion_dias` (`30`), `estado`, `activacion_estado`, `activacion_intento_en`, `confirmacion_recibida_en`, `requiere_reconciliacion`, `suscripcion_aplicada`, `vigencia_base_previa`, `vigencia_otorgada_hasta`, `flow_token`, `ultimo_token_flow`, `flow_orden`, `flow_status`, `fecha_creacion`, `fecha_actualizacion`, `fecha_pago` | • `orden_comercio` (**único**)<br>• `flow_token_unique_partial`: `flow_token` (**único parcial** con `partialFilterExpression: {"flow_token": {"$type": "string"}}`; retira automáticamente el índice `sparse` heredado `flow_token_1`)<br>• Compuesto `[("usuario_id", 1), ("fecha_creacion", -1)]`<br>• Compuesto `[("requiere_reconciliacion", 1), ("activacion_estado", 1)]` |
| 7 | **`transacciones_pago`** | Bitácora inmutable de eventos de pasarela Flow | `_id`, `orden_id`, `orden_comercio`, `flow_token`, `flow_orden`, `tipo_evento` (`"creacion"` \| `"confirmacion"` \| `"confirmacion_timeout"` \| `"retorno"` \| `"reconciliacion"`), `estado_flow`, `estado_orden`, `idempotente`, `requiere_reconciliacion`, `fecha_evento` | • Compuesto `[("orden_id", 1), ("fecha_evento", -1)]` |

### 4.3 Inicialización de Índices (`preparar-indices`)

Antes de aceptar tráfico HTTP, el comando CLI `preparar-indices` valida que no existan códigos de invitación duplicados en `campanas` y asegura el índice único estricto sobre `campanas.codigo_invitacion`:

- **En Docker Compose y en `python app.py`:** Se ejecuta **automáticamente** en cada arranque (`Dockerfile` ejecuta `flask --app app preparar-indices && exec gunicorn ...`).
- **Ejecución manual en contenedor Docker activo (idempotente):**
  ```bash
  docker compose exec backend flask --app app preparar-indices
  ```
- **Ejecución manual en entorno virtual local:**
  ```bash
  python -m flask --app app preparar-indices
  ```
Los índices de `usuarios`, `rate_limits`, `ordenes` y `transacciones_pago` son asegurados automáticamente de forma perezosa (*lazy initialization*) e idempotente por sus respectivos repositorios en la primera operación de cada dominio.

---

## 5. Seguridad Implementada (Controles Verificados)

1. **Autenticación JWT en Cookie `HttpOnly` + Protección Anti-CSRF Doble:**
   - Al iniciar sesión (`POST /api/login`), el servidor firma un JWT `HS256` con `SECRET_KEY` ($\ge 32$ bytes obligatorios en arranque; *fail-fast* si es menor o de ejemplo), con `iss="the-adventurers-hub"` y expiración de **30 minutos** (`exp`, `iat`, `usuario_id`, `csrf`).
   - El JWT viaja exclusivamente en la cookie `HttpOnly` `access_token` (`Path=/api`, `SameSite=Lax` por defecto, `Secure=true` automático cuando `APP_ENV=production`) y **jamás se guarda en `localStorage`**.
   - El frontend mantiene el `csrf_token` únicamente en memoria (`api.js` / `GET /api/csrf`) y lo adjunta en la cabecera `X-CSRF-Token`. Para toda petición autenticada por cookie con método distinto de `GET`/`HEAD`/`OPTIONS`, `@token_required` compara `X-CSRF-Token` en tiempo constante (`hmac.compare_digest`), rechazando con `403 Validación CSRF fallida` cualquier intento forjado.

2. **Políticas de Credenciales, Validación de Entradas y Cabeceras HTTP:**
   - `username` restringido por expresión regular `^[A-Za-z0-9_-]{3,32}$`; contraseñas exigidas entre **12 y 128 caracteres**, almacenadas con `werkzeug.security.generate_password_hash` (nunca en texto claro).
   - Límite global de payload HTTP en Flask/Nginx de **8 MB** (`MAX_CONTENT_LENGTH = 8 MB`, `client_max_body_size 8m`), fichas JSON acotadas a **100 KB** (`413`) y prompts acotados a 1–2000 caracteres.
   - Todas las respuestas inyectan `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Cache-Control: no-store` y `Strict-Transport-Security` en producción. Los manejadores globales ocultan trazas internas devolviendo mensajes genéricos en `500`.

3. **Muro Anti-Spoilers, Prevención de IDOR y Entrega Privada de Archivos:**
   - **Aislamiento de campañas:** `GET /api/campanas/<id>` verifica pertenencia (`es_dm` o `es_jugador`), devolviendo `403` a cualquier tercero autenticado.
   - **Ocultamiento de invitación:** Tanto en `GET /api/campanas` como en `GET /api/campanas/<id>`, el campo `codigo_invitacion` solo se entrega al `dm_id`; los jugadores reciben `"Oculto"`.
   - **Cola de moderación del DM:** Todo recurso guardado con `campana_id` ingresa con `estado_aprobacion: "Pendiente"`. Solo el `dm_id` puede invocar `POST /api/assets/<id>/moderacion` para pasar a `"Aprobado"` o `"Rechazado"` (`403` si lo intenta un jugador). Los jugadores solo reciben en el listado los recursos `"Aprobado"`.
   - **Descarga binaria autenticada y validación de PNG:** Nginx no expone el directorio de retratos. Cada imagen se carga mediante `ProtectedAssetImage.jsx` contra `GET /api/assets/<id>/file`, que exige sesión activa y comprueba: (a) propietario si es personal, (b) DM de la campaña, o (c) Jugador de la campaña **solo si `estado_aprobacion == "Aprobado"`** (`403` en caso contrario). Al guardar (`POST /api/assets/guardar-imagen`), se exige firma mágica binaria real `\x89PNG\r\n\x1a\n`, tamaño máximo de **5 MB**, nombre `UUIDv4.png` y verificación `Path.relative_to(FOUNDRY_DATA_PATH)` en `resolve_asset_file()` para bloquear *Path Traversal*.

4. **Rate Limiting Persistente con TTL en MongoDB:**
   - El decorador `@rate_limit` calcula un identificador anónimo firmado con `HMAC-SHA256` (`SECRET_KEY`) sobre `scope:identidad:ventana` (IP para rutas públicas; `usuario_id` para rutas autenticadas) e incrementa atómicamente `rate_limits.count`. Si excede el umbral, responde **`429 Too Many Requests`** incluyendo la cabecera estándar **`Retry-After`**.

5. **Contenedores Endurecidos (*Hardened Containers*):**
   - `backend` y `frontend` corren como usuarios sin privilegios (`app` y `nginx-unprivileged`), con sistema de archivos raíz en solo lectura (`read_only: true`), `tmpfs: /tmp`, `security_opt: no-new-privileges:true`, y `mongo` aislado en la red interna `data` (`internal: true`, sin puertos publicados al host).

---

## 6. Integración de Pagos con Flow Sandbox (`$1.490 CLP / 30 días`)

> **Alcance normativo vigente:** El sistema opera **exclusivamente contra Flow Sandbox (`FLOW_ENV=sandbox`, `https://sandbox.flow.cl/api`)**. No captura ni almacena datos de tarjetas (PCI fuera del alcance del servidor propio) ni ejecuta cobros recurrentes automáticos.

### 6.1 Especificación del Plan Comercial

- **ID / SKU:** `pase-aventurero-30d`
- **Nombre en catálogo:** `Pase Aventurero Total (30 días - Acceso Completo)` (`backend/app/pagos/catalog.py`)
- **Precio fijo autoritativo:** **`$1.490 CLP`** (`monto: 1490`, `moneda: "CLP"` — el backend ignora cualquier monto proveniente del cliente).
- **Duración y regla de acumulación:** **30 días corridos exactos** (`timedelta(days=30)`). Si el usuario no tenía pase activo o ya estaba vencido, se calcula `fecha_pago + 30 días`; si renueva anticipadamente con saldo vigente, **acumula sin pérdida** (`suscripcion_activa_hasta + 30 días`).

### 6.2 Flujo de Seguridad, Separación Retorno vs. Confirmación e Idempotencia

1. **Inicio de compra (`POST /api/pagos/flow/iniciar`):**
   - Valida sesión JWT + CSRF y correo del pagador (usando `usuarios.email` o guardando el correo enviado en el checkout).
   - Genera una orden única `AH-YYYYMMDDHHMMSS-HEX8` en `ordenes` (`estado="pendiente"`, `activacion_estado="pendiente"`), firma todos los parámetros ordenados alfabéticamente con `HMAC-SHA256` (`FLOW_SECRET_KEY`) e invoca `POST https://sandbox.flow.cl/api/payment/create`.
   - Verifica que la URL devuelta por Flow pertenezca estrictamente a `https://sandbox.flow.cl` (tanto en backend como en `Checkout.jsx`) antes de redirigir el navegador a `url_pago`.

2. **Separación estricta entre Retorno Visual y Acreditación Servidor-a-Servidor:**
   - **Retorno del navegador (`POST | GET /api/pagos/flow/retorno`):** Recibe al usuario tras salir de Flow y redirige mediante **`303 See Other`** hacia `FRONTEND_PUBLIC_URL/?pago_orden=AH-...&estado=...` (o `/?pago_error=...`). **La llegada del navegador o los query params en la URL jamás acreditan por sí solos la suscripción.**
   - **Autoridad servidor-a-servidor (`POST /api/pagos/flow/confirmacion` + `GET /payment/getStatus`):** El backend solo acredita los 30 días cuando consulta directamente de servidor a servidor `GET https://sandbox.flow.cl/api/payment/getStatus` con firma HMAC-SHA256 y comprueba las **4 invariantes**:
     1. `commerceOrder == orden.orden_comercio`
     2. `amount == 1490`
     3. `currency == "CLP"`
     4. `status == 2` (`pagada`)

3. **Estados de Orden y Reconciliación Bajo SLA `< 15s`:**
   - **`pendiente`** (`flow_status = 1`): Creada en espera de pago en Flow.
   - **`en_proceso` / `en_reconciliacion`**: Bloqueo atómico temporal (`60 s`) durante la acreditación o estado persistido cuando `payment/getStatus` sufre un timeout de red. Dado que Flow exige respuesta al webhook en `< 15 s`, `FlowClient` acota su timeout HTTP a $\le 10\text{ s}$ (`8.0 s` por defecto), persiste el token con `requiere_reconciliacion=True` y responde **`HTTP 200 OK`** idempotente; la orden se completa automáticamente al consultar `/api/perfil`, `/api/perfil/suscripcion` o `/api/ordenes/<orden_comercio>`.
   - **`pagada`** (`flow_status = 2`, `activacion_estado = "aplicada"`): +30 días acreditados exitosamente.
   - **`rechazada`** (`flow_status = 3`): Medio de pago rechazado sin cargo.
   - **`anulada`** (`flow_status = 4`): Orden cancelada por el usuario o expirada en Flow *(el componente `Checkout.jsx` contempla tanto `anulada` como el alias visual `cancelada` mostrando «El pago fue cancelado.»)*.
   - **`fallida`**: Error previo de comunicación al intentar abrir la sesión en `payment/create`.

4. **Idempotencia Estricta (`ordenes_aplicadas`):**
   - Antes de actualizar `usuarios`, el backend fija `vigencia_otorgada_hasta` en la orden y aplica el cambio en `usuarios` exigiendo `"ordenes_aplicadas": {"$ne": orden_id}` junto con `"$addToSet": {"ordenes_aplicadas": orden_id}`. Si Flow reenvía el webhook varias veces o colisiona en paralelo con `/retorno`, todas las repeticiones devuelven `200 OK` (`idempotente: true`) y **los 30 días se suman exactamente una única vez**.

---

## 7. Instalación, Configuración y Arranque Paso a Paso (Windows / Linux)

### 7.1 Prerrequisitos

- **Git** instalado.
- **Docker Desktop** (con motor **WSL 2** habilitado en Windows 10/11) o **Docker Engine + Docker Compose v2** en Linux.
- *(Opcional para ejecución sin Docker)*: **Python 3.12+**, **Node.js 20+** y una instancia local de **MongoDB 8.0**.
- *(Opcional para integraciones externas)*: Claves gratuitas/sandbox de **Groq**, **Hugging Face**, **Google AI Studio** y **Flow Sandbox** (`sandbox.flow.cl`).

### 7.2 Configuración del Archivo `.env`

> **ADVERTENCIA DE SEGURIDAD:** Nunca subas el archivo `.env` ni credenciales reales al repositorio Git (`.env` está excluido en `.gitignore`). Cada desarrollador o nodo local debe generar sus propios secretos aleatorios.

1. Copia la plantilla base en la raíz del proyecto:

   **PowerShell (Windows):**
   ```powershell
   Copy-Item .env.example .env
   ```

   **Bash (Linux / macOS):**
   ```bash
   cp .env.example .env
   ```

2. Genera valores criptográficos locales para `SECRET_KEY` y para las contraseñas de MongoDB:

   ```bash
   # 1) Generar SECRET_KEY (>= 32 bytes; produce ~64 caracteres URL-safe):
   python -c "import secrets; print(secrets.token_urlsafe(48))"

   # 2) Generar contraseñas hexadecimales para MONGO_ROOT_PASSWORD y MONGO_APP_PASSWORD
   #    (solo alfanuméricas para no requerir escape en MONGO_URI ni fallar en init-app-user.sh):
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Completa las variables en `.env` según la siguiente tabla de referencia real:

| Variable en `.env` | Obligatoria | Valor por Defecto / Ejemplo Local | Propósito Real en Código y Docker Compose |
| :--- | :---: | :--- | :--- |
| **`SECRET_KEY`** | **Sí** | *(64 chars aleatorios)* | **Clave maestra de sesión y JWT (`HS256`)** + llave HMAC de `rate_limits`. **Nota:** el proyecto usa `SECRET_KEY` (no `JWT_SECRET`); debe tener **al menos 32 bytes** o el backend abortará el inicio. |
| `APP_ENV` | Sí | `development` | Entorno (`development` o `production`). En `production` exige HTTPS estricto en CORS y Flow. |
| `APP_HOST` / `PORT` | No | `127.0.0.1` / `5000` | Bind y puerto para ejecución directa (`python app.py`). En Compose se fuerzan internamente a `0.0.0.0:5000`. |
| `MONGO_ROOT_USERNAME` | **Sí (Compose)** | `adventurers_root` | Usuario administrador inicial del contenedor `mongo:8.0`. |
| `MONGO_ROOT_PASSWORD` | **Sí (Compose)** | *(hex aleatorio)* | Contraseña root de MongoDB (usada también por el healthcheck de `mongo`). |
| `MONGO_APP_USERNAME` | **Sí (Compose)** | `adventurers_app` | Usuario de privilegio mínimo (`readWrite` sobre `adventurers_hub`); solo admite `[A-Za-z0-9_-]`. |
| `MONGO_APP_PASSWORD` | **Sí (Compose)** | *(hex aleatorio)* | Contraseña del usuario de aplicación en Compose (solo `[A-Za-z0-9_-]`). |
| `MONGO_URI` | Solo sin Docker | `mongodb://localhost:27017/adventurers_hub` | URI usada al correr `python app.py` fuera de Docker. En `compose.yaml` se construye automáticamente hacia `@mongo:27017`. |
| `WEB_BIND_ADDRESS` | No | `127.0.0.1` | Interfaz del host donde Nginx publica el puerto web (`0.0.0.0` para exponer en red LAN). |
| `WEB_PORT` | No | `8080` | Puerto HTTP expuesto en el host por el contenedor `frontend` (Nginx). |
| `WEB_CONCURRENCY` | No | `2` | Número de procesos worker de Gunicorn en el contenedor `backend`. |
| `CORS_ORIGINS` | No | `http://localhost:5173,http://localhost:8080` | Lista separada por comas de orígenes permitidos en `/api/*`. Si defines esta variable en `.env` usando Docker, incluye `http://localhost:8080`. |
| `COOKIE_SECURE` | No | `false` | Fuerza atributo `Secure` en la cookie `access_token` (`true` bajo HTTPS). |
| `COOKIE_SAMESITE` | No | `Lax` | Política `SameSite` de la cookie JWT (`Strict`, `Lax` o `None`). |
| `TRUST_PROXY_COUNT` | No | `0` (`1` en Compose) | Saltos de proxy confiables para `ProxyFix` (`compose.yaml` fija `1` detrás de Nginx). |
| `FOUNDRY_DATA_PATH` | No | `./var/foundry/imports` | Carpeta raíz de retratos PNG dentro del contenedor (`/data/foundry/imports`) o en modo local (`./var/foundry/imports`). Los archivos se organizan como `<nombre_campana\|personal>/<username>/<nombre_npc>.png`. |
| `FOUNDRY_DATA_HOST_PATH` | No | `./var/foundry` | Carpeta del host que Compose monta en `/data/foundry`. En producción apúntala a una subcarpeta de `Data` de Foundry VTT (por ejemplo `.../Data/assets/adventurers-hub`) para que Foundry vea los retratos. |
| `VITE_FOUNDRY_URL` | No | `http://localhost:30000` | URL del servidor Foundry VTT abierta desde el botón `ABRIR FOUNDRY VTT` (build-arg de Vite). |
| `GROQ_API_KEY` | Opcional | *(vacío o `gsk_...`)* | Llave de Groq para generación de NPCs (`npc-rapido`) y optimización de prompts artísticos. |
| `HUGGINGFACE_API_KEY` | Opcional | *(vacío o `hf_...`)* | Token de Hugging Face Inference para generar retratos PNG con `FLUX.1-schnell`. |
| `GOOGLE_API_KEY` | Opcional | *(vacío)* | Llave de Google GenAI para el endpoint `/api/ia/diagnostico`. |
| `FLOW_ENV` | Sí (Pagos) | `sandbox` | Ambiente autorizado de Flow (`sandbox`). |
| `FLOW_API_URL` | Sí (Pagos) | `https://sandbox.flow.cl/api` | Endpoint REST oficial de Flow validado contra lista blanca de hosts. |
| `FLOW_API_KEY` | Opcional | *(llave Sandbox)* | API Key del comercio en Flow Sandbox. Si está vacía, `/iniciar` responde `503` controlado. |
| `FLOW_SECRET_KEY` | Opcional | *(secreto Sandbox)* | Secret Key de Flow Sandbox usada para firmar parámetros con `HMAC-SHA256`. |
| `FLOW_RETURN_URL` | No* | Vacío o `http://localhost:8080/api/pagos/flow/retorno` | URL a la que Flow redirige el navegador tras pagar. *Si se deja vacía, Compose usa `:8080` y Flask directo usa `:5000`.* **En Docker nunca uses `:5000`.** |
| `FLOW_CONFIRMATION_URL` | No* | Vacío o URL de túnel HTTPS (`https://.../api/pagos/flow/confirmacion`) | URL del webhook servidor-a-servidor de Flow. Para recibir webhooks reales desde Internet en local, apunta aquí tu túnel HTTPS hacia el puerto `8080`. |
| `FRONTEND_PUBLIC_URL` | No* | Vacío o `http://localhost:8080` | URL base a la que `/api/pagos/flow/retorno` redirige (`303`) al usuario. *En Docker debe apuntar a `:8080` (no a `:5173`).* |

> **Carpeta de retratos y Foundry VTT:** `compose.yaml` monta `${FOUNDRY_DATA_HOST_PATH:-./var/foundry}` en `/data/foundry`. Para que Foundry vea los PNG, define `FOUNDRY_DATA_HOST_PATH` como una subcarpeta de la carpeta `Data` de Foundry (por ejemplo `C:/FoundryVTT/Data/assets/adventurers-hub`). En Linux, la carpeta del host debe ser escribible por el usuario `app` del contenedor; en Docker Desktop para Windows/macOS la traducción de permisos es automática.

### 7.3 Arranque con Docker Compose (Recomendado)

1. Construye las imágenes e inicia todo el stack en segundo plano:
   ```bash
   docker compose up -d --build
   ```

2. Verifica que los **tres contenedores** alcancen el estado **`healthy`**:
   ```bash
   docker compose ps
   ```
   Salida esperada:
   - `adventurers-hub-mongo-1` → `Up ... (healthy)` (`27017/tcp` interno)
   - `adventurers-hub-backend-1` → `Up ... (healthy)` (`5000/tcp` interno)
   - `adventurers-hub-frontend-1` → `Up ... (healthy)` (`127.0.0.1:8080->8080/tcp`)

3. *(Opcional)* Verifica manualmente la preparación de índices en MongoDB (ya ejecutada automáticamente en el arranque del contenedor `backend`):
   ```bash
   docker compose exec backend flask --app app preparar-indices
   ```

4. Abre la aplicación en tu navegador en **[http://localhost:8080](http://localhost:8080)**.
   > **Importante:** En Docker Compose, el puerto `5000` del backend y el `27017` de MongoDB son **estrictamente internos** a las redes privadas de Docker y no son accesibles directo desde el navegador. Todo el tráfico web y de `/api/*` ingresa a través de Nginx en `http://localhost:8080`.

5. **Cuando modifiques `.env`:** Usa `docker compose up -d` (no `docker compose restart`, ya que `restart` no recarga cambios de `.env` dentro del contenedor). Si modificaste `VITE_FOUNDRY_URL`, agrega `--build`.

### 7.4 Ejecución Manual para Desarrollo Local (Sin Docker)

Con una instancia local de MongoDB activa en `mongodb://localhost:27017/adventurers_hub`:

**Terminal 1 — Backend (Flask en `:5000`):**
```powershell
python -m venv .venv
# En Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# En Linux / macOS: source .venv/bin/activate

pip install -r requirements.txt
python -m flask --app app preparar-indices
python app.py
```

**Terminal 2 — Frontend (Vite en `:5173`):**
```powershell
cd frontend
npm install
npm run dev
```
*(En este modo sin Docker, accede en `http://localhost:5173` y configura `VITE_API_URL=http://localhost:5000/api` en `frontend/.env` si no usas proxy reverso).*

---

## 8. Referencia Rápida de Endpoints de la API

Todas las rutas mutadoras (`POST`, `PUT`, `DELETE`) autenticadas mediante la cookie `access_token` exigen la cabecera **`X-CSRF-Token`**.

### 8.1 Autenticación, Sesión y Perfil (`app.py` + `backend/app/auth/routes.py`)

| Método | Ruta | Auth JWT | CSRF | Rate Limit | Rol Permitido / Descripción |
| :---: | :--- | :---: | :---: | :---: | :--- |
| `POST` | `/api/registro` | No | No | `5 / hora` (IP) | Visitante. Crea cuenta (`username` 3–32 chars, `password` 12–128 chars). |
| `POST` | `/api/login` | No | No | `10 / 15m` (IP) | Visitante. Valida credenciales, fija cookie `HttpOnly` `access_token` (30 min) y retorna `csrf_token`. |
| `GET` | `/api/csrf` | Sí | No | — | Usuario autenticado. Rehidrata estado de sesión y devuelve `csrf_token` vigente. |
| `POST` | `/api/logout` | Sí | **Sí** | — | Usuario autenticado. Elimina la cookie `access_token`. |
| `GET` | `/api/perfil` | Sí | No | — | Usuario autenticado. Retorna perfil, `email`, vigencia de pase y ejecuta reconciliación Flow pendiente. |
| `GET` | `/api/perfil/suscripcion` | Sí | No | — | Usuario autenticado. Retorna `es_suscriptor_activo`, `suscripcion_activa_hasta` y `email` (con reconciliación). |
| `GET` | `/api/perfil/email` | Sí | No | — | Usuario autenticado. Consulta correo registrado y estado actual de suscripción. |
| `POST`, `PUT` | `/api/perfil/email` | Sí | **Sí** | `10 / hora` (Usuario) | Usuario autenticado. Registra o actualiza correo único normalizado (`409` si pertenece a otra cuenta). |

### 8.2 Campañas e Invitaciones (`app.py`)

| Método | Ruta | Auth JWT | CSRF | Rate Limit | Rol Permitido / Descripción |
| :---: | :--- | :---: | :---: | :---: | :--- |
| `POST` | `/api/campanas` | Sí | **Sí** | `10 / día` (Usuario) | Cualquier autenticado (pasa a ser **DM** de esa campaña). Crea campaña y código único de 8 chars. |
| `GET` | `/api/campanas` | Sí | No | — | DM / Jugador. Lista campañas propias o donde participa (`codigo_invitacion` oculto para Jugadores). |
| `POST` | `/api/campanas/unirse` | Sí | **Sí** | `20 / hora` (Usuario) | Jugador (distinto del DM y no miembro previo). Incorpora a `jugadores[]` por código de 6–8 chars. |
| `GET` | `/api/campanas/<campana_id>` | Sí | No | — | Solo miembros (**DM** o **Jugador** de la campaña). Aplica **Muro Anti-Spoilers** sobre código y assets. |

### 8.3 Galería, Archivos y Moderación Anti-Spoilers (`app.py`)

| Método | Ruta | Auth JWT | CSRF | Rate Limit | Rol Permitido / Descripción |
| :---: | :--- | :---: | :---: | :---: | :--- |
| `POST` | `/api/assets` | Sí | **Sí** | `30 / hora` (Usuario) | Autenticado (y miembro si indica `campana_id`). Guarda NPC/recurso ($\le 100\text{ KB}$); nace `Pendiente` en campaña. |
| `POST` | `/api/assets/guardar-imagen` | Sí | **Sí** | `10 / hora` (Usuario) | Autenticado (y miembro si indica `campana_id`). Valida PNG real ($\le 5\text{ MB}$), acepta `npc_id` para vincular el retrato a un NPC propio y escribe en `FOUNDRY_DATA_PATH`. |
| `GET` | `/api/assets` | Sí | No | — | Propietario (`usuario_id`). Lista recursos propios de la galería personal (`Tus Crónicas`) con `npc_id`, `campana_id` y estado. |
| `GET` | `/api/assets/<asset_id>/file` | Sí | No | — | Dueño (personal), **DM** (todos los de su campaña) o **Jugador** (solo `Aprobado` de su campaña). Sirve el PNG. |
| `POST` | `/api/assets/<asset_id>/moderacion` | Sí | **Sí** | — | **Exclusivo DM (`dm_id`)** de la campaña asociada. Actualiza `estado_aprobacion` a `Aprobado` o `Rechazado` y lo propaga a los retratos del NPC. |
| `POST` | `/api/assets/<asset_id>/vincular` | Sí | **Sí** | `30 / hora` (Usuario) | **Dueño** del recurso. Mueve un recurso personal (junto con sus retratos vinculados) a la carpeta `<nombre_campana>/<username>/` de `FOUNDRY_DATA_PATH` y lo deja `Pendiente`. |
| `DELETE` | `/api/assets/<asset_id>` | Sí | **Sí** | — | **Exclusivo creador (`usuario_id`)** del asset. *Hard delete* en MongoDB + borrado físico del PNG en disco; elimina también los retratos vinculados al NPC. |

### 8.4 Laboratorio de IA y Diagnóstico (`app.py`)

| Método | Ruta | Auth JWT | CSRF | Rate Limit | Rol Permitido / Descripción |
| :---: | :--- | :---: | :---: | :---: | :--- |
| `POST` | `/api/ia/npc-rapido` | Sí | **Sí** | `10 / hora` (Usuario) | Usuario autenticado. Genera ficha JSON de NPC con Groq (`openai/gpt-oss-20b`). |
| `POST` | `/api/ia/generar-imagen` | Sí | **Sí** | `5 / hora` (Usuario) | Usuario autenticado. Optimiza prompt con Groq, sintetiza PNG (`HF FLUX.1` / respaldo `Pollinations`) y audita en `logs_generacion`. |
| `GET` | `/api/ia/diagnostico` | Sí | No | — | Usuario autenticado *(pendiente restringir a rol Admin en `GAP-08`)*. Lista modelos Google GenAI disponibles. |

### 8.5 Pagos y Suscripción Flow Sandbox (`backend/app/pagos/routes.py`)

| Método | Ruta | Auth JWT | CSRF | Rate Limit | Rol Permitido / Descripción |
| :---: | :--- | :---: | :---: | :---: | :--- |
| `GET` | `/api/planes` | No | No | — | Público. Lista planes activos (`pase-aventurero-30d`, \$1.490 CLP / 30 días). |
| `POST` | `/api/pagos/flow/iniciar` | Sí | **Sí** | `15 / hora` (Usuario) | Usuario autenticado. Crea orden `AH-...`, firma HMAC-SHA256 e inicia checkout en Flow Sandbox (`201`). |
| `POST` | `/api/pagos/flow/confirmacion` | No* | No* | `120 / min` (IP) | Webhook servidor-a-servidor de Flow (*verificado contra `payment/getStatus` firmado*). Responde `200` en $<15\text{ s}$. |
| `POST`, `GET` | `/api/pagos/flow/retorno` | No* | No* | `60 / min` (IP) | Callback navegador desde Flow. Verifica estado y redirige `303 See Other` hacia `FRONTEND_PUBLIC_URL`. |
| `GET` | `/api/ordenes/<orden_comercio>` | Sí | No | — | **Exclusivo propietario (`usuario_id`)** de la orden (`403` a terceros). Consulta detalle y reconcilia si aplica. |

---

## 9. Pruebas Automatizadas, CI/CD y Validación QA

### 9.1 Ejecución Local de Pruebas y Comprobaciones

1. **Verificación de sintaxis Python y suite unitaria de Seguridad + Pagos Flow (`tests/`):**
   ```bash
   python -m py_compile app.py
   python -m unittest discover -s tests -v
   ```
   - `tests/test_security.py`: Valida rechazo de `SECRET_KEY` débil, exigencia de HTTPS en producción, cookie `HttpOnly` + bloqueo `403` sin `X-CSRF-Token`, cabeceras de seguridad, validación binaria PNG, prevención de *path traversal* y ocultamiento de detalles en errores `500`.
   - `tests/test_flow_pagos.py`: Valida firma/verificación `HMAC-SHA256`, lista blanca estricta de `sandbox.flow.cl` / IPs globales en producción, creación de orden, webhook idempotente ante duplicados, acumulación exacta de +30 días, rechazo de montos/monedas alterados, protección anti-IDOR entre usuarios y recuperación automática tras timeout (`confirmacion_timeout` → `reconciliacion`).

   *(Si no tienes las dependencias instaladas en el Python anfitrión, puedes verificar la sintaxis directamente y correr linter/build en `frontend/`, o ejecutar Python en un `.venv` con `pip install -r requirements.txt`).*

2. **Linter y compilación de producción del Frontend (`frontend/`):**
   ```bash
   cd frontend
   npm run lint
   npm run build
   ```

### 9.2 Pipeline de Integración Continua (`.github/workflows/ci.yml`)

Cada `push` o `pull_request` hacia las ramas `develop` y `main` dispara automáticamente tres *jobs* sobre `ubuntu-latest`:
1. **`commit-conventions`** *(en Pull Requests)*: Ejecuta `.github/scripts/check-conventional-commits.mjs` con Node.js `20` para exigir formato **Conventional Commits** tanto en el título del PR como en sus commits.
2. **`backend-check`**: Configura **Python `3.12`**, instala `requirements.txt`, compila `python -m py_compile app.py` y ejecuta `python -m unittest discover -s tests`.
3. **`frontend-check`**: Configura **Node.js `20`**, instala dependencias limpias con `npm ci`, valida estilo con `npm run lint` (ESLint 9) y verifica compilación productiva con `npm run build` (Vite 7).

---

## 10. Estado Transparente del Proyecto (Implementado vs. Pendiente / Brechas Conocidas)

Siguiendo la auditoría normativa aprobada por el Product Owner (`docs/po/alcance_requisitos_aceptacion.md`, Opción A de alcance `v1.0`), la siguiente matriz refleja con total transparencia qué está operativo hoy en código frente a las brechas menores en cierre para `v1.0` y los evolutivos diferidos a `v1.1`:

### 10.1 Funcionalidades Implementadas y Verificadas (`as-built`)

| Módulo | Capacidad Operativa Hoy en `main` / `develop` | Estado |
| :--- | :--- | :---: |
| **Autenticación y Hardening** | Registro, login con JWT `HS256` en cookie `HttpOnly` (30 min), rehidratación `/api/csrf`, doble verificación `X-CSRF-Token`, cabeceras HTTP de seguridad, `@rate_limit` con TTL y contenedores Docker sin privilegios (`read_only: true`). | **Implementado y Verificado** |
| **Campañas y Muro Anti-Spoilers** | Creación de campañas con código único de 8 caracteres (`preparar-indices`), unión por código (`$addToSet`), ocultamiento de `codigo_invitacion` para jugadores, cola `Pendiente`/`Aprobado`/`Rechazado` y entrega privada de PNG en `/api/assets/<id>/file` con anti-*path traversal*. | **Implementado y Verificado** |
| **IA Lab y Galería Personal** | Generación de NPC JSON con Groq (`openai/gpt-oss-20b`), síntesis y normalización PNG (`Pillow`) con Hugging Face (`FLUX.1-schnell`) + respaldo gratuito `Pollinations-Flux`, log en `logs_generacion`, filtrado en `Gallery.jsx` y borrado persistente (*hard delete* en MongoDB + disco). | **Implementado y Verificado** |
| **Suscripción Flow Sandbox (Backend + UI Checkout)** | Backend completo (`catalog`, `flow_client`, webhook `<15s`, idempotencia `ordenes_aplicadas`, índice parcial `flow_token_unique_partial`, reconciliación automática) **más componente frontend `Checkout.jsx` integrado en `App.jsx`** (selección de plan, email, validación de `https://sandbox.flow.cl` y visualización de retorno `?pago_orden` / `?pago_error`). | **Implementado y Verificado** |

### 10.2 Brechas Menores en Cierre para `v1.0` y Evidencias QA Restantes

| ID Brecha | Descripción Técnica Real en Código Actual | Impacto / Acción de Cierre `v1.0` |
| :---: | :--- | :--- |
| **`GAP-01`** *(parcial)* | `Checkout.jsx` ya resolvió el flujo de compra y retorno de Flow en UI, pero aún no existe una vista independiente de **Perfil de Usuario** fuera del checkout para consultar/editar correo (`PUT /api/perfil/email`) cuando no se está iniciando una compra. | Cierre menor de UI de perfil. |
| **`GAP-02`** | **Enforcement de suscripción activa:** Aunque `usuarios.suscripcion_activa_hasta` y `es_suscriptor_activo` se calculan y persisten, `/api/ia/npc-rapido` y `/api/ia/generar-imagen` aún aplican la misma cuota por hora sin diferenciar cuenta gratuita vs. suscriptor activo. | Aplicar verificación de `es_suscriptor_activo` / cuotas en `/api/ia/*`. |
| **`GAP-03`** | **Insignia visual de rol en tablero:** `GET /api/campanas` retorna `"rol": "DM" \| "Jugador"`, mientras `CampaignCard.jsx` evalúa `campaign.mi_rol === 'DM'`, mostrando etiqueta `JUGADOR` en la tarjeta del tablero (el código de invitación sí se muestra/oculta bien). | Ajustar propiedad a `campaign.rol` en `CampaignCard.jsx`. |
| **`GAP-04`** | **Ruta legada duplicada `/api/perfil`:** `app.py` (línea 260) conserva una función `@app.route('/api/perfil')` ensombrecida por `auth_bp` (`backend/app/auth/routes.py`). | Retirar la definición muerta en `app.py`. |
| **`GAP-05`** | **Bind mount hacia Foundry parametrizado:** `compose.yaml` monta `${FOUNDRY_DATA_HOST_PATH:-./var/foundry}:/data/foundry`; para operar con Foundry VTT define `FOUNDRY_DATA_HOST_PATH` como una subcarpeta de `Data` visible por el proceso Foundry. Los nombres UUID siguen dificultando ubicarlos a mano en el explorador de Foundry. | Falta evidencia E2E con una instancia real de Foundry VTT. |
| **`GAP-06`** | **Respaldo manual offline en UI:** Los endpoints `POST /api/assets` y `POST /api/assets/guardar-imagen` aceptan carga directa sin IA, pero `IALab.jsx` solo habilita guardar tras invocar primero a Groq. | Agregar formulario manual de NPC / subida local de PNG para operación 100% sin Internet. |
| **`GAP-07`** | **Auto-aprobación y purga por el DM:** Los recursos subidos por el propio DM a su campaña nacen como `"Pendiente"`, y `DELETE /api/assets/<id>` solo autoriza al creador `usuario_id` (el DM aún no puede purgar un aporte rechazado de otro jugador). | Permitir auto-aprobación al DM creador y purga/desvinculación en su campaña. |
| **`GAP-08`** | **Restricción de `/api/ia/diagnostico` y rol Admin:** `GET /api/ia/diagnostico` exige `@token_required` pero no restringe aún a un `rol_sistema == "admin"`, ni existe colección global de `reportes`. | Incorporar control RBAC de administrador sobre diagnóstico y moderación global. |
| **`GAP-09`..`11`** | Auditoría en `logs_generacion` pendiente en `npc-rapido` + fecha UTC en `POST /api/assets` (`GAP-09`); índices secundarios en `campanas`/`assets` (`GAP-10`); textura externa `transparenttextures.com` en `Gallery.jsx` para modo LAN puro (`GAP-11`). | Ajustes puntuales de observabilidad, índices secundarios y recurso CSS local. |
| **`GAP-13` (QA E2E)** | La suite unitaria cubre seguridad y Flow al 100%, restando consolidar evidencias E2E de cierre (flujo de cancelación manual en portal Flow Sandbox, lectura en vivo desde Foundry VTT `:30000` y medición formal de latencia LAN $<150\text{ ms}$ con 5 usuarios). | Ejecución del protocolo UAT / QA en entorno integrado. |

### 10.3 Evolutivos Planificados para `v1.1` (Diferidos por Alcance PO)

- **`GAP-14`:** Edición/eliminación de campañas, rotación de código de invitación, expulsión/salida voluntaria de jugadores y revocación anticipada de JWT en servidor.
- **`GAP-15`:** Completar la extracción modular de las rutas de `campanas`, `assets` e `ia` desde `app.py` hacia paquetes bajo `backend/app/` y estructura `frontend/src/features/<dominio>/`.
- **`GAP-16` (`RF-09`):** Directorio público de exploración de campañas abiertas (*matchmaking*) y bandeja de postulaciones con cupos máximos (formalmente diferido a `v1.1` bajo Opción A del PO).

---

## 11. Solución de Problemas Frecuentes (Troubleshooting)

1. **`adventurers-hub-backend-1` queda `unhealthy` (o reiniciando) y bloquea `frontend`:**
   - **Diagnóstico:** Ejecuta `docker logs adventurers-hub-backend-1`.
   - **Causa más común 1 (`SECRET_KEY`):** `RuntimeError: SECRET_KEY debe configurarse con al menos 32 bytes aleatorios.` Ocurre cuando `SECRET_KEY` está vacía, tiene menos de 32 caracteres o se definió por error como `JWT_SECRET`. Genera una clave con `python -c "import secrets; print(secrets.token_urlsafe(48))"`, colócala en `SECRET_KEY=` dentro de `.env` y ejecuta `docker compose up -d`.
   - **Causa más común 2 (Credenciales Mongo cambiadas sobre volumen previo):** El script `docker/mongo/init-app-user.sh` solo corre cuando el volumen `mongo_data` se crea por primera vez. Si cambiaste `MONGO_ROOT_*` o `MONGO_APP_*` después del primer arranque, restaura los valores originales en `.env` (o, solo si no necesitas conservar datos locales, recrea el volumen con `docker compose down -v && docker compose up -d`).

2. **`ERR_CONNECTION_REFUSED` en `http://localhost:5000/api/pagos/flow/retorno` (o `:5173`) al volver de Flow Sandbox:**
   - **Causa:** En Docker Compose el puerto `5000` es interno y no está publicado en el host; toda la plataforma vive en `http://localhost:8080`. Si tu `.env` heredó URLs con `:5000` o `:5173`, Flow redirige al puerto equivocado.
   - **Solución:** En tu `.env` local actualiza:
     ```dotenv
     FLOW_RETURN_URL=http://localhost:8080/api/pagos/flow/retorno
     FRONTEND_PUBLIC_URL=http://localhost:8080
     ```
     Luego recrea el contenedor con `docker compose up -d backend` e **inicia una nueva orden de pago** (las órdenes creadas antes ya tenían firmada la URL antigua en Flow).

3. **Error `503` o `502` en IA Lab (`npc-rapido` / `generar-imagen`) o en Checkout Flow:**
   - **`503 Service Unavailable`:** Es la degradación controlada esperada cuando faltan `GROQ_API_KEY`, `HUGGINGFACE_API_KEY` o `FLOW_API_KEY`/`FLOW_SECRET_KEY` en `.env`. Agrégalas en `.env` y ejecuta **`docker compose up -d backend`** (recuerda que `docker compose restart` **no** recarga variables nuevas de `.env`).
   - **`502 Bad Gateway`:** El proveedor externo rechazó la llave, agotó cuota o no hay conexión a Internet desde el contenedor. El resto del Hub (campañas, galería, moderación) sigue operando normalmente.

4. **Problemas en Windows con WSL 2 o `docker-credential-desktop`:**
   - Si al ejecutar `docker compose up -d --build` ves `docker: term not recognized` o `exec: "docker-credential-desktop": executable file not found in %PATH%`, abre **Docker Desktop**, verifica en *Settings → General* que **Use the WSL 2 based engine** esté activo y reinicia tu terminal (PowerShell / VS Code) para refrescar la variable `PATH` de usuario (`%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin`).

---

## 12. Equipo y Roles Scrum

| Integrante | Rol en el Equipo Scrum | Responsabilidades Principales |
| :--- | :--- | :--- |
| **Kevin Chacón** | **Product Owner (PO)** | Visión del producto, priorización de backlog (MoSCoW), definición normativa de alcance/criterios de aceptación, reglas comerciales Flow Sandbox y UX/UI. |
| **Arturo Palomera** | **Scrum Master (SM)** | Facilitación metodológica Scrum, gestión de impedimentos, orquestación Docker Compose, infraestructura segura y CI/CD. |
| **David Bravo** | **Desarrollador Full-Stack & QA** | Integración Frontend/Backend, controles de seguridad aplicativa (JWT/CSRF/Anti-IDOR), suite automatizada (`tests/`) y aseguramiento de calidad. |
| **Luciano Rojas** | **Desarrollador Backend / Datos** | Modelado híbrido NoSQL en MongoDB, indexación (`preparar-indices`, índices parciales/TTL), lógica de campañas, moderación y persistencia de recursos. |
