# Definición de Flujo de Negocio y Criterios de Pago con Flow — The Adventurer's Hub

| Metadato del Entregable | Detalle |
| :--- | :--- |
| **Proyecto** | The Adventurer's Hub |
| **Tarjeta Asociada** | `[P1]` Definir flujo de negocio y criterios de pago con Flow |
| **Product Owner (PO)** | Kevin Chacón |
| **Rama Base Verificada** | `origin/develop` (`backend/app/pagos/`, `backend/app/config.py`, `backend/app/auth/`) |
| **Entorno Autorizado** | **Exclusivamente `FLOW_ENV=sandbox` (`https://sandbox.flow.cl/api`)** |
| **Fecha de Aprobación** | 02 de diciembre de 2026 |
| **Estado del Documento** | **APROBADO** por Product Owner — Kevin Chacón (02/12/2026) |

---

## 1. Alcance del Hito — Exclusivo para Flow Sandbox

> [!IMPORTANT]
> **Alcance Normativo Estricto (Solo Sandbox):** El presente documento y el hito de desarrollo asociado autorizan **única y exclusivamente** la integración, ejecución y validación funcional contra el ambiente de pruebas **Flow Sandbox (`FLOW_ENV=sandbox`, dominio oficial `sandbox.flow.cl`)**. Quedan **estrictamente prohibidos los cobros reales en producción (`FLOW_ENV=production` / `www.flow.cl`)**, el procesamiento de dinero real y la habilitación comercial pública hasta contar con una auditoría de infraestructura, revisión legal/tributaria y autorización formal posterior e independiente del Product Owner.

### Reglas de Salvaguarda del Entorno Sandbox

1. **Configuración por defecto y lista blanca de dominios:** El backend carga por defecto `FLOW_ENV=sandbox` y valida mediante `validate_official_flow_url` y `validate_flow_payment_url` (`backend/app/config.py` y `backend/app/integrations/flow_client.py`) que tanto `FLOW_API_URL` (`https://sandbox.flow.cl/api`) como toda URL de redirección devuelta por la pasarela utilicen esquema **`https://`**, puerto estándar (`443`) y pertenezcan exactamente al host oficial `sandbox.flow.cl`.
2. **Prohibición de almacenamiento de medios de pago:** Ni el frontend ni el backend de **The Adventurer's Hub** capturan, procesan ni almacenan números de tarjeta, códigos CVV ni credenciales bancarias. El usuario introduce los medios de pago de prueba exclusivamente en el portal alojado por Flow Sandbox.
3. **Separación de credenciales:** Las variables `FLOW_API_KEY` y `FLOW_SECRET_KEY` corresponden exclusivamente a llaves del entorno Sandbox cargadas desde variables de entorno fuera del control de versiones (`.env` excluido por `.gitignore`), empleadas únicamente en el servidor para firmar y verificar parámetros con `HMAC-SHA256`.

---

## 2. Catálogo de Producto, Precio, Moneda y Habilitación de Acceso

### 2.1 Especificación del Producto Único

| Atributo Comercial / Técnico | Valor Normativo en `backend/app/pagos/catalog.py` | Regla de Negocio Aplicable |
| :--- | :--- | :--- |
| **Nombre Comercial** | **Pase Aventurero Total** *(etiqueta completa en catálogo: `"Pase Aventurero Total (30 días - Acceso Completo)"`)* | Producto digital único comercializado en este hito. |
| **Identificador (`id` / `sku`)** | `pase-aventurero-30d` | Si `POST /api/pagos/flow/iniciar` omite `plan_id`, se selecciona por defecto `pase-aventurero-30d`; cualquier otro identificador es rechazado con HTTP `400`. |
| **Precio Único (`monto`)** | **\$1.490 CLP** (`1490`) | Monto entero fijo en Pesos Chilenos, sin decimales. El servidor ignora cualquier campo `monto` enviado desde el navegador y toma exclusivamente el valor del catálogo interno. |
| **Moneda (`moneda`)** | `CLP` (Peso Chileno) | Validada de extremo a extremo al crear la orden en Flow y al verificar `payment/getStatus`. |
| **Vigencia (`duracion_dias`)** | **30 días corridos exactos** (`timedelta(days=30)`) | Pago manual unitario prepago. **No existe renovación automática ni cargos recurrentes.** |
| **Requisito del Pagador** | Correo electrónico válido (`usuarios.email`) | Formato normalizado en minúsculas (5 a 254 caracteres, índice único `sparse`). Debe estar registrado en el perfil o enviarse en el inicio del checkout. |
| **Alcance del Beneficio** | Acceso completo / cuota ampliada en **IA Lab** | Las funciones base de campañas, unión por código, galería y sincronización con Foundry VTT se mantienen gratuitas para toda cuenta registrada. |

### 2.2 Flujo de Negocio End-to-End y Regla de Habilitación de Acceso

```mermaid
sequenceDiagram
  autonumber
  actor U as Usuario Autenticado
  participant UI as Frontend React
  participant API as Backend Flask (pagos / auth)
  participant DB as MongoDB (usuarios, ordenes, transacciones_pago)
  participant FLOW as Flow Sandbox (sandbox.flow.cl)

  U->>UI: Selecciona comprar "Pase Aventurero Total" ($1.490 CLP)
  UI->>API: POST /api/pagos/flow/iniciar {plan_id, email?} + Cookie JWT + X-CSRF-Token
  API->>DB: Crea orden única AH-YYYYMMDDHHMMSS-HEX8 (estado="pendiente", activacion_estado="pendiente")
  API->>FLOW: POST /api/payment/create (parámetros firmados HMAC-SHA256, amount=1490, currency=CLP)
  FLOW-->>API: 200 OK {url, token, flowOrder} (validando host https://sandbox.flow.cl)
  API->>DB: Guarda flow_token, flow_orden y evento "creacion" en transacciones_pago
  API-->>UI: 201 Created {orden_comercio, url_pago}
  UI->>FLOW: Redirige navegador a url_pago (?token=...)

  Note over U,FLOW: El usuario completa o cancela el pago de prueba en Flow Sandbox

  FLOW->>API: Webhook POST /api/pagos/flow/confirmacion (form: token)
  API->>DB: Persiste recepción duradera (ultimo_token_flow, requiere_reconciliacion=True)
  API->>FLOW: Consulta servidor-a-servidor GET /api/payment/getStatus?apiKey=...&token=...&s=...
  FLOW-->>API: 200 OK {commerceOrder, status: 2, amount: 1490, currency: "CLP", flowOrder}
  API->>DB: Transición atómica pendiente -> en_proceso -> aplicada (+30 días en usuarios.suscripcion_activa_hasta)
  API-->>FLOW: 200 OK {ok: true, estado: "pagada"} (siempre < 15 s)

  FLOW->>API: Redirección navegador POST/GET /api/pagos/flow/retorno (token)
  API->>FLOW: Verifica estado servidor-a-servidor (idempotente si webhook ya aplicó)
  API-->>UI: 303 See Other -> FRONTEND_PUBLIC_URL/?pago_orden=AH-...&estado=pagada
  UI->>API: GET /api/ordenes/{orden_comercio} (o GET /api/perfil/suscripcion)
  API-->>UI: 200 OK {estado: "pagada", es_suscriptor_activo: true, suscripcion_activa_hasta}
```

### 2.3 Regla de Oro de Habilitación (Autoridad Servidor-a-Servidor)

1. **Prohibición absoluta de activación por simple retorno del navegador:** La redirección del usuario hacia el frontend (`/?pago_orden=...&estado=pagada`) o la mera llegada de una petición HTTP del navegador a `/api/pagos/flow/retorno` **nunca constituye prueba de pago ni habilita por sí sola la suscripción**. Los parámetros de la barra de direcciones del navegador son meramente informativos para enrutar la vista de comprobante; la UI siempre debe confirmar el estado real consultando al backend autenticado (`GET /api/ordenes/<orden_comercio>` o `GET /api/perfil/suscripcion`).
2. **Verificación servidor-a-servidor obligatoria:** El backend acredita los 30 días en `usuarios.suscripcion_activa_hasta` **única y exclusivamente** cuando él mismo consulta de servidor a servidor el endpoint oficial `GET https://sandbox.flow.cl/api/payment/getStatus` (firmado con `FLOW_SECRET_KEY`) a partir del `token` notificado en `POST /api/pagos/flow/confirmacion` (o verificado idénticamente desde servidor en `/retorno` / reconciliación) y comprueba simultáneamente las cuatro invariantes de integridad:
   - `commerceOrder` coincide exactamente con `orden.orden_comercio`.
   - `amount` redondeado a entero es exactamente `1490`.
   - `currency` es exactamente `"CLP"`.
   - `status` devuelto por Flow es exactamente `2` (`pagada`).
3. **Regla de acumulación de vigencia (`calcular_nueva_vigencia`):**
   - **Cuenta sin suscripción previa o con suscripción vencida (`suscripcion_activa_hasta <= fecha_pago`):** Se otorgan 30 días exactos contados desde `fecha_pago` (`fecha_pago + 30 días`).
   - **Renovación anticipada con suscripción aún vigente (`suscripcion_activa_hasta > fecha_pago`):** Se suman 30 días exactos sobre la fecha de término vigente (`suscripcion_activa_hasta + 30 días`), respetando íntegramente el saldo de días remanentes del usuario.

---

## 3. Estados de Orden y Mensajes Visibles al Usuario en UI

### 3.1 Matriz de Estados de Orden (`ordenes.estado` / `activacion_estado`)

| Estado Técnico en Sistema | Código Flow (`flow_status`) | Significado en el Dominio de Pagos | ¿Habilita Acceso Nuevo? | Mensaje Exacto Visible al Usuario en UI y Comprobante | Acción Permitida en UI |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **`pendiente`**<br>*(con `activacion_estado = "pendiente"`)* | `1` | La orden fue creada y registrada con Flow Sandbox, pero el pago aún no ha sido completado ni confirmado por la pasarela. | **No** | *«Tu orden está pendiente de pago. Completa la transacción en Flow o actualiza el estado en unos segundos si ya realizaste el pago.»* | Botón **«Actualizar estado»** (`GET /api/ordenes/<id>`) o **«Iniciar nuevo intento de pago»**. |
| **`en_proceso`** / **`en_reconciliacion`**<br>*(con `activacion_estado = "en_proceso"` o `requiere_reconciliacion = true`)* | `2` *(en aplicación)* o `null` *(timeout transitorio)* | Se recibió la notificación de Flow y el servidor está verificando o acreditando de forma segura los 30 días del pase. | **No** *(hasta completar transición a `pagada`)* | *«Estamos verificando y activando tu Pase Aventurero Total con Flow. Este proceso tarda solo unos instantes; tu pago está resguardado.»* | Indicador de carga / botón **«Volver a comprobar estado»** (ejecuta reconciliación automática). |
| **`pagada`**<br>*(con `activacion_estado = "aplicada"` y `suscripcion_aplicada = true`)* | `2` | Flow confirmó el cobro íntegro de \$1.490 CLP y el sistema acreditó exitosamente los 30 días en la cuenta del usuario. | **Sí** *(+30 días acreditados)* | *«¡Pago confirmado! Tu Pase Aventurero Total está activo hasta el `<DD/MM/AAAA HH:MM>`. Ya puedes utilizar los beneficios completos del Laboratorio de IA.»* | Botón primario **«Ir al Laboratorio de IA»** y resumen de orden (`orden_comercio` / `flow_orden`). |
| **`rechazada`** | `3` | La transacción fue rechazada por el medio de pago de prueba o por las validaciones de Flow Sandbox; no se realizó cobro. | **No** | *«El pago fue rechazado por el medio de pago seleccionado y no se realizó ningún cargo. Puedes intentarlo nuevamente generando una nueva orden.»* | Botón **«Intentar nuevamente»** (genera un nuevo `orden_comercio`). |
| **`anulada`**<br>*(incluye cancelación del usuario o expiración en Flow)* | `4` | La orden fue anulada, cancelada voluntariamente en la pasarela o expiró su ventana de pago en Flow sin concretar el cobro. | **No** | *«La orden de pago fue anulada o expiró antes de completarse. No se realizó ningún cargo a tu cuenta. Si deseas activar tu pase, inicia una nueva compra.»* | Botón **«Volver a intentar compra»** (genera un nuevo `orden_comercio`). |
| **`fallida`**<br>*(estado técnico interno pre-redirección)* | N/A *(error al invocar `payment/create`)* | No fue posible abrir la sesión de pago con Flow al iniciar la compra (error de red o configuración Sandbox); el usuario no llegó a la pasarela. | **No** | *«No pudimos conectar con la pasarela Flow Sandbox en este momento. No se generó ningún cobro; por favor intenta nuevamente más tarde.»* | Botón **«Reintentar»** en pantalla de planes. |

### 3.2 Mensajes Exactos ante Códigos de Error de Retorno (`?pago_error=...`)

Cuando `/api/pagos/flow/retorno` redirige al navegador (`303 See Other`) sin poder asociar una orden válida, el frontend debe presentar los siguientes mensajes exactos según el parámetro `pago_error`:

| Valor de `pago_error` | Causa Técnica en `/api/pagos/flow/retorno` | Mensaje Exacto Visible al Usuario en UI |
| :--- | :--- | :--- |
| `token_invalido` | Retorno invocado sin `token` o con longitud fuera de `1..256` caracteres. | *«No recibimos un identificador válido desde la pasarela de pagos. Revisa el estado de tu suscripción en tu perfil.»* |
| `verificacion_pendiente` | Indisponibilidad temporal de Flow durante el retorno sin orden previa localizada por token. | *«La confirmación con Flow sigue en verificación. Consulta tu perfil en unos segundos para ver el estado actualizado de tu pase.»* |
| `orden_no_encontrada` | El token retornado no corresponde a ninguna orden registrada en el sistema. | *«No encontramos una orden de compra asociada a esta transacción.»* |
| `error_retorno` | Error inesperado controlado durante el procesamiento del retorno. | *«Ocurrió un inconveniente al mostrar el resumen de retorno. Si completaste el pago, tu suscripción se actualizará automáticamente al consultar tu perfil.»* |

> [!NOTE]
> Si un usuario ya contaba con una suscripción vigente antes de una orden `pendiente`, `rechazada`, `anulada` o `fallida`, **conserva intacta su vigencia previa**; ninguno de estos estados revoca ni descuenta días adquiridos en órdenes anteriores.

---

## 4. Política de Reembolsos, Orden Única, Pagos Duplicados y Pagos Tardíos

### 4.1 Política de Reembolsos y Devoluciones

- **Exclusión del alcance técnico automatizado:** Los reembolsos, anulaciones post-pago y contracargos automatizados (`refunds`) quedan **explícitamente fuera del alcance técnico** de este hito.
- **Fundamento de negocio:**
  1. En este hito el sistema opera exclusivamente en **Flow Sandbox (`FLOW_ENV=sandbox`)**, donde todas las transacciones son simuladas y no existe transferencia de dinero real.
  2. El producto **Pase Aventurero Total** es de consumo digital inmediato por periodo fijo de 30 días sin renovación automática.
  3. Cualquier ajuste excepcional sobre cuentas de prueba (o eventuales incidencias administrativas en etapas futuras) se gestiona de forma manual/administrativa fuera del flujo automatizado de la aplicación.

### 4.2 Regla de Orden Única, Prevención de Doble Cobro e Idempotencia

1. **Identificador único por cada intención de pago (`orden_comercio`):**
   - Cada llamada válida a `POST /api/pagos/flow/iniciar` genera una nueva orden independiente con formato estricto `AH-YYYYMMDDHHMMSS-HEX8` (patrón `^AH-\d{14}-[A-F0-9]{8}$`), respaldada por índice único en `ordenes.orden_comercio` e índice único parcial en `ordenes.flow_token` (`partialFilterExpression: {"flow_token": {"$type": "string"}}`), retirando al iniciar el índice `sparse` heredado cuando exista.
   - Nunca se reutiliza un `orden_comercio` rechazado, anulado o fallido para un nuevo cobro; un reintento del usuario crea una nueva orden trazable de forma independiente.
2. **Idempotencia estricta ante webhooks repetidos o colisión con `/retorno`:**
   - Flow puede reenviar `POST /api/pagos/flow/confirmacion` múltiples veces o dispararlo en el mismo instante en que el navegador del usuario llega a `/api/pagos/flow/retorno`.
   - El backend gobierna la acreditación mediante una máquina de estados atómica en MongoDB (`pendiente` → `en_proceso` con bloqueo temporal de `60 s` → `aplicada`):
     - Antes de modificar `usuarios`, la orden fija de manera determinista `vigencia_otorgada_hasta` y `vigencia_base_previa` (`fijar_vigencia_objetivo_en_orden`).
     - Al actualizar `usuarios`, `aplicar_vigencia_idempotente_usuario` verifica que `orden_id` no exista en `usuarios.ordenes_aplicadas` y registra el `orden_id` mediante `$addToSet`.
     - Si llega una segunda notificación concurrente o posterior para la misma orden, el webhook responde siempre **HTTP `200 OK`** (`idempotente: true`, jamás `409 Conflict` ni `500`) y **garantiza que los 30 días se sumen exactamente una sola vez por orden pagada**.
3. **Auditoría inmutable:** Cada evento (`creacion`, `confirmacion`, `confirmacion_timeout`, `retorno`, `reconciliacion`) queda registrado en la colección `transacciones_pago` indicando `estado_flow`, `estado_orden` y la marca `idempotente`.

### 4.3 Manejo de Pagos Tardíos, Cierre de Navegador y Timeouts Transitorios

1. **Cierre anticipado del navegador (Pago tardío asíncrono):**
   - Si el usuario paga en Flow Sandbox pero cierra la pestaña o pierde conexión antes de regresar a `FLOW_RETURN_URL`, la notificación servidor-a-servidor de Flow a `POST /api/pagos/flow/confirmacion` acredita igualmente los 30 días en segundo plano sin depender de la sesión activa del navegador.
2. **Cota de tiempo bajo el SLA de Flow (`< 15 segundos`) y persistencia previa:**
   - Flow exige que el comercio responda al webhook `urlConfirmation` en menos de **15 segundos**. Por ello, `FlowClient` acota estrictamente el timeout HTTP total a un máximo de **`10.0 segundos`** (`DEFAULT_FLOW_HTTP_TIMEOUT_SECONDS = 8.0s`).
   - En cuanto llega un `token` al webhook, el sistema ejecuta **primero** `persistir_recepcion_confirmacion` (`ultimo_token_flow`, `confirmacion_recibida_en`, `requiere_reconciliacion = True`) antes de consultar a Flow.
3. **Recuperación automática sin pérdida de pago (`reconciliar_ordenes_pendientes`):**
   - Si `payment/getStatus` sufre un timeout de red durante el webhook, el servidor registra `confirmacion_timeout`, mantiene `requiere_reconciliacion = True` y responde **HTTP `200 OK`** (`estado: "en_reconciliacion"`).
   - Asimismo, si un proceso se interrumpió mientras tenía una orden en `activacion_estado = "en_proceso"`, el bloqueo vence a los `60 segundos` (`ACTIVACION_LOCK_TTL_SECONDS`).
   - En cuanto el usuario consulta `GET /api/perfil`, `GET /api/perfil/suscripcion`, `GET /api/ordenes/<orden_comercio>` o inicia una nueva compra, `reconciliar_ordenes_pendientes` retoma automáticamente la orden pendiente, verifica `payment/getStatus` en Flow (o cierra localmente si `flow_status == 2` ya estaba verificado) y acredita los 30 días exactos sin intervención manual.

---

## 5. Criterios de Aceptación Verificables (Gherkin) y Aprobación Formal del PO

### 5.1 Escenarios de Aceptación (Gherkin)

#### Escenario 1: Cobro exitoso en Flow Sandbox confirmado servidor-a-servidor
```gherkin
Característica: Activación autoritativa del Pase Aventurero Total en Flow Sandbox

  Escenario: Usuario sin suscripción activa completa el pago en Flow Sandbox
    Dado un usuario autenticado con email "aventurero@gremio.cl" y sin suscripción vigente
    Y que el servidor opera exclusivamente con FLOW_ENV="sandbox" ("https://sandbox.flow.cl/api")
    Cuando inicia la compra en "POST /api/pagos/flow/iniciar" para el plan "pase-aventurero-30d"
    Entonces se crea una orden única "AH-..." en estado "pendiente" por monto 1490 y moneda "CLP"
    Y cuando Flow envía el webhook "POST /api/pagos/flow/confirmacion" con el token de la orden
    Y la consulta servidor-a-servidor "GET /payment/getStatus" confirma status 2, monto 1490 y moneda "CLP"
    Entonces el backend responde HTTP 200 en menos de 15 segundos, marca la orden como "pagada" ("activacion_estado" = "aplicada")
    Y acredita exactamente 30 días corridos en "usuarios.suscripcion_activa_hasta" ("es_suscriptor_activo" = true).
```

#### Escenario 2: Renovación anticipada acumula 30 días sin perder vigencia restante
```gherkin
  Escenario: Suscriptor con 10 días restantes adquiere un nuevo Pase Aventurero Total
    Dado un usuario autenticado cuya "suscripcion_activa_hasta" vence en 10 días más
    Cuando completa y Flow confirma servidor-a-servidor (status 2) una nueva orden por $1.490 CLP
    Entonces la nueva "suscripcion_activa_hasta" queda fijada exactamente en 40 días desde la fecha actual (vigencia previa + 30 días).
```

#### Escenario 3: Prohibición de activación sin confirmación servidor-a-servidor de Flow
```gherkin
  Escenario: Manipulación de URL de retorno o falta de confirmación en servidor no habilita acceso
    Dado una orden creada en estado "pendiente" para la cual Flow informa status 1 ("pendiente") en "payment/getStatus"
    Cuando el usuario navega manualmente a "/?pago_orden=AH-...&estado=pagada" o invoca "/api/pagos/flow/retorno"
    Entonces el backend mantiene la orden en estado "pendiente" con "suscripcion_aplicada" = false
    Y "GET /api/ordenes/{orden_comercio}" informa "es_suscriptor_activo" = false mostrando el mensaje de orden pendiente.
```

#### Escenario 4: Pago rechazado o anulado/cancelado en Flow Sandbox
```gherkin
  Escenario: Flow informa transacción rechazada (status 3) o anulada/expirada (status 4)
    Dado una orden en estado "pendiente"
    Cuando Flow notifica el token y "payment/getStatus" retorna status 3 ("rechazada") o status 4 ("anulada")
    Entonces la orden pasa al estado "rechazada" o "anulada" respectivamente con "requiere_reconciliacion" = false
    Y no se modifica "usuarios.suscripcion_activa_hasta" ni se habilita acceso nuevo
    Y la interfaz muestra el mensaje normativo correspondiente permitiendo iniciar una nueva orden independiente.
```

#### Escenario 5: Idempotencia estricta ante webhooks duplicados y retorno concurrente
```gherkin
  Escenario: Flow reenvía el webhook de confirmación y el usuario retorna simultáneamente
    Dado una orden cuyo pago de $1.490 CLP fue aprobado en Flow Sandbox (status 2)
    Cuando "POST /api/pagos/flow/confirmacion" se recibe dos o más veces con el mismo token y coincide con "/api/pagos/flow/retorno"
    Entonces todas las invocaciones al webhook responden HTTP 200 OK ("idempotente" = true en las posteriores) y el retorno responde HTTP 303
    Y los 30 días de vigencia se acreditan una única vez en "usuarios.suscripcion_activa_hasta" registrando la orden en "ordenes_aplicadas".
```

#### Escenario 6: Pago tardío o timeout transitorio recuperado por reconciliación automática
```gherkin
  Escenario: Timeout de red durante el webhook inicial y posterior consulta del usuario
    Dado una orden iniciada cuyo cobro fue aprobado en Flow Sandbox pero "payment/getStatus" excede el timeout (< 10 s) durante el webhook
    Cuando "POST /api/pagos/flow/confirmacion" procesa la notificación
    Entonces persiste el token con "requiere_reconciliacion" = true, registra "confirmacion_timeout" y responde HTTP 200 OK ("estado": "en_reconciliacion")
    Y cuando el usuario consulta posteriormente "GET /api/perfil/suscripcion" o "GET /api/ordenes/{orden_comercio}" con Flow disponible
    Entonces el servicio reconcilia automáticamente la orden, acredita los 30 días una sola vez y actualiza el estado a "pagada".
```

---

### 5.2 Acta de Aprobación Formal del Product Owner

Con fecha **02 de diciembre de 2026**, el Product Owner del proyecto **The Adventurer's Hub** aprueba formalmente la totalidad de las definiciones comerciales, operativas y de aceptación de la tarjeta **`[P1] Definir flujo de negocio y criterios de pago con Flow`**, dando por cumplida al 100% su lista de verificación y **destrabando oficialmente la ejecución e integración de las tarjetas `02` a `05`**:

- [x] **1. Alcance exclusivo Flow Sandbox (`APROBADO`):** Integración acotada estrictamente a `FLOW_ENV=sandbox` (`sandbox.flow.cl`), sin cobros reales ni almacenamiento de tarjetas.
- [x] **2. Producto, precio, moneda y regla de habilitación (`APROBADO`):** Producto único **«Pase Aventurero Total»** por **\$1.490 CLP** (30 días corridos, pago manual acumulable), habilitado **únicamente** tras confirmación verificada servidor-a-servidor con Flow (`status == 2`) y jamás por simple redirección del navegador.
- [x] **3. Estados de orden y mensajes de usuario (`APROBADO`):** Tabla normativa de estados (`pendiente`, `en_proceso`/`en_reconciliacion`, `pagada`, `rechazada`, `anulada`, `fallida`) y errores de retorno (`pago_error`) aprobada como contrato obligatorio para Frontend (`02 UI`) y QA (`09`).
- [x] **4. Políticas de reembolsos, orden única, duplicados y pagos tardíos (`APROBADO`):** Reembolsos automatizados fuera de alcance del hito Sandbox; `orden_comercio` único por intento; idempotencia garantizada de +30 días una sola vez por orden; y reconciliación automática ante pagos tardíos o timeouts transitorios bajo el SLA de 15 segundos de Flow.

| Rol | Nombre | Estado de Aprobación | Hitos / Tarjetas Destrabadas | Fecha y Conformidad Registrada |
| :--- | :--- | :---: | :---: | :--- |
| **Product Owner (PO)** | **Kevin Chacón** | **`[x] APROBADO`** | Tarjetas **`02` a `05`** (UI Checkout/Retorno, Modelo/Índices, Integración Flow y Seguridad/Enforcement) | Fecha: `02/12/2026` — `APROBADO — Kevin Chacón (Product Owner)` |
