# Bitácora de cambios — Luna Bot

Registro detallado de cada modificación al código, con contexto, motivo y pasos de verificación.
Complementa a `bitacora-de-versiones.md` (resumen por versión).

Índice de documentación: [`../README.md`](../README.md).

---

## 2026-07-21 (séptima) — `format_isk` abrevia M/B + fix `pyproject.toml` sin `rapidfuzz`

### Motivo

El usuario pidió que las cantidades grandes de ISK (frecuentes en `/precio`
y en los killmails de `/zkill`) se muestren abreviadas para que sean
legibles: a partir de 1.000.000 ISK como `M`, y a partir de 1.000.000.000
ISK (mil millones) como `B` — cada escalón de 3 ceros, igual que el propio
cliente de EVE Online. Se aclaró explícitamente con el usuario porque su
primer mensaje sugería un umbral de B distinto (1.000.000 de M en vez de
1.000 de M), que en la práctica casi nunca se alcanzaría.

De paso quedó pendiente de la ronda anterior (`/precio` con fuzzy match):
`rapidfuzz` se había agregado a `requerimientos.txt` pero no a
`pyproject.toml`/`uv.lock`, el mismo bug que ya documenta este archivo para
`pytesseract`/`Pillow` en una entrada anterior. Se corrige ahora.

### Cambio: `format_isk` (`utils/helpers.py`)

- `< 1.000.000` → sin cambios, `"1,500.50 ISK"`.
- `>= 1.000.000` → `"1.50M ISK"`.
- `>= 1.000.000.000` → `"1.50B ISK"`.
- **Caso límite corregido durante la prueba:** `999,999,999 / 1,000,000` con
  2 decimales redondea a `1000.00`, lo que mostraba `"1,000.00M ISK"` en vez
  de subir a B. Se agregó una comprobación: si el valor escalado a M
  redondea a >= 1000, se recalcula en B.
- Como todos los llamadores (`cogs/eve_online/prices.py`,
  `cogs/eve_online/zkill.py`, `cogs/admin.py` en `/config show`) ya usaban
  esta misma función, el cambio los cubre a los tres sin tocarlos.

### Fix: `rapidfuzz` faltaba en `pyproject.toml`/`uv.lock`

`uv sync` (método recomendado en la guía de instalación) lee
`pyproject.toml`/`uv.lock`, no `requerimientos.txt`. Se agregó
`rapidfuzz>=3.9.0` a `pyproject.toml` y se regeneró `uv.lock` con
`uv lock`. En el servidor real el `.venv` resultó estar creado con el
método tradicional (`python3 -m venv` + `pip`, Opción B de la guía), así
que no bloqueó el deploy de la ronda anterior, pero queda corregido para
quien use `uv sync` en el futuro.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `utils/helpers.py` | `format_isk` abrevia M/B con manejo del caso límite de redondeo |
| `pyproject.toml` | Agregado `rapidfuzz>=3.9.0` a `dependencies` |
| `uv.lock` | Regenerado con `uv lock` (incluye `rapidfuzz` 3.14.5) |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto + `import main` → sin errores.
2. `format_isk` probado con 13 casos (incluyendo 0, `None`, justo bajo 1M,
   justo bajo 1B, negativos, y el caso límite de redondeo `999,999,999` →
   confirmado que ahora da `1.00B ISK` en vez de `1,000.00M ISK`).
3. `uv lock` corrió sin conflictos, `rapidfuzz` aparece en `uv.lock`.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle. El fix de
`pyproject.toml`/`uv.lock` no requiere ninguna acción extra en el servidor
más allá del deploy normal (el `.venv` ya tiene `rapidfuzz` instalado ahí
desde la ronda anterior).

---

## 2026-07-21 (sexta) — `/precio`: fuzzy match ("¿quisiste decir?"), parámetro `sistema`, embed enriquecido

### Motivo

El usuario mostró un bot de referencia (MarketBot) y pidió que `/precio` se
comportara igual: sugerir el ítem correcto cuando el nombre no coincide
exacto (ej. "pionner" → "¿quisiste decir Pioneer?"), poder elegir el
sistema/hub de mercado a consultar (no solo Jita fijo), y un embed con
Sell/Buy mostrando cantidad de órdenes + volumen total + lowest/average.

### Por qué hacía falta infraestructura nueva

ESI (la API oficial de EVE) no tiene búsqueda flexible: `/universe/ids/`
exige coincidencia EXACTA de nombre (ya documentado así en el código
existente). Tampoco permite consultar mercado por sistema, solo por región
(aunque cada orden sí trae `system_id`, filtrable del lado del bot). Ninguna
de las dos cosas se podía resolver solo llamando a ESI distinto — hubo que
construir un índice propio y una tabla de hubs.

### Diseño implementado

**Índice local de items + fuzzy match** (`utils/eve_api.py`):
- `refresh_market_item_index()`: trae todos los `type_id` con mercado activo
  vía `/markets/prices/` (16,002 en la prueba real) y resuelve sus nombres
  en lotes de 1000 vía `/universe/names/` (límite de ESI por request).
  Se refresca 1 vez al día con `@tasks.loop(hours=24)` en `Prices.cog_load`
  (mismo patrón que `zkill.py`/`social.py` en el propio paquete).
- `find_item_match(query)`: exacto (insensible a mayúsculas) primero: si no
  hay, fuzzy match contra todo el índice con `rapidfuzz` (nueva dependencia).
  Score >= 70 se acepta como sugerencia; por debajo se descarta como
  demasiado incierto.
- **Ajuste tras probar contra el índice real (16k items):** el scorer inicial
  (`fuzz.WRatio`) le daba a "pionner" un mejor match con "Executioner" que
  con "Pioneer", porque WRatio pondera coincidencias parciales/substring —
  mal criterio para nombres cortos de items. Se cambió a `fuzz.ratio`
  (comparación de cadena completa), que sí prioriza "Pioneer" (71.4 vs 55.6
  de "Executioner"). Verificado con la API real, no solo con un índice de
  prueba armado a mano.
- Si el índice está vacío (bot recién arrancado, sin refresh todavía) o no
  hay ningún candidato razonable, `/precio` cae a una resolución exacta en
  vivo contra ESI (`search_item_type`, el comportamiento de antes) antes de
  rendirse.

**Parámetro `sistema`** (`EVE_HUBS` en `utils/eve_api.py`):
- Tabla estática con los 5 hubs comerciales grandes de EVE (IDs estables,
  no cambian): Jita (`system_id` 30000142, región The Forge 10000002),
  Amarr (Domain), Dodixie (Sinq Laison), Rens (Heimatar), Hek (Metropolis).
- `/precio` gana el parámetro `sistema` con esos 5 como choices fijos
  (default: Jita). Las órdenes se piden por región (única forma que permite
  ESI) y se filtran client-side por `system_id` del hub elegido.
- `EVE_REGION_JITA` (config.py) quedó sin uso tras este cambio — se eliminó
  del código; sigue en `.env` pero ya no se lee (inofensivo, se puede borrar
  cuando se quiera).

**Embed enriquecido** (`cogs/eve_online/prices.py`):
- `summarize_orders` ahora también suma `volume_remain` de las órdenes
  (antes solo daba `best`/`average`/`count`).
- Título = nombre del ítem resuelto, descripción "Price information for
  {hub}", campo de advertencia solo si no fue coincidencia exacta, y
  bloques **Sell**/**Buy** con `(N orders, M items)` + Lowest/Highest +
  Average — mismo formato que la referencia.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `requerimientos.txt` | `rapidfuzz>=3.9.0` |
| `utils/eve_api.py` | `EVE_HUBS`, índice local (`_market_item_index`, `fetch_market_type_ids`, `resolve_type_names`, `refresh_market_item_index`, `market_item_index_size`), `find_item_match()` |
| `cogs/eve_online/prices.py` | Reescrito: parámetro `sistema`, fuzzy match, filtrado por `system_id`, `summarize_orders` con volumen, embed nuevo, tarea `refresh_item_index` |
| `config.py` | Eliminado `EVE_REGION_JITA` (sin uso, reemplazado por `EVE_HUBS`) |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto + `import main` → sin errores.
2. `find_item_match` probado con índice simulado (3 items) y luego con el
   **índice real de ESI** (16,002 items): `"pionner"` → `Pioneer` (score
   71.4), `"raven"` → exacto, `"megatron"` → `Megathron` (82.4).
3. `summarize_orders` probado con datos simulados que replican el ejemplo
   del usuario: da exactamente `1,395 items` de volumen en Sell, igual que
   la referencia.
4. Flujo completo probado contra ESI real: índice cargado → fuzzy match de
   "pionner" → `type_id` de Pioneer → órdenes de la región de Jita → filtro
   a Jita el sistema exacto (36 de 51 órdenes de venta eran de Jita, el
   resto de otros sistemas de The Forge) → lowest/highest calculados.
5. **Pendiente:** probar `/precio` de verdad en Discord (el flujo completo
   vía slash command, con el embed final) y confirmar que la tarea de
   refresco diario arranca sin bloquear la carga del bot.

### Limitación conocida (no bloqueante)

`fuzz.ratio` no maneja bien typos por transposición de letras (ej. "ravne"
en vez de "raven" puede matchear con otra palabra parecida en vez de
"Raven"). No se resolvió porque el caso concreto pedido (`pionner` →
`Pioneer`) sí funciona correctamente; si en el futuro se necesita más
precisión, evaluar combinar varios scorers de rapidfuzz o Damerau-Levenshtein.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle. `rapidfuzz`
debe instalarse en el venv del servidor (`pip install -r requerimientos.txt`
o `uv sync`) antes de reiniciar el bot.

---

## 2026-07-21 (quinta) — Retroalimentación al alternar módulos + confirmación al desactivar `admin`

### Motivo

El usuario pidió dos cosas sobre el flujo de activar/desactivar módulos
(menú de `/config module`, `/togglemodulo`, y el asistente al invitar):

1. Que el bot devuelva un mensaje con información real al activar/desactivar
   un módulo (ejemplo dado: "activas welcome" debería decir algo sobre qué
   hace ese módulo, no solo "activado").
2. Una advertencia si se desactiva `admin`, explicando que es importante y
   cómo reactivarlo — para que nadie lo apague por descuido y se quede sin
   poder usar, por ejemplo, `/config show`.

### Por qué `admin` es distinto a cualquier otro módulo

Apagar `admin` es la única acción de este tipo que es potencialmente
**irreversible por slash command**: ese módulo controla `/config`,
`/togglemodulo`, `/modulos`, `/ayuda`, `/estado`, `/recargar`, `/sync` y
`/limpiarsync`. Si se desactiva, esos comandos desaparecen del servidor (lo
mismo que loguean los `sync-debug` cuando un módulo se apaga) y no queda
ningún comando para volver a prenderlo — la única salida es expulsar y
reinvitar al bot (dispara el asistente de nuevo) o pedirle al dueño del bot
que lo reactive manualmente en la base de datos. Por eso, a diferencia de
cualquier otro módulo, no se alterna directo: se pide confirmación explícita
primero.

### Cambios

| Pieza | Detalle |
|-------|---------|
| `cogs/admin.py` → `_member_is_admin()` | Función libre, extraída de `ModuleToggleSelect._can_manage` (ahora eliminado) para reutilizarse también en `ConfirmDisableAdminView`. |
| `cogs/admin.py` → `ADMIN_MODULE_COMMANDS` | Lista de los comandos que controla el módulo `admin`, usada en el texto de advertencia. |
| `cogs/admin.py` → `ConfirmDisableAdminView` | Vista nueva con botones "Sí, desactivar admin" (danger) / "Cancelar". Confirmar aplica el toggle + sync (con el mismo patrón `defer()` → `edit_original_response()` del fix anterior de rate limit); cancelar vuelve a mostrar `ModuleToggleView` sin tocar nada. |
| `cogs/admin.py` → `ModuleToggleSelect.callback` | Si el módulo elegido es `admin` y se está por apagar, en vez de alternar muestra la advertencia + `ConfirmDisableAdminView`. Para el resto de módulos, el mensaje de confirmación ahora incluye la descripción del módulo (de `MODULE_DESCRIPTIONS`, ej. "Mensaje automático y personalizable para nuevos miembros" al activar `welcome`) y el ícono ✅/❌. |
| `cogs/admin.py` → `togglemodulo_slash` | Mismo resguardo: si `module_name` es `admin` y se está por apagar, pide confirmación con la misma vista en vez de aplicar el toggle directo. El mensaje de éxito normal también gana la línea de descripción. |

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/admin.py` | `_member_is_admin()`, `ADMIN_MODULE_COMMANDS`, `ConfirmDisableAdminView`, `ModuleToggleSelect.callback` con rama de advertencia + descripción, `togglemodulo_slash` con el mismo resguardo |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto → sin errores.
2. `python -c "import main"` con el venv del proyecto → import limpio (confirma que las clases nuevas no rompen nada que main.py importa de `cogs.admin`).
3. **Pendiente:** probar en Discord — activar un módulo cualquiera y confirmar que el mensaje trae su descripción; intentar desactivar `admin` desde el menú y desde `/togglemodulo admin` y confirmar que ambos caminos piden confirmación antes de aplicar el cambio, y que "Cancelar" deja `admin` intacto.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle.

---

## 2026-07-21 (cuater) — AutoMod: detección de "ola de canales" (cuenta comprometida / self-bot)

### Motivo

El usuario pidió mejorar el módulo de AutoMod/OCR empezando por lo de mayor
prioridad, con un objetivo concreto: que el bot detecte con precisión cuando
una **cuenta comprometida o un self-bot** se pone a mandar spam — el
escenario clásico es una cuenta hackeada reenviando el mismo (o casi el
mismo) link/imagen de scam a varios canales del servidor en segundos.

Antes de tocar código se había hecho un análisis del módulo de OCR
(`services/automod_service.py`) con una lista de mejoras priorizadas (ver
entrada anterior... nota: ese análisis fue solo verbal en la conversación,
no quedó como entrada de bitácora aparte). De esa lista, el detector de
"ola de canales" es la señal de mayor precisión para el objetivo pedido —
más confiable que la ráfaga simple (`_check_message_burst`, que un humano
tecleando rápido en un solo canal puede llegar a disparar) o la detección
de duplicados exactos (`_check_duplicate_content`, que exige el mismo hash
de contenido y no pesca un scam con texto ligeramente distinto por canal).

### Diseño

**Regla nueva:** si el mismo usuario escribe en **3 o más canales
distintos en una ventana de 30 segundos**, se suma un puntaje alto
(70 por defecto) que por sí solo cruza `automod_threshold_timeout` (61) —
casi ningún humano escribe en 3+ canales en medio minuto, así que es una
señal de alta confianza que puede actuar sola sin depender de que el
contenido también dispare otras reglas.

Reutiliza el historial que ya mantiene `USER_HISTORY[user_id]` (deque de
`(timestamp, content_hash, channel_id)`, usado también por
`_check_duplicate_content` y `_check_message_burst`) — no hizo falta
estructura de datos nueva.

**Efecto en cadena:** al disparar la regla, el mensaje que la cruza se
borra y el autor recibe timeout (flujo ya existente en
`cogs/moderation.py::on_message`). Como el timeout impide seguir enviando
mensajes, la ráfaga se corta ahí — los canales 4, 5, 6... de un ataque en
curso ya no reciben el spam.

**Gap cerrado de paso:** `automod_score_duplicate` y `automod_score_burst`
ya existían como columnas en `GuildConfig` con valores por defecto, pero
`/config automod_scores` no las exponía — un admin no podía ajustar
justamente las dos reglas anti-spam-bot que ya existían. Se agregaron
junto con el nuevo `channel_spray`.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `database.py` | Columna `automod_score_channel_spray` (default 70) + entrada de migración |
| `services/automod_service.py` | `_check_channel_spray()`; paso 8 nuevo en `analyze_message` (antes del análisis de imágenes, que pasa a ser el paso 9) |
| `cogs/admin.py` | `/config automod_scores` gana los parámetros `duplicate`, `burst`, `channel_spray` (los dos primeros ya existían en DB pero no eran ajustables) |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todo el proyecto → sin errores.
2. Migración probada en una DB temporal (`DATABASE_PATH` apuntando a un
   sqlite nuevo): `init_db()` + `get_or_create_guild_config()` →
   `automod_score_channel_spray == 70`. Confirma que la migración aplica
   bien tanto en DB nueva como en una ya existente (mismo mecanismo que las
   demás columnas de `automod_score_*`).
3. **Pendiente:** probar en un servidor de prueba real — un usuario (o
   cuenta de prueba con permisos) escribiendo en 3 canales distintos en
   menos de 30s debe recibir timeout inmediato con la regla "Ola de
   canales" en el reporte de `_report_automod`; confirmar que un usuario
   normal conversando rápido en un solo canal **no** la dispara.

### Pendiente (siguiente en la lista de prioridad)

Los otros puntos de alta prioridad identificados en el análisis de OCR
(cobertura de imágenes pegadas como link/embed, límite de tamaño antes de
descargar, evitar el doble-OCR por excepción de idioma) siguen pendientes
para una próxima sesión.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle.

---

## 2026-07-21 (ter) — Fix: `404 Unknown interaction` al alternar módulos en producción

### Motivo

Tras desplegar y probar el menú de módulos en el servidor real ("SERVIDOR LUNA
BOT"), el usuario alternó varios módulos seguidos (`admin`, `welcome`,
`roles`, `eve_online`, `autorole`, `lunagg`, `donate`, `social`) y el bot
empezó a tirar en logs, cada vez que se elegía un módulo en el Select:

```
ERROR:discord.ui.view:Ignoring exception in view <ModuleToggleView...>
discord.errors.NotFound: 404 Not Found (error code: 10062): Unknown interaction
```

### Causa

`ModuleToggleSelect.callback` (`cogs/admin.py`) hacía `await
sync_guild_commands(...)` **antes** de responder a la interacción con
`interaction.response.edit_message(...)`. Discord exige reconocer una
interacción dentro de ~3 segundos o el token queda inválido.
`sync_guild_commands` hace un PUT bulk-overwrite de comandos por guild, que
Discord rate-limita agresivamente — los logs lo muestran en vivo:

```
WARNING:discord.http:We are being rate limited. PUT .../commands responded with 429. Retrying in 29.15 seconds.
```

Al alternar varios módulos seguidos en el mismo guild, cada sync disparaba
ese 429 y tardaba ~30s en reintentar. Para cuando el código llegaba a
`interaction.response.edit_message(...)`, el token ya había expirado →
`404 Unknown interaction`. El toggle en la base de datos sí se aplicaba
(`toggle_guild_module` corre antes y no depende de la interacción), solo
fallaba la confirmación visual en Discord.

Este patrón (sync antes de responder) es el mismo que ya evitaban
`togglemodulo_slash` y el `/config module` original con
`interaction.response.defer(ephemeral=True)` + `followup.send(...)` — pero
`ModuleToggleSelect`, al ser un componente (`discord.ui.Select`) y no un
slash command directo, no lo tenía.

### Fix

En `ModuleToggleSelect.callback`: `await interaction.response.defer()`
**antes** de `sync_guild_commands` (en una interacción de componente esto
hace un `deferred_message_update`, sin mostrar "pensando…"), y reemplazar
`interaction.response.edit_message(...)` por
`interaction.edit_original_response(...)` — este usa el token de followup
(válido ~15 min) en vez de la ventana de 3s de la respuesta inicial, así
que aguanta el retraso del rate limit sin invalidarse.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/admin.py` | `ModuleToggleSelect.callback`: `defer()` antes del sync; `edit_original_response()` en vez de `response.edit_message()` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile cogs/admin.py` → sin errores.
2. **Pendiente:** repetir en el servidor real la misma secuencia de toggles
   rápidos que causó el error y confirmar que ya no aparece `Unknown
   interaction` en `journalctl -u lunabot`, incluso cuando Discord aplica
   el 429 al sync.

### Estado

Implementado, pendiente de commit/push/pull/reinicio en Oracle (el bug se
detectó en el propio despliegue de la entrada anterior de esta bitácora).

---

## 2026-07-21 (bis) — Fix `@@everyone` en menciones de rol + asistente de módulos al invitar

### Motivo

Dos pedidos seguidos del usuario en la misma sesión:

1. Reportó que `/config role` → "Rol alertas sociales" → `@everyone` mostraba
   `Rol actualizado: Rol alertas sociales → @@everyone` (doble `@`) en vez de
   `@everyone`.
2. Quiere que cada servidor pueda elegir qué módulos dejar activos al invitar
   al bot (hoy todos vienen encendidos por defecto), con un constructor/menú
   en vez de tener que escribir el nombre del módulo.

### 1. Bug — `@@everyone` al mencionar el rol por defecto del servidor

**Causa:** `discord.Role.mention` (en la versión de discord.py instalada,
`role.py:408-410`) devuelve `<@&{id}>` para **cualquier** rol, sin
distinguir el rol `@everyone`. La API de Discord guarda el `name` de ese rol
literalmente como el string `"@everyone"` (a diferencia de cualquier rol
normal). El cliente de Discord renderiza una mención de rol como
`"@" + role.name`; para el rol por defecto eso da `"@" + "@everyone"` =
`@@everyone`. No es un bug de nuestro código en sí — es una particularidad
de cómo Discord representa ese rol específico — pero cualquier código que
haga `role.mention` o `<@&{id}>` a mano lo hereda si el admin llega a
configurar `@everyone` en un slot de rol.

**Fix:** nuevo helper en `utils/helpers.py`:

```python
def safe_role_mention(guild_id: int, role_id: int) -> str:
    if role_id == guild_id:
        return "@everyone"
    return f"<@&{role_id}>"
```

(el id del rol `@everyone` siempre es igual al id del guild). Aplicado en
todo lugar donde se renderiza un rol configurable que podría terminar siendo
`@everyone`:

| Archivo | Dónde |
|---------|-------|
| `cogs/admin.py` | `/config show` (`fmt_role`), `/config role` (confirmación + log) |
| `cogs/social.py` | `/social status`, y el mensaje real de alerta en `_announce_if_new` (el más importante: si el rol social queda en `@everyone`, cada alerta publicada salía doblada) |
| `cogs/autorole.py` | `/autorole view` |
| `services/autorole_service.py` | Confirmación de `/autorole set` y log al asignar el rol a un miembro nuevo |

`autorole_service.py` ya rechazaba `@everyone` explícitamente en
`set_auto_role()` (`role.is_default()`), así que ahí el cambio es solo
blindaje por consistencia, no corrige un bug activo.

### 2. Asistente de módulos al invitar (sin backend nuevo)

**Objetivo del usuario:** un "constructor" donde, al invitar el bot, se
elija qué módulos activar en vez de que todos vengan encendidos sin más.

**Decisión de arquitectura (con el usuario, vía pregunta directa):** existían
dos caminos —

- **A) Selector en la web + callback OAuth2 (`state` + `redirect_uri`)** —
  técnicamente lo que se pidió literalmente, pero exige levantar un endpoint
  HTTP público (dominio + HTTPS) para recibir el redirect de Discord, ya que
  hoy la landing (`documentacion/landing/plantilla.html`) es HTML estático
  puro sin backend.
- **B) Menú nativo en Discord al entrar** — cero infraestructura nueva:
  reutilizar el mismo `discord.ui.Select` de `/config module` como mensaje
  de bienvenida al unirse.

Se eligió **B**.

**Cambios:**

| Pieza | Detalle |
|-------|---------|
| `cogs/admin.py` → `load_modules()` | Función libre (antes método `Admin._load_modules`) para leer `modules.json` sin depender de una instancia del cog. `Admin._load_modules` ahora delega en ella. |
| `cogs/admin.py` → `ModuleToggleSelect` / `ModuleToggleView` | Ya no toman un `admin_cog`, toman `bot` + `guild_id` directamente. Todo se resuelve contra `self.guild_id` (nunca `interaction.guild`), porque el menú ahora puede llegar **por DM**, donde no hay guild en la interacción. `ModuleToggleView` acepta `timeout` (900s por defecto para el asistente; `/config module` sigue pasando 180s). |
| `cogs/admin.py` → `ModuleToggleSelect._can_manage()` | Nuevo: verifica `administrator` contra el guild real (`guild.get_member`/`fetch_member`), no contra `interaction.user.guild_permissions` — necesario porque, a diferencia de `/config module` (ya protegido por el check del slash command), este mismo Select también puede llegar como mensaje normal a un canal (fallback sin DM), sin esa protección automática. |
| `main.py` → `_find_inviter()` | Busca en el audit log (`discord.AuditLogAction.bot_add`) quién invitó al bot, para poder mandarle el asistente por DM. Requiere `view_audit_log`; sin permiso o sin entrada, devuelve `None`. |
| `main.py` → `send_module_setup_wizard()` | Manda el `ModuleToggleView` (todos los módulos ✅ por defecto) por DM a quien invitó si se identifica; si falla (DMs cerrados, sin audit log) cae al `system_channel` del guild o al primer canal de texto donde el bot pueda escribir. |
| `main.py` → `on_guild_join` | Ahora llama a `send_module_setup_wizard(guild)` después de `sync_guild_commands`. |

**Por qué no se implementó la opción A:** requeriría dominio propio con
HTTPS para el `redirect_uri` de Discord y un servicio adicional (aunque
podría vivir embebido en el propio proceso del bot vía `aiohttp`). Queda
documentado como posible mejora futura si el proyecto llega a tener
infraestructura web propia.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `utils/helpers.py` | `safe_role_mention()` |
| `cogs/admin.py` | `safe_role_mention` en `/config show`/`/config role`; `load_modules()` libre; `ModuleToggleSelect`/`ModuleToggleView` desacoplados de `Admin`; `_can_manage()` |
| `cogs/social.py` | `safe_role_mention` en `/social status` y `_announce_if_new` |
| `cogs/autorole.py` | `safe_role_mention` en `/autorole view` |
| `services/autorole_service.py` | `safe_role_mention` en confirmaciones y log de asignación |
| `main.py` | `_find_inviter()`, `send_module_setup_wizard()`, `on_guild_join` actualizado |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile` sobre todos los `.py` tocados → sin errores.
2. `python -c "import main"` con el venv del proyecto → import limpio, sin
   ciclos (confirma que `cogs.admin.ModuleToggleView` es importable desde
   `main.py` sin cargar el cog `Admin` como extensión).
3. **Pendiente (recomendado antes de deploy):** probar en un servidor de
   prueba real — `/config role` apuntando a `@everyone` debe mostrar
   `@everyone` (una sola vez); invitar el bot a un guild nuevo debe generar
   el DM (o el mensaje en canal si el DM falla) con el menú de módulos, y
   alternar módulos desde ahí debe rechazar a quien no sea admin del guild.

### Estado

Implementado en rama `server-oracle` (working tree), pendiente de
commit/deploy.

---

## 2026-07-21 — UX de `/config`: filtrado por módulo activo, menú de módulos, `/timestamp` efímero

### Motivo

Feedback directo del usuario sobre el bot en uso real:

1. `/config channel` ofrecía tipos de canal de módulos desactivados (ej. `killmails`
   con `eve_online` apagado) — no tenía sentido pedir un canal que ningún módulo
   activo iba a usar.
2. `/config role` no permitía configurar el **rol de alertas sociales**
   (`GuildConfig.social_role`), a pesar de que la columna ya existía y `/config show`
   ya la mostraba. Esa función vivía duplicada en `/social channel set`, generando
   dos caminos para lo mismo.
3. `/config module` pedía el nombre del módulo como texto libre: fácil de escribir
   mal, sin pista de qué módulos existen.
4. `/timestamp` respondía en público — el resultado (el código `<t:…:…>`) solo lo
   necesita quien lo pidió; la respuesta visible generaba ruido de comandos en el canal.

### 1. `/config channel` y `/config role` — solo tipos de módulos activos

**Problema técnico:** `channel_type`/`role_type` usaban `@app_commands.choices(...)`,
una lista **estática** fijada al registrar el comando. Discord no permite que esa
lista cambie según el servidor que la consulta, así que no se podía "ocultar"
`killmails` solo en guilds con `eve_online` apagado usando choices.

**Fix:** se reemplazó `choices` por un parámetro `str` + `@<comando>.autocomplete(...)`
(mismo patrón ya usado en `togglemodulo`/`recargar`), que sí puede evaluar el guild
de la interacción en cada tecleo.

| Pieza nueva | Qué hace |
|-------------|----------|
| `CHANNEL_TYPE_CONFIG` / `ROLE_TYPE_CONFIG` (dicts en `cogs/admin.py`) | Por tipo: `label`, columna de `GuildConfig`, y el `module` del que depende (`None` = siempre disponible) |
| `Admin._module_active(guild_id, module_name)` | Habilitado globalmente en `modules.json` **y** activado en ese guild. Reemplaza el closure `is_active` que antes solo vivía dentro de `config_show` |
| `config_channel_autocomplete` / `config_role_autocomplete` | Filtran las sugerencias con `_module_active`; el comando valida el mismo mapa antes de escribir en la DB (rechaza valores tecleados a mano que no correspondan) |

Mapeo aplicado:

| Canal | Módulo | Rol | Módulo |
|-------|--------|-----|--------|
| `welcome` | `welcome` | `verified` / `not_verified` / `new_account` | `moderation` |
| `mod_logs` / `verification` | `moderation` | `inactive` | `roles` |
| `killmails` | `eve_online` | `auto_assign` | `autorole` |
| `social` | `social` | `social` | `social` |
| `config_logs` / `admin_logs` / `announcements` | *(siempre disponibles)* | — | — |

`announcements` se dejó sin módulo asociado a propósito: lo usa tanto
`eve_online` (noticias) como `/broadcast` del owner (`cogs/owner.py`), que no
depende de ningún módulo activable — gatearlo por `eve_online` habría roto esa
segunda función.

### 2. Rol de alertas sociales centralizado en `/config role` + `/config channel`

- `/config role` ahora incluye el choice **"Rol alertas sociales"** → columna
  `social_role` (vía autocomplete, sujeto al filtro de módulo `social`).
- `/config channel` ya tenía el tipo `social` → `social_channel`.
- Con ambos cubiertos por `/config`, se **eliminaron `/social channel set` y
  `/social channel view`** de `cogs/social.py` (junto con el grupo `channel` que
  los contenía) para no tener dos caminos configurando lo mismo. `/social` queda
  enfocado solo en la watchlist: `media add|remove|list` + `status` (lectura).

### 3. `/config module` — menú desplegable en vez de texto libre

Se quitaron los parámetros `module_name` (texto) y `action` (choices) del
comando. Ahora `/config module` (sin argumentos) abre un `discord.ui.Select`
con todos los módulos habilitados globalmente en `modules.json`, marcados
✅/❌ según su estado en ese servidor. Elegir un módulo lo alterna al instante,
llama a `sync_guild_commands` y refresca el propio menú para seguir alternando
otros módulos sin reabrir el comando.

| Pieza nueva | Detalle |
|-------------|---------|
| `ModuleToggleSelect` (`cogs/admin.py`) | Reutiliza el patrón de `ChannelTypeSelect`/`ChannelSelect`, ya presente en el archivo pero sin conectar a ningún comando hasta ahora |
| `ModuleToggleView` | `timeout=180`, igual que `ChannelSelectView` |
| `config_module` | Sin parámetros; valida que existan módulos globalmente activos antes de mostrar el menú |

`/togglemodulo` (comando de una sola línea, con autocomplete) no se tocó —
sigue siendo la vía rápida por texto para quien la prefiera.

### 4. `/timestamp` — respuesta efímera

Una línea en `cogs/timestamps.py`: `send_message(embed=embed)` →
`send_message(embed=embed, ephemeral=True)`. Solo quien ejecuta el comando ve
el timestamp generado; evita ensuciar el canal con resultados que nadie más
necesita ver.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/admin.py` | `CHANNEL_TYPE_CONFIG`, `ROLE_TYPE_CONFIG`, `_module_active`, autocompletados de `config_channel`/`config_role`, `ModuleToggleSelect`/`ModuleToggleView`, `config_module` reescrito, `config_show` reutiliza `_module_active` |
| `cogs/social.py` | Eliminado grupo `channel` (`channel_set`, `channel_view`) |
| `cogs/timestamps.py` | `/timestamp` con `ephemeral=True` |
| `documentacion/historial/bitacora.md` | Esta entrada |

### Verificación

1. `python -m py_compile cogs/admin.py cogs/social.py cogs/timestamps.py` → sin errores.
2. Revisión manual: sin referencias colgantes a `/social channel` ni a los
   `Choice` estáticos eliminados (`grep` sobre el repo).
3. **Pendiente (recomendado antes de deploy):** probar en un servidor real —
   `/config channel` y `/config role` con `eve_online` apagado (no debe sugerir
   `killmails` ni verse afectado el resto); `/config module` alternando dos o
   tres módulos seguidos desde el mismo menú; `/timestamp` confirmando que solo
   el autor ve la respuesta.

### Estado

Implementado en rama `server-oracle` (cambios en working tree), pendiente de
commit/deploy.

---

## 2026-07-20 — Auditoría de código: caché autorole, sync por guild, APIs sociales

### Motivo

Revisión sistemática del código real (`cogs/social.py`, `cogs/owner.py`, arquitectura
de sincronización por servidor y capa de acceso a datos), con verificación ejecutada
(compilación, carga de módulos, regex, tipos de excepción). Se corrigieron seis
hallazgos concretos; el resto de la auditoría confirmó que no hay problemas en
comandos duplicados, `check_module_enabled` en DMs, ni el fix previo de
`youtube_rss.py`.

### Resumen de carga (verificado al aplicar)

| Comprobación | Resultado |
|--------------|-----------|
| Archivos `.py` compilan | Sin errores de sintaxis |
| Módulos activos en `modules.json` + `cogs.owner` | 11 + owner = 12 extensiones |
| Comandos hoja duplicados | 0 (con `eve_online` desactivado: 62 endpoints) |
| `cogs/owner.py` | Cargado directo en `main.py`, fuera de `modules.json` |

---

### 1. Bug — `/config show` mostraba autorole desactualizado (caché)

**Causa:** dos caminos distintos para `GuildConfig`:

- `database.py` → `get_or_create_guild_config()` (con `@lru_cache`) /
  `update_guild_config()` (limpia caché al escribir) — usado por casi todo el bot.
- `repositories/guild_settings_repository.py` → escribía directo a SQLite **sin**
  limpiar el caché — usado solo por `autorole_service.py`.

**Reproducible:** `/config show` (llena caché) → `/autorole set` o `/autorole disable`
(vía repositorio) → `/config show` seguía mostrando el rol viejo.

**Fix aplicado (opción b — consolidar en una sola ruta):**

| Antes | Después |
|-------|---------|
| `GuildSettingsRepository.get_config` / `update_role` / `remove_role` | `get_or_create_guild_config` + `update_guild_config` |
| Archivo `repositories/guild_settings_repository.py` | **Eliminado** |
| Escrituras de autorole sin invalidar caché | `update_guild_config` llama a `cache_clear()` |

**Archivos:** `services/autorole_service.py`, eliminado `repositories/guild_settings_repository.py`,
`documentacion/desarrollo/arquitectura.md` (sin carpeta `repositories/`).

---

### 2. Rate limit — `sync_guild_commands` en `on_ready` sin pausa

**Problema:** el bucle `for guild in bot.guilds: await sync_guild_commands(...)` hacía
una llamada HTTP por servidor sin espera; con decenas de guilds, Discord responde
`429` y algunos servidores quedan sin sync (el handler atrapa el error por guild,
pero en silencio).

**Fix:** `await asyncio.sleep(1)` entre servidores (índice > 0), en:

- `main.py` → `on_ready()`
- `cogs/admin.py` → `/recargar` (rama que re-sincroniza todos los guilds tras
  `clear_global_commands`)

---

### 3. Errores de red — clientes Twitch y Kick

**Problema:** `utils/twitch_api.py` y `utils/kick_api.py` no envolvían las llamadas
`aiohttp` con manejo de conectividad. Un timeout o DNS caído se propagaba crudo;
`@poll_streams.error` evitaba matar el loop, pero generaba ruido en logs y reinicios
innecesarios.

**Fix:** mismo patrón que `youtube_rss.py`:

```python
except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
    logger.warning("… error de red: %s", exc)
    raise TwitchAPIError(...) from exc  # o KickAPIError
```

**Funciones tocadas:**

| Archivo | Funciones |
|---------|-----------|
| `utils/twitch_api.py` | `_ensure_token`, `resolve_user`, `get_streams_by_user_ids` |
| `utils/kick_api.py` | `_ensure_token`, `resolve_channel`, `get_livestreams_by_user_ids` (+ fallback `/channels`) |

Los errores de negocio (`TwitchAPIError` / `KickAPIError` por HTTP 4xx/5xx) siguen
propagándose igual; solo la capa de red se traduce a warning + excepción tipada.

---

### 4. Integridad — índice único en `GuildModule`

**Problema:** sin `UNIQUE(guild_id, module_name)`, dos toggles simultáneos podían
insertar filas duplicadas; `is_module_enabled()` y `toggle_guild_module()` usan
`.first()` → estado impredecible.

**Fix:**

| Pieza | Cambio |
|-------|--------|
| Modelo `GuildModule` | `__table_args__ = (UniqueConstraint("guild_id", "module_name", name="uq_guild_module"),)` |
| `toggle_guild_module()` | `try/except IntegrityError` en INSERT: rollback → SELECT → UPDATE |
| `init_db()` | Deduplica filas existentes + `CREATE UNIQUE INDEX IF NOT EXISTS uq_guild_module` |

`create_all()` no añade constraints a tablas ya creadas; la migración en `init_db()`
cubre bases de datos en producción.

---

### 5. UX — `/togglemodulo` y `/config module` con módulo globalmente off

**Problema:** si `"enabled": false` en `modules.json`, el cog no está en memoria pero
`/togglemodulo` escribía en `guild_modules` y respondía éxito falso.

**Fix:** antes de `toggle_guild_module`, comprobar `modules[normalized]["enabled"]`.
Si es `False`, mensaje ephemeral:

> Este módulo está deshabilitado globalmente en `modules.json`; actívalo ahí y
> reinicia el bot antes de habilitarlo por servidor.

Aplicado en `togglemodulo_slash` y `config_module` (`cogs/admin.py`).

---

### Confirmaciones — sin cambio (auditoría)

- Cero comandos duplicados al cargar extensiones activas + `cogs.owner`.
- `check_module_enabled` maneja `interaction.guild is None` (DMs).
- Fix previo de `youtube_rss.py` (regex RSS, feed vacío, `TimeoutError`) intacto.
- Nombres repetidos `_headers` / `__init__` entre clientes API: patrón esperado, no redundancia.

---

### Archivos tocados (esta sesión)

| Archivo | Cambio |
|---------|--------|
| `services/autorole_service.py` | Una sola ruta vía `database.py`; invalida caché al escribir |
| `repositories/guild_settings_repository.py` | Eliminado |
| `repositories/__init__.py` | Eliminado (paquete vacío) |
| `database.py` | `UniqueConstraint` + `IntegrityError` + migración índice único |
| `main.py` | Pausa 1 s entre sync por guild en `on_ready` |
| `cogs/admin.py` | Aviso módulo global off; pausa en `/recargar` multi-guild |
| `utils/twitch_api.py` | Manejo `ClientError` + `TimeoutError` |
| `utils/kick_api.py` | Idem |
| `documentacion/desarrollo/arquitectura.md` | Sin `repositories/`; APIs sociales en `utils/` |
| `documentacion/historial/bitacora.md` | Esta entrada |

---

### Verificación post-cambio

1. `python -m py_compile` sobre todos los `.py` → OK.
2. Carga de 11 módulos activos + `cogs.owner` → 62 comandos hoja, 0 duplicados
   (`eve_online` desactivado en `modules.json`).
3. Caché: `get_or_create_guild_config(…)` → `update_guild_config(…, role_auto_assign=…)`
   → `cache_info().currsize == 0`.
4. Flujo manual recomendado en Discord:
   - `/config show` → `/autorole set @Rol` → `/config show` debe mostrar el rol nuevo.
   - `/togglemodulo eve_online` con módulo off en JSON → mensaje de aviso, sin escribir DB.
5. Tras deploy: reiniciar bot; revisar logs de `on_ready` (sync por guild con pausa).

### Estado

Implementado en rama `server-oracle` (cambios en working tree, pendiente commit/deploy).

---

## 2026-07-13 — Eliminar enable/disable redundantes por módulo

### Motivo

Tras el fix de sync por guild (comandos solo visibles si el módulo está activo),
los comandos `enable`/`disable` **dentro** de cada módulo quedaron redundantes y
a veces peligrosos:

- Si el módulo está **apagado**, esos comandos **no aparecen** → no sirven para
  reactivar.
- Si el módulo está **encendido**, duplican `/togglemodulo` / `/config module`.
- Algunos (`/prestige enable`, `/lunagg enable`) cambiaban la DB **sin** llamar a
  `sync_guild_commands`, dejando el autocompletado de Discord desincronizado.

### Criterio elegido (versión “simple”)

Un solo interruptor de módulo por servidor: `GuildModule` vía `/togglemodulo`.

| Sistema | Regla nueva |
|---------|-------------|
| Bienvenida | Envía si módulo ON **y** hay `welcome_channel` (sin `welcome_enabled`) |
| Prestigio | Puntúa si módulo ON (sin `prestige_enabled`) |
| LunaGG | Solo `/lol`, `/tft`, `/pubg`; sin grupo `/lunagg` |
| AutoRole | Se **mantiene** `/autorole disable` (limpia el rol, no apaga el módulo) |

Las columnas `welcome_enabled` y `prestige_enabled` **siguen en** `database.py`
(esquema legacy) pero **ya no se leen ni escriben** en el flujo activo.

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/welcome.py` | Quitados `/welcome enable\|disable`. `on_member_join` solo mira canal. `/welcome reset` limpia `welcome_channel` + mensaje. |
| `cogs/prestige.py` | Quitados `/prestige enable\|disable`. `on_message` solo mira `is_module_enabled`. Queda `/prestige status`. |
| `cogs/lunaGG.py` | Eliminado grupo `lunagg_admin`. `interaction_check` simplificado (sin bypass). |
| `cogs/admin.py` | `/config show` ya no muestra “Bienvenida Activa” / “Prestigio Activo”. Helper legado `_show_config` alineado. |
| `documentacion/usuario/manual-de-usuario.md` | Documentación de comandos actualizada. |

### Comandos canónicos para activar/desactivar módulos

```
/togglemodulo <módulo>
/config module <módulo> enable|disable
/modulos
```

### Efecto en datos existentes (migración de comportamiento)

| Antes | Después del deploy |
|-------|--------------------|
| Módulo welcome ON, canal OK, `welcome_enabled=0` | **Empieza a enviar** bienvenidas |
| Módulo prestige ON, `prestige_enabled=0` | **Empieza a sumar** puntos por mensaje |
| Sin canal de bienvenida | Sigue sin enviar (correcto) |
| Módulo OFF vía `/togglemodulo` | Sin cambio; comandos ocultos |

### Verificación post-deploy

1. Reiniciar bot → `on_ready()` re-sincroniza guilds.
2. `/togglemodulo welcome off` → desaparecen `/welcome …`.
3. `/togglemodulo welcome on` → vuelven; **no** deben existir `enable`/`disable`.
4. `/welcome set_channel` + join de prueba → mensaje enviado.
5. Mismo patrón con `prestige` y `lunagg` (`/lol` etc. sin `/lunagg`).
6. `/autorole disable` sigue quitando el rol configurado.
7. `/config show` sin campos de flags viejos.
8. Si un cliente muestra comandos fantasma → `/limpiarsync`.

### Estado

Implementado en rama `server-oracle` (pendiente de commit/deploy a Oracle).

---

## 2026-07-13 — Fix: comandos de módulos desactivados seguían apareciendo en `/`

### Problema reportado

En servidores donde un módulo estaba desactivado (ej. `lunagg` en **Naisha**), los comandos
(`/lol`, `/tft`, `/pubg`, `/lunagg`) seguían apareciendo en el autocompletado de Discord.

Los logs mostraban que el sync por servidor funcionaba correctamente:

```
[sync-debug] Naisha: sync final subió 39 comandos: [... sin lol/tft/pubg/lunagg ...]
```

Tampoco se resolvía cerrando sesión, borrando caché ni usando incógnito.

### Causa raíz

Discord muestra en el autocompletado de `/` la **unión** de:

1. Comandos **globales** (registrados con `bot.tree.sync()` sin guild)
2. Comandos **por servidor** (registrados con `bot.tree.sync(guild=guild)`)

El flujo anterior en `main.py` hacía esto al arrancar:

1. `bot.tree.sync()` → subía **todos** los comandos (~46) como globales
2. `sync_guild_commands()` → subía una copia filtrada por módulos para cada guild

Quitar un comando de la copia del guild **no elimina** su registro global. Por eso seguían
apareciendo aunque el log del guild fuera correcto.

Además, `/sync` sin `guild_id` volvía a llamar `bot.tree.sync()` global, revirtiendo el
filtrado si un admin lo usaba.

### Solución implementada

**Estrategia:** dejar de registrar comandos globales en Discord. Los comandos viven en el
árbol en memoria (para que `copy_global_to` funcione), pero en la API de Discord solo existen
como comandos **por guild**, filtrados según módulos activos.

---

### Paso 1 — Nueva función `clear_global_commands()` en `utils/command_sync.py`

**Qué hace:** elimina todos los slash commands globales de Discord usando la API HTTP
(`get_global_commands` + `delete_global_command`).

**Por qué HTTP y no `bot.tree.clear_commands()` + `sync()`:**

- `bot.tree.clear_commands()` sin guild vacía el árbol **en memoria**
- Sin árbol en memoria, `copy_global_to(guild)` no tiene nada que copiar
- La API HTTP borra solo en Discord, sin tocar la memoria local del bot

**Código añadido:**

```python
async def clear_global_commands(bot) -> int:
    global_cmds = await bot.http.get_global_commands(bot.application_id)
    for cmd in global_cmds:
        await bot.http.delete_global_command(bot.application_id, cmd["id"])
    return len(global_cmds)
```

---

### Paso 2 — Cambio en `main.py` → `on_ready()`

**Antes:**

```python
synced = await bot.tree.sync()          # ← registraba ~46 comandos GLOBALES
for guild in bot.guilds:
    await sync_guild_commands(bot, guild)
```

**Después:**

```python
removed = await clear_global_commands(bot)  # ← borra globales de Discord
for guild in bot.guilds:
    await sync_guild_commands(bot, guild) # ← solo comandos filtrados por guild
```

**Efecto al reiniciar el bot:**

1. Se eliminan los comandos globales que quedaron de arranques anteriores
2. Cada servidor recibe solo los comandos de sus módulos activos
3. El autocompletado de `/` ya no muestra comandos de módulos desactivados

---

### Paso 3 — Cambio en `cogs/admin.py` → comando `/sync`

**Antes (sin `guild_id`):**

```python
synced = await self.bot.tree.sync()  # ← volvía a registrar todo globalmente
```

**Después (sin `guild_id`):**

```python
removed = await clear_global_commands(self.bot)
for guild in self.bot.guilds:
    await sync_guild_commands(self.bot, guild)
```

**Comportamiento actual de `/sync`:**

| Uso | Acción |
|-----|--------|
| `/sync` (sin parámetros) | Borra globales + re-sincroniza **todos** los servidores |
| `/sync guild_id:current` | Re-sincroniza solo el servidor actual |
| `/sync guild_id:<id>` | Re-sincroniza un servidor específico por ID |

`/limpiarsync` y `/togglemodulo` / `/config module` no cambiaron: ya llamaban a
`sync_guild_commands()` correctamente.

---

### Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `proyecto-luna/utils/command_sync.py` | Añadida `clear_global_commands()` |
| `proyecto-luna/main.py` | `on_ready()` ya no hace sync global; borra globales y sync por guild |
| `proyecto-luna/cogs/admin.py` | `/sync` sin guild_id ya no registra comandos globales |

---

### Cómo verificar que funciona

#### 1. Reiniciar el bot

```bash
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

Buscar en logs:

```
Comandos globales eliminados de Discord: <N>
Comandos filtrados por módulo sincronizados en <X> servidores.
```

`<N>` debería ser > 0 la primera vez (limpia los globales viejos). En reinicios
posteriores puede ser 0 si ya no quedan globales.

#### 2. Probar en Discord

En un servidor con un módulo desactivado (ej. `lunagg` en Naisha):

- Escribir `/lo` → **no** debería aparecer `/lol`
- Escribir `/tft`, `/pubg` → tampoco deberían aparecer

#### 3. Verificación por API (opcional, definitiva)

```bash
# Comandos globales — debe devolver [] (lista vacía)
curl -s -H "Authorization: Bot $DISCORD_TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/commands" | jq length

# Comandos del guild — debe coincidir con los del log (ej. 39 para Naisha)
curl -s -H "Authorization: Bot $DISCORD_TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/guilds/$GUILD_ID/commands" | jq '[.[].name]'
```

#### 4. Probar toggle de módulo

1. `/togglemodulo lunagg` para activar
2. Comprobar que `/lol` aparece
3. `/togglemodulo lunagg` para desactivar
4. Comprobar que `/lol` desaparece (puede tardar unos segundos)

---

### Notas técnicas

- **Límite de Discord:** hasta 100 comandos por guild. Con ~46 comandos máximos y pocos
  servidores, no hay problema.
- **DMs:** los comandos solo-guild no aparecen en mensajes directos con el bot. El diseño
  actual del bot es orientado a servidores.
- **Servidores nuevos:** `on_guild_join` ya llama a `sync_guild_commands()`; no necesitan
  comandos globales.
- **Nuevos módulos:** seguir añadiendo el mapeo en `MODULE_COG_NAMES` dentro de
  `command_sync.py` o sus comandos no se filtrarán al desactivar el módulo.

---

### Despliegue en producción (Oracle / lunabot-vnic)

1. Subir los 3 archivos modificados al servidor
2. `sudo systemctl restart lunabot`
3. Revisar `journalctl -u lunabot -f` para confirmar eliminación de globales
4. Probar en Discord en el servidor afectado

Si tras el reinicio los comandos siguen apareciendo, ejecutar `/sync` sin parámetros una vez
(desde un servidor donde seas admin) para forzar limpieza global + re-sync de todos los guilds.

---

## 2026-07-13 (tarde) — Incidente: `/sync` deshizo el filtrado (código viejo en producción)

### Qué pasó (línea de tiempo real)

| Hora | Acción | Resultado |
|------|--------|-----------|
| 0:43 | `/togglemodulo eve_online` | Log: sync subió **28** comandos (sin zkill/precio/fit) — **correcto** |
| 0:43 | `/togglemodulo music` | Log: sync subió **21** comandos (sin join/play/skip…) — **correcto** |
| 0:44 | `/sync` sin parámetros | Bot respondió: *"Se han sincronizado **46 comandos globalmente**"* — **esto deshizo todo** |

### Por qué el mensaje de `/sync` es la prueba clave

El código **nuevo** (con el fix) responde así:

```
✅ Eliminados N comandos globales. Re-sincronizados X servidores según sus módulos activos.
```

El mensaje que recibiste:

```
✅ Se han sincronizado 46 comandos globalmente. La propagación puede tardar hasta 1 hora.
```

…es del código **viejo**. Eso significa que el servidor Oracle (`lunabot-vnic`) **aún no tiene desplegados**
los archivos modificados (`main.py`, `admin.py`, `command_sync.py` con `clear_global_commands`).

Al ejecutar `/sync` con el código viejo, el bot volvió a registrar los **46 comandos globales** en Discord.
Eso hace reaparecer `/play`, `/zkill`, etc. en todos los servidores, aunque el sync por guild estuviera bien.

### Confirmación oficial de Discord (sí se puede hacer lo que quieres)

Documentación y respuesta de staff de Discord ([issue #3885](https://github.com/discord/discord-api-docs/issues/3885)):

- Los comandos **globales** y **por guild** se almacenan **por separado** (límite 100 cada uno).
- Si existen **ambos** en un servidor, **los dos aparecen** en el autocompletado de `/`.
- Para que un comando **no aparezca** en un servidor concreto, **no debe existir ni global ni en ese guild**.

Por tanto, tu objetivo (cada servidor ve solo los módulos activos) **sí es posible**, pero **solo** si:

1. **Cero comandos globales** en Discord.
2. **Solo comandos por guild**, filtrados según módulos activos (lo que ya hace `sync_guild_commands`).

No es una limitación de la API: el filtrado por guild funciona (tus logs con 21 comandos lo demuestran).
El problema fue volver a subir los 46 globales con `/sync` del código antiguo.

### Archivos que deben estar en el servidor

Ruta en Oracle: `~/luna-bot/eve-bot/proyecto-luna/`

| Archivo | Debe contener |
|---------|----------------|
| `utils/command_sync.py` | función `clear_global_commands()` |
| `main.py` | `clear_global_commands(bot)` en `on_ready`, **sin** `bot.tree.sync()` global |
| `cogs/admin.py` | `/sync` sin guild_id llama a `clear_global_commands`, no a `tree.sync()` global |

Verificación rápida en el servidor:

```bash
grep -n "clear_global_commands\|Se han sincronizado.*globalmente" \
  ~/luna-bot/eve-bot/proyecto-luna/main.py \
  ~/luna-bot/eve-bot/proyecto-luna/cogs/admin.py \
  ~/luna-bot/eve-bot/proyecto-luna/utils/command_sync.py
```

- Debe aparecer `clear_global_commands` en los tres archivos.
- **No** debe aparecer `Se han sincronizado.*globalmente` en `admin.py`.

### Pasos de despliegue correctos

```bash
# 1. En tu máquina local: subir cambios (git push o scp los 3 archivos)

# 2. En el servidor Oracle:
cd ~/luna-bot/eve-bot
git pull   # o copiar manualmente los archivos

# 3. Reiniciar
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

En los logs del arranque debe aparecer:

```
Comandos globales eliminados de Discord: <número>
Comandos filtrados por módulo sincronizados en 6 servidores.
```

**No uses `/sync` hasta confirmar el mensaje nuevo.** Si ya lo usaste con código viejo, tras desplegar
el fix y reiniciar, el arranque borrará los globales otra vez.

### Prueba definitiva (API de Discord)

```bash
# Globales — debe ser [] (vacío)
curl -s -H "Authorization: Bot $TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/commands" | python3 -m json.tool

# Guild "No soy Alex" — debe listar ~21 comandos (sin play, zkill, etc.)
curl -s -H "Authorization: Bot $TOKEN" \
  "https://discord.com/api/v10/applications/$APP_ID/guilds/$GUILD_ID/commands" \
  | python3 -c "import sys,json; print([c['name'] for c in json.load(sys.stdin)])"
```

Si el primer curl devuelve 46 comandos pero el guild devuelve 21, el autocompletado seguirá mostrando
los 46 hasta que borres los globales (con el fix desplegado + reinicio).

---

## 2026-07-13 — Despliegue bloqueado: cambios locales en el servidor

### Síntoma

`git pull origin server-oracle` falló con:

```
error: Your local changes to the following files would be overwritten by merge:
        proyecto-luna/utils/command_sync.py
Please commit your changes or stash them before you merge.
```

El servidor seguía en commit `d032950` (sin el fix). El `grep` seguía mostrando el mensaje viejo de `/sync`.

### Causa

En Oracle se editaron archivos **directamente en el servidor** (sin commit):

- `proyecto-luna/utils/command_sync.py` — logs `[sync-debug]` añadidos a mano
- `proyecto-luna/modules.json` — posible config de producción

Git no puede hacer `pull` sin pisar esos cambios.

### Solución en el servidor (copiar y pegar)

```bash
cd ~/luna-bot/eve-bot

# 1. Respaldo por si acaso
cp proyecto-luna/modules.json ~/modules.json.backup
cp proyecto-luna/utils/command_sync.py ~/command_sync.py.backup

# 2. Descartar el command_sync.py del servidor (el del repo ya trae fix + debug)
git restore proyecto-luna/utils/command_sync.py

# 3. Guardar modules.json aparte un momento
git stash push -m "modules prod" proyecto-luna/modules.json

# 4. Traer el código nuevo
git pull origin server-oracle

# 5. Recuperar modules.json de producción
git stash pop

# 6. Verificar que el fix está
git log -1 --oneline
# Debe mostrar: 32c6d07 o posterior

grep -n "clear_global_commands" \
  proyecto-luna/main.py \
  proyecto-luna/cogs/admin.py \
  proyecto-luna/utils/command_sync.py

# 7. Reiniciar
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

### Regla para el futuro

**No editar código en el servidor.** Solo en tu PC → `git push` → en Oracle `git pull`.

Si necesitas cambiar `modules.json` en producción, hazlo en el repo o documenta el cambio y haz commit en una rama de deploy.

---

## 2026-07-13 — Despliegue exitoso en producción (cerrado)

### Resultado del despliegue

Tras resolver el conflicto de `git pull`, el servidor quedó en commit `32c6d07` con el fix activo.

**Verificación en disco:**

```
32c6d07 (HEAD -> server-oracle, origin/server-oracle) docs: bitácora del fix...
proyecto-luna/main.py:18:from utils.command_sync import clear_global_commands, sync_guild_commands
proyecto-luna/main.py:62:        removed = await clear_global_commands(bot)
proyecto-luna/cogs/admin.py:37:from utils.command_sync import clear_global_commands, sync_guild_commands
proyecto-luna/cogs/admin.py:431:                removed = await clear_global_commands(self.bot)
proyecto-luna/utils/command_sync.py:27:async def clear_global_commands(bot) -> int:
```

### Logs de arranque confirmados (lunabot-vnic)

```
Jul 13 06:00:42  INFO:root:Bot conectado como LUNA BOT#0861
Jul 13 06:03:49  INFO:utils.command_sync:Comandos globales eliminados de Discord: 46
Jul 13 06:03:49  INFO:root:Comandos globales eliminados de Discord: 46. El autocompletado de / queda definido solo por cada servidor.
Jul 13 06:03:52  INFO:root:Comandos filtrados por módulo sincronizados en 6 servidores.
```

**Nota:** el borrado de 46 globales tardó ~3 minutos (06:00:42 → 06:03:49) porque la API elimina
cada comando de forma individual. En reinicios futuros el número será `0` o muy bajo y el arranque
será mucho más rápido.

### Estado final

| Ítem | Estado |
|------|--------|
| Comandos globales en Discord | **0** (46 eliminados en primer arranque con fix) |
| Sync por guild (6 servidores) | **OK** |
| Filtrado por módulos desactivados | **OK** |
| Código en producción | **Actualizado** (`server-oracle` @ `32c6d07`) |
| Incidencia | **Cerrada** |

### Commits involucrados

| Commit | Descripción |
|--------|-------------|
| `1ac1c93` | Fix: `clear_global_commands()`, cambios en `main.py` y `admin.py` |
| `32c6d07` | Documentación inicial de la bitácora |

---

## Guía operativa — qué usar en el día a día

### Comandos que SÍ usas normalmente

| Comando | Para qué |
|---------|----------|
| `/togglemodulo <módulo>` | Activar/desactivar un módulo en el servidor actual |
| `/config module <módulo> enable\|disable` | Igual, con acción explícita |
| `/modulos` | Ver qué módulos están activos o inactivos |

`/togglemodulo` y `/config module` **ya re-sincronizan** los comandos de ese servidor
automáticamente. No hace falta ejecutar nada más después.

Al **reiniciar el bot** (`systemctl restart lunabot`), `on_ready()` borra globales (si quedan)
y sincroniza todos los servidores. Tampoco hace falta `/sync` manual.

### Comandos de mantenimiento (solo si hay problema)

| Comando | Cuándo usarlo | Cuándo NO usarlo |
|---------|---------------|------------------|
| `/limpiarsync` | Comandos duplicados o lista incorrecta en **un** servidor | Después de cada `/togglemodulo` |
| `/sync guild_id:current` | Igual que limpiarsync: re-sync de **este** servidor | Uso rutinario |
| `/sync` (sin parámetros) | Emergencia: borrar globales + re-sync de **todos** los servidores | Uso diario; es lento (~3 min si hay globales) |

### Flujo recomendado

```
Uso normal:        /togglemodulo  o  /config module
Un servidor raro:  /limpiarsync
Todo el bot raro:  /sync  (sin parámetros) + reinicio si persiste
Despliegue nuevo:  git pull → systemctl restart lunabot → revisar journalctl
```

---

## Flujo de despliegue estándar (para futuros cambios)

```bash
# En PC local (rama server-oracle)
git add .
git commit -m "descripción del cambio"
git push origin server-oracle

# En servidor Oracle
cd ~/luna-bot/eve-bot
git status                    # debe estar limpio o solo modules.json modificado
git stash push -m "modules" proyecto-luna/modules.json   # si modules.json está modificado
git pull origin server-oracle
git stash pop                 # recuperar modules.json de producción
grep -n "clear_global_commands" proyecto-luna/main.py   # u otra verificación según el cambio
sudo systemctl restart lunabot
sudo journalctl -u lunabot -f
```

**Reglas:**

1. No editar `.py` directamente en el servidor.
2. No usar `/sync` con código viejo (mensaje *"46 comandos globalmente"* = código antiguo).
3. `modules.json` puede diferir en producción; usar `stash` antes del pull si está modificado.

---

## Resumen ejecutivo del incidente

**Problema:** comandos de módulos desactivados seguían en el autocompletado de `/`.

**Causa:** coexistían comandos globales (~46) y comandos por guild filtrados. Discord muestra
la unión de ambos. `/sync` con código viejo volvía a registrar los globales.

**Solución:** eliminar comandos globales de Discord y usar solo sync por guild filtrado por módulo.

**Despliegue:** bloqueado inicialmente por cambios locales en el servidor; resuelto con
`git restore` + `git stash` + `git pull`. Confirmado en producción el 13/07/2026 ~06:03 UTC.

**Estado:** ✅ **Resuelto y verificado en producción.**

---

## 2026-07-13 — Mejora de mensajes en canales de logs

### Problema

Los embeds de log mostraban IDs numéricos de Discord visibles para todos:

```
Usuario
@Alex (553300548271472666)
```

Esto se veía poco profesional y repetía información (la descripción ya mencionaba al usuario).

### Causa

`LoggingService.log_action()` añadía siempre:

```python
embed.add_field(name="Usuario", value=f"{member.mention} ({member.id})")
```

Todos los módulos que pasaban `member=` heredaban ese formato.

### Solución

Refactor de `services/logging_service.py`:

| Cambio | Detalle |
|--------|---------|
| Sin IDs en pantalla | Solo `@mención`, nunca el número de Discord |
| Campos semánticos | **Por** = quien ejecutó la acción; **Miembro** = afectado |
| Bot en acciones automáticas | Campo **Origen: Automático** (sin mostrar el bot como "Usuario") |
| Títulos unificados | Formato `Módulo · Acción` (ej. `Música · Reproducción iniciada`) |
| Enlaces de música | `[YouTube](url)` en vez de URL cruda en campo "URL" |

### Ejemplos antes → después

**Inactividad (auto-reparación)**

```
Antes: Rol de Inactividad Removido (auto-reparación)
       Usuario: @user (263432021538373632)

Ahora: Inactividad · Reparación automática
       Miembro: @user
```

**Música**

```
Antes: Música: Iniciando Reproducción
       Usuario: @Alex (553300548271472666)

Ahora: Música · Reproducción iniciada
       Por: @Alex
       Enlace: [YouTube](...)
```

**Prestigio**

```
Antes: Configuración de Prestigio: Desactivado
       Usuario: @Alex (553300548271472666)

Ahora: Prestigio · Sistema desactivado
       Por: @Alex
```

### Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `services/logging_service.py` | Motor central: `format_user()`, `actor`/`subject`, sin IDs |
| `cogs/roles.py` | Títulos y campos de inactividad |
| `cogs/music.py` | Títulos de música y enlaces |
| `cogs/prestige.py` | Títulos de prestigio; ranking sin "Usuario ID …" |
| `services/prestige_service.py` | Logs de puntos y baneo |
| `services/autorole_service.py` | Log de auto-rol |
| `cogs/admin.py`, `cogs/welcome.py` | Logs de configuración |
| `cogs/moderation.py` | Kick/ban/AutoMod sin IDs |
| `cogs/eve_online/zkill.py` | IDs EVE en campo separado (son datos de juego, no de Discord) |

### Convención de títulos para logs futuros

```
<Módulo> · <Acción corta>
```

Ejemplos: `Bienvenida · Sistema activado`, `AutoMod · Configuración actualizada`, `zKill · Corporación añadida`.

Al llamar `log_action`:

- `actor=interaction.user` → quien ejecutó el comando
- `subject=member` → miembro afectado por la acción
- No pasar `member=` posicional si puedes usar `actor`/`subject` explícitos

---

## 2026-07-11 a 2026-07-13 — Módulo de música: fix YouTube 403 (contexto)

### Problema original

`/play` fallaba en Oracle Cloud con:

- `Sign in to confirm you're not a bot`
- `HTTP error 403 Forbidden` al streamear URL de googlevideo.com con FFmpeg

### Causas (capas superpuestas)

1. **IP de datacenter** — YouTube bloquea más agresivo que IPs residenciales
2. **Cookies inválidas/rotadas** — YouTube renueva tokens de sesión
3. **Falta de runtime JS (deno)** — yt-dlp necesita resolver challenges de YouTube
4. **Falta de `remote_components: ejs:github`** — script solucionador de JS
5. **Streaming directo a FFmpeg** — URLs firmadas atadas a la sesión de yt-dlp

### Solución aplicada (estado actual en producción)

| Componente | Configuración |
|------------|---------------|
| Cookies | `/home/ubuntu/luna-bot/eve-bot/proyecto-luna/cookies.txt` |
| Deno | `/home/ubuntu/.deno/bin/deno` |
| yt-dlp | `remote_components: ["ejs:github"]`, `js_runtimes: {"deno": {"path": "..."}}` |
| Reproducción | **Descarga completa a disco** (`/tmp/lunabot_music/`) → FFmpeg reproduce archivo local |

**Trade-off:** la música es **confiable** pero **más lenta** al iniciar, porque `/play` espera a que termine la descarga entera antes de sonar.

### Mantenimiento periódico

- Renovar `cookies.txt` cuando vuelva el error de bot (exportar → subir de inmediato → no navegar YouTube con esa cuenta)
- Revisar `/tmp/lunabot_music/` si el disco se llena (los archivos se borran tras reproducir, pero un crash puede dejar restos)
- Mantener `yt-dlp` actualizado en el venv

---

## Guía — Cómo mejorar el tiempo de respuesta de `/play` (sin implementar aún)

Documento de referencia para futuras mejoras. **No está implementado en el código actual.**

### Por qué tarda hoy

Flujo actual cuando alguien usa `/play`:

```
1. defer()                    ← Discord muestra "pensando…"
2. Conectar al canal de voz   ← 1–5 s si el bot no estaba conectado
3. yt-dlp: resolver JS        ← 1–3 s (más la 1ª vez; luego cacheado)
4. yt-dlp: buscar en YouTube  ← 1–2 s extra si escribiste nombre, no URL
5. yt-dlp: DESCARGAR TODO     ← 5–30+ s según duración y calidad del audio
6. "Añadido a la cola"        ← recién aquí responde el bot
7. FFmpeg reproduce archivo   ← casi instantáneo (ya está en disco)
```

El cuello de botella principal es el **paso 5**: descargar el archivo **completo** antes de empezar a sonar. Eso es el precio de evitar el 403.

### Estrategias por impacto (de más fácil a más compleja)

#### Nivel 1 — Mejoras de configuración (bajo esfuerzo)

| Idea | Qué hace | Ganancia estimada |
|------|----------|-------------------|
| **Formato de audio más liviano** | Usar `worstaudio` o límite de bitrate en vez de `bestaudio/best` | Descarga 2–5× más rápida; calidad un poco menor |
| **Cookies siempre frescas** | Evitar reintentos y fallos por sesión inválida | Menos timeouts de 10–30 s |
| **yt-dlp actualizado** | `pip install -U yt-dlp` en el venv | Mejor compatibilidad con YouTube |
| **Pegar URL directa** | Educar a usuarios: URL en vez de búsqueda por nombre | Ahorra 1–2 s de búsqueda |

#### Nivel 2 — Mejoras de UX (percepción de velocidad)

| Idea | Qué hace |
|------|----------|
| **Responder antes de terminar la descarga** | Tras identificar el título (solo metadata), enviar "🔍 Descargando: **Título**…" y seguir descargando en segundo plano |
| **`/join` previo** | Usuario conecta el bot al canal antes de `/play`; la conexión de voz no suma al tiempo de espera |
| **Mensaje de progreso** | Editar el mensaje efímero mientras descarga ("Descargando… 40%") |

La percepción mejora aunque el audio tarde lo mismo en sonar.

#### Nivel 3 — Pipeline de descarga (medio esfuerzo, buen impacto real)

| Idea | Qué hace |
|------|----------|
| **Precarga de la siguiente canción** | Mientras suena la canción actual, descargar la siguiente de la cola en paralelo → `/skip` o siguiente track casi instantáneo |
| **Caché por video ID** | Si alguien pide la misma URL en 24 h, reutilizar archivo en disco sin volver a YouTube |
| **Descarga en dos fases** | Fase A: `extract_info` (rápido, solo metadata) → confirmar al usuario; Fase B: `download` en background |

#### Nivel 4 — Arquitectura avanzada (alto esfuerzo)

| Idea | Pros | Contras |
|------|------|---------|
| **Lavalink** | Estándar de bots de música; nodo dedicado; cola y precarga integradas | Servidor extra, más infraestructura |
| **Streaming híbrido** | Intentar stream; si 403, fallback a descarga | Más código, dos caminos a mantener |
| **Pool de workers yt-dlp** | Varias descargas simultáneas sin bloquear el bot | Más RAM/CPU en Oracle |

### Recomendación práctica (orden sugerido)

Si en el futuro se quiere implementar, este orden da mejor relación esfuerzo/resultado:

1. **Formato de audio más liviano** — cambio mínimo en `YTDL_OPTIONS`
2. **Respuesta temprana con título** — el usuario ve feedback en 2–3 s
3. **Precarga de la siguiente en cola** — mejora mucho la experiencia de playlist
4. **Caché por URL/video ID** — evita re-descargas repetidas
5. **Evaluar Lavalink** — solo si el módulo de música crece mucho

### Lo que NO conviene volver a intentar (ya probado)

| Enfoque | Por qué falló |
|---------|---------------|
| Stream URL directa a FFmpeg | 403 — YouTube ata la URL a la sesión de yt-dlp |
| Solo headers HTTP a FFmpeg | Mismo 403 |
| `player_client=android` sin cookies | "Sign in to confirm you're not a bot" en IP de datacenter |
| Cookies viejas | Rotadas por YouTube; hay que re-exportar |

### Comandos útiles para diagnosticar lentitud en el servidor

```bash
# Medir solo extracción de metadata (sin descargar)
time yt-dlp --cookies cookies.txt --remote-components ejs:github \
  --js-runtimes deno:/home/ubuntu/.deno/bin/deno \
  --skip-download "URL_DE_YOUTUBE"

# Medir descarga completa de audio liviano
time yt-dlp --cookies cookies.txt --remote-components ejs:github \
  --js-runtimes deno:/home/ubuntu/.deno/bin/deno \
  -f worstaudio --no-playlist "URL_DE_YOUTUBE"
```

Comparar tiempos entre `bestaudio` y `worstaudio` da una idea real de cuánto se ganaría con formato más liviano.

---

## 2026-07-16 — `/broadcast`: anuncios del dueño a todos los servidores

### Contexto

Idea #6 de `ideas/analisis-ideas.txt` (“Anuncios a todos los servidores”).
Útil solo como herramienta del dueño del bot (mantenimiento, changelog), no
como módulo público: si cualquier admin pudiera spamear N servidores, Discord
y la reputación del bot lo pagarían.

### Requisitos acordados

- Solo el dueño puede **ver** y **usar** el comando.
- Al ejecutarlo, el bot envía el mensaje al canal de **anuncios** ya configurado
  por cada guild (`GuildConfig.announcements_channel`, vía `/config channel` →
  announcements).
- Respetar rate limits (pausa entre guilds).
- Resumen de a cuántos llegó / falló u omitió.

### Por qué no basta `administrator`

`@app_commands.checks.has_permissions(administrator=True)` lo pasaría **cualquier
admin de cualquier servidor**. La restricción real es comparar
`interaction.user.id` con `OWNER_ID` / `OWNER_IDS` del `.env`.

Además, para que el comando **no aparezca** en el autocompletado de otros
servidores, no se sincroniza en esos guilds: solo en `OWNER_GUILD_ID`.

### Diseño implementado

| Pieza | Detalle |
|-------|---------|
| Cog | `cogs/owner.py` — **no** va en `modules.json`; `main.py` lo carga siempre |
| Comando | `/broadcast mensaje:<texto>` |
| Visibilidad | `utils/command_sync.py` → `OWNER_ONLY_COMMANDS = ("broadcast",)`; se quita de todos los guilds excepto `OWNER_GUILD_ID` |
| Permiso real | `@app_commands.check(is_bot_owner)` en `utils/checks.py` |
| Config | `OWNER_ID`, `OWNER_GUILD_ID` (opcional `OWNER_IDS`) en `config.py` / `.env` |
| Confirmación | Vista con botones “Enviar a todos” / “Cancelar” (evita disparos accidentales) |
| Envío | Recorre `bot.guilds`; lee `announcements_channel`; `asyncio.sleep(1.2)` entre guilds |
| Feedback | Followup ephemeral: OK vs fallos/omitidos (sin canal, canal inválido, sin permiso, etc.) |

### Archivos tocados

| Archivo | Cambio |
|---------|--------|
| `cogs/owner.py` | Nuevo: `/broadcast` + confirmación + loop de envío |
| `main.py` | `load_extension("cogs.owner")` tras los módulos de `modules.json` |
| `config.py` | `OWNER_IDS`, `OWNER_GUILD_ID` |
| `utils/checks.py` | `is_bot_owner` |
| `utils/command_sync.py` | Filtrado owner-only al sync por guild |
| `proyecto-luna/.env` | Placeholders `OWNER_ID` / `OWNER_GUILD_ID` |
| `contexto/contexto-proyecto.txt` | Notas para agentes Cursor |

### Cómo activarlo en producción

1. Rellenar en `.env`:
   - `OWNER_ID` = Discord user ID del dueño (Modo desarrollador → Copiar ID).
   - `OWNER_GUILD_ID` = ID del servidor donde el dueño verá `/broadcast`.
2. Reiniciar el bot (systemd: `sudo systemctl restart lunabot`).
3. En ese servidor: `/broadcast mensaje:...` → confirmar.
4. Cada guild destino debe tener canal de anuncios configurado; si no, se omite.

### Verificación

1. En un guild **distinto** de `OWNER_GUILD_ID`, `/broadcast` **no** debe salir en `/`.
2. En el guild dueño, solo el user de `OWNER_ID` puede confirmar/usar; otro usuario falla el check.
3. Guilds con `announcements_channel` reciben el texto; el resto aparecen en “Fallos/omitidos”.
4. El resumen ephemeral muestra conteos coherentes.

### Estado

Implementado en código local (pendiente de commit/deploy a Oracle si aplica).
No es un módulo toggleable por servidor: es herramienta del dueño.

---

## 2026-07-16 — Plan: módulo de anuncios de redes (Twitch / YouTube) — sin código aún

### Contexto

Idea #1 de `ideas/analisis-ideas.txt` (“Anuncios de redes”). Prioridad media;
vale la pena si hay streamers/creadores en la comunidad. En esta sesión se
**planificó** la integración; **no se escribió código** del módulo.

Encaja con patrones ya existentes:

- Watchlist por guild → como zKill (`ZkillWatchlist`).
- Tarea periódica → canal configurado → como `events_eve` (RSS EVE).
- Mejora respecto a `events_eve`: deduplicar en **SQLite** (hoy `seen_links` solo
  está en memoria y se pierde al reiniciar).

### Objetivo

Cada servidor elige qué cuentas Twitch/YouTube vigilar y en qué canal avisar.
El bot detecta “en vivo” / “vídeo nuevo” y publica un embed, sin spam duplicado.

### Encaje en la arquitectura Luna

| Pieza | Propuesta |
|-------|-----------|
| Módulo | `social` (o `stream_alerts`) en `modules.json` + cog propio |
| On/off por guild | `/togglemodulo` / `guild_modules` como el resto |
| Watchlist | Tabla de suscripciones por `guild_id` + plataforma |
| Destino | Canal propio `social_channel` en `GuildConfig` (no reutilizar `announcements`: ya lo usan EVE y `/broadcast`) |
| Dedupe | Tabla `SocialSeen` en `bot.db` |
| Helpers | `utils/twitch_api.py`, RSS/YouTube en utils |

No meterlo dentro de `eve_online` ni de `admin`: es comunidad/entretenimiento, opcional.

### Modelos de datos previstos

**`SocialSubscription`**

- `guild_id`, `platform` (`twitch` \| `youtube`), `external_id`, `display_name`
- Unique: `(guild_id, platform, external_id)`
- Twitch: guardar `user_id` Helix (estable), no solo el nick.
- YouTube: guardar channel ID (`UC…`).

**`SocialSeen`**

- Preferible por guild: unique `(guild_id, platform, event_id)`
- Ejemplos de `event_id`: `stream:<stream_id>`, `video:<videoId>`

**`GuildConfig`**

- Nueva columna `social_channel` (BigInteger)

Opcional más adelante: mensaje custom, rol a mencionar, filtros “solo live / solo VOD”.

### Comandos previstos (slash)

Grupo `/social` (admin del servidor):

- `/social channel set|view`
- `/social twitch add|remove|list`
- `/social youtube add|remove|list`
- `/social status` (módulo + canal + nº de suscripciones)

### Twitch — dos fases

| Fase | Enfoque | Notas |
|------|---------|--------|
| **A (inicio)** | Polling Helix cada 2–3 min | `TWITCH_CLIENT_ID` + `TWITCH_CLIENT_SECRET` → token app; `GET /streams?user_id=…` en batch; anunciar solo si el `stream_id` es nuevo en `SocialSeen` |
| **B (después)** | EventSub `stream.online` | Requiere URL HTTPS pública; más instantáneo; polling como fallback |

Para Luna en Oracle: **empezar por A**. EventSub cuando el hosting 24/7 y la red estén estables.

### YouTube — RSS primero

- Feed: `https://www.youtube.com/feeds/videos.xml?channel_id=UC…`
- Loop cada **5–10 min** (más lento que Twitch).
- Deduplicar por `yt:videoId` en `SocialSeen`.
- Sin API key al inicio. Data API v3 solo si hace falta resolver `@handle` o filtros avanzados.

### Flujo runtime previsto

```
cada N minutos (o webhook Twitch en fase B)
  → unión de IDs a vigilar (todos los guilds)
  → consulta Twitch / RSS YouTube
  → eventos nuevos
  → por cada guild suscrito a ese creator:
        si módulo social ON + social_channel OK + no visto
          → embed → guardar SocialSeen
  → respetar rate limit / sleep
```

Un solo loop global (como zKill), no un loop por guild. Filtrar con
`is_module_enabled(guild_id, "social")`.

### Embeds mínimos

- **Twitch:** título, juego, URL `twitch.tv/…`, thumbnail, “En vivo”.
- **YouTube:** título, URL del vídeo, thumbnail, nombre del canal.

### Fases de implementación (cuando se codee)

| Fase | Qué | Esfuerzo orientativo |
|------|-----|----------------------|
| 0 | Cerrar decisiones (abajo) | — |
| 1 | DB + `/social channel` + entrada en `modules.json` / `MODULE_EXTENSIONS` / `command_sync` | ~½ día |
| 2 | Twitch polling + add/remove/list + embeds | ~1–1.5 días |
| 3 | YouTube RSS + mismos comandos | ~½–1 día |
| 4 | Límites por guild, logs, pruebas multi-servidor | ~½ día |
| 5 | EventSub Twitch (opcional) | ~1–2 días extra |

Recomendación de producto: **Twitch primero**; YouTube enseguida si hay creadores de VOD.

### Riesgos y reglas

- Cuotas Twitch: batch de user_ids; intervalo ≥ 2 min; no un request por canal.
- Spam al reiniciar: `SocialSeen` en DB (no copiar el patrón solo-memoria de `events_eve`).
- Falsos positivos: solo transición a “online” (nuevo `stream_id`), no cada poll.
- Secretos en `.env`, nunca en git.
- Límite sugerido: máx. N suscripciones por guild (ej. 5 Twitch + 5 YouTube).
- Módulo apagado → no enviar aunque queden filas en la watchlist.

### Decisiones pendientes antes de codear

1. ¿Canal propio `social_channel` o reutilizar `announcements`? → **recomendado: propio**.
2. ¿v1 solo Twitch o Twitch + YouTube juntos?
3. ¿Mencionar un rol al anunciar? (sí / no / después).
4. ¿Máximo de suscripciones por servidor?

### Estado

**Solo plan documentado en su momento.** Implementación completada el
2026-07-17 — ver entrada siguiente en esta bitácora.
Fuente de producto: `ideas/analisis-ideas.txt` §1.

---

## 2026-07-17 — Módulo `social` implementado (Twitch / YouTube / Kick)

### Contexto

Continuación del plan del 2026-07-16 (entrada anterior en esta bitácora).
En la sesión previa se había empezado la infraestructura (DB / config /
`modules.json` / admin parcial) y se cortó la conversación. Esta sesión
**completó e implementó** el módulo: helpers de API, cog con comandos slash,
polling global, dedupe en SQLite y registro de credenciales.

Fuente de producto: `ideas/analisis-ideas.txt` §1 (“Anuncios de redes”).
Encaje: watchlist por guild (como zKill) + tarea periódica → canal (como
`events_eve`), con dedupe persistente (mejora respecto a `seen_links` en memoria).

### Decisiones cerradas (antes pendientes)

| Tema | Decisión |
|------|----------|
| Canal destino | Propio: `GuildConfig.social_channel` (no reutilizar `announcements`) |
| Plataformas v1 | Twitch + YouTube + **Kick** juntos |
| Mención de rol | Después (no en v1) |
| Límite | 5 suscripciones **por plataforma** y por guild (`SOCIAL_MAX_PER_PLATFORM = 5`) |
| Watchlist | SQLite por guild vía `/social … add`; **nunca** nicks/URLs de creadores en `.env` |
| `.env` | Solo Client ID/Secret (o API key) de las **apps del bot** |
| Twitch fase A/B | Solo polling Helix (fase A). EventSub queda pendiente |
| YouTube | RSS primero; Data API v3 opcional solo para resolver `@handle` |

### Inventario de archivos tocados

#### Archivos nuevos

| Archivo | Rol |
|---------|-----|
| `proyecto-luna/cogs/social.py` | Cog `Social` (GroupCog): comandos + loops de polling + embeds |
| `proyecto-luna/utils/twitch_api.py` | App token Helix, resolver login, `GET /streams` en batch |
| `proyecto-luna/utils/youtube_rss.py` | RSS Atom del canal, scrape/`@handle`, seed de video IDs |
| `proyecto-luna/utils/kick_api.py` | App token Kick, resolver slug, livestreams por user id |

#### Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `proyecto-luna/database.py` | Columna `GuildConfig.social_channel`; modelos `SocialSubscription`, `SocialSeen`; helpers CRUD + `is_social_seen` / `mark_social_seen`; migración `ALTER TABLE` para `social_channel`; constante `SOCIAL_MAX_PER_PLATFORM` |
| `proyecto-luna/config.py` | `TWITCH_CLIENT_ID/SECRET`, `KICK_CLIENT_ID/SECRET`, `YOUTUBE_API_KEY` (opcional); `MODULE_EXTENSIONS["social"] = "cogs.social"` |
| `proyecto-luna/modules.json` | Entrada `"social": { "enabled": true, "category": "entretenimiento" }` |
| `proyecto-luna/utils/command_sync.py` | `MODULE_COG_NAMES["social"] = ["Social"]`; fix GroupCog: al desactivar módulo también se quita `cog.app_command` (antes `get_app_commands()` devolvía `[]` y `/social` seguía visible) |
| `proyecto-luna/cogs/admin.py` | Select UI + `/config channel` choice + key_map + `/config show` field para `social` → `social_channel` |
| `proyecto-luna/.env` | Placeholders de keys sociales (no commitear este archivo) |
| `documentacion/historial/bitacora.md` | Esta entrada |

No se tocó `main.py`: el módulo se carga solo vía `modules.json` + `MODULE_EXTENSIONS`.

### Modelos de datos (SQLite / `bot.db`)

**`GuildConfig.social_channel`** (`BIGINT`, nullable)
Canal de Discord donde se publican las alertas de este guild.

**`social_subscriptions`** (`SocialSubscription`)

| Columna | Uso |
|---------|-----|
| `guild_id` | Servidor dueño de la suscripción |
| `platform` | `twitch` \| `youtube` \| `kick` |
| `external_id` | ID estable (Helix user_id, `UC…`, Kick broadcaster_user_id) |
| `display_name` | Nombre para mostrar en listados |
| `login_or_slug` | Nick/slug para URLs de embeds |
| Unique | `(guild_id, platform, external_id)` |

**`social_seen`** (`SocialSeen`)

| Columna | Uso |
|---------|-----|
| `guild_id`, `platform`, `event_id` | Dedupe por servidor |
| `seen_at` | Timestamp |
| Unique | `(guild_id, platform, event_id)` |

Ejemplos de `event_id`:
- Twitch: `stream:<stream_id>`
- YouTube: `video:<videoId>`
- Kick: `kick_stream:<id>` (uuid o `user_id:start_time` en fallback)

### Comandos slash (grupo `/social`)

Permisos: administrador del servidor. Check de módulo: `check_module_enabled(..., "social")`.

| Comando | Descripción |
|---------|-------------|
| `/social channel set` | Canal de alertas + rol opcional para `{rol}` |
| `/social channel view` | Muestra canal y rol |
| `/social status` | Módulo ON/OFF, canal, rol, conteos, estado de keys |
| `/social media add` | Añade canal: `plataforma` (choices) + `canal` + `mensaje` opcional |
| `/social media remove` | Quita canal por plataforma + nick/URL |
| `/social media list` | Lista (filtro opcional por plataforma) |

Alternativa de canal: `/config channel` → “Canal de redes sociales” (mismo campo DB).

Los antiguos `/social twitch|youtube|kick …` se **reemplazaron** por `/social media …`
(un solo flujo con choices de plataforma).

### Plantillas de mensaje (`custom_message`)

Columna `SocialSubscription.custom_message` (TEXT, nullable). Si es NULL → plantilla
por defecto según plataforma:

| Plataforma | Default |
|------------|---------|
| Twitch / Kick | `{rol} {nombre} está en vivo — {url}` |
| YouTube | `{rol} {nombre} subió un video nuevo — {url}` |

Variables al publicar:

| Variable | Valor |
|----------|-------|
| `{rol}` | Mención del rol de `GuildConfig.social_role` (si no hay, se omite sin hueco) |
| `{nombre}` | Nombre del creador |
| `{plataforma}` | Twitch / YouTube / Kick |
| `{url}` | Link al stream o vídeo |
| `{juego}` | Juego/categoría (Twitch/Kick); vacío en YouTube |

El parámetro `mensaje` de `/social media add` tiene **autocomplete** que sugiere
variables y plantillas por defecto (choices de Discord limitan value a 100 chars;
el texto libre del usuario puede ser más largo, hasta 500 en DB).

El aviso se envía como `content` (plantilla renderizada) + embed enriquecido.

### Runtime (polling)

Un solo loop global por plataforma (no un loop por guild), como zKill:

```
cada ~2.5 min (Twitch + Kick) / ~8 min (YouTube)
  → unión de external_ids de todos los guilds
  → consulta Helix / Kick API / RSS YouTube (batch donde aplica)
  → por cada evento nuevo y por cada guild suscrito:
        si módulo social ON + social_channel OK + event_id no en SocialSeen
          → embed → mark_social_seen
```

**Seed al añadir:** si el streamer ya está en vivo o el canal de YouTube ya tiene
vídeos, se marcan como vistos **sin anunciar**, para no spamear al suscribir.

**Spam al reiniciar:** `SocialSeen` persiste en SQLite (a diferencia de
`events_eve.seen_links` en memoria).

### Credenciales (`.env` del bot)

| Plataforma | Variables | Obligatoria | Dónde crear |
|------------|-----------|-------------|-------------|
| Twitch | `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` | Sí para Twitch | https://dev.twitch.tv/console |
| Kick | `KICK_CLIENT_ID`, `KICK_CLIENT_SECRET` | Sí para Kick | https://kick.com/settings/developer |
| YouTube | `YOUTUBE_API_KEY` | No | Google Cloud Console (Data API v3); RSS funciona sin ella |

Importante: las **cuentas a vigilar no van en `.env`**. Cada comunidad las
añade sola con `/social … add`.

### Cómo activar / probar

1. Rellenar keys Twitch (y Kick si aplica) en `proyecto-luna/.env`.
2. Reiniciar el bot (`systemctl restart lunabot` en Oracle, o proceso local).
3. En el servidor Discord: activar módulo si hace falta (`/togglemodulo social`).
4. `/social channel set #canal-alertas [@rol]`.
5. `/social media add plataforma:YouTube canal:@lial97 mensaje:{rol} {nombre} acaba de subir…`
6. Comprobar `/social status` y `/social media list`.
7. Reiniciar el bot y verificar que **no** re-anuncia el mismo stream/vídeo.

### Pendiente opcional (no hecho)

- EventSub Twitch `stream.online` (fase B; necesita URL HTTPS pública)
- Editar plantilla de una suscripción ya existente (`/social media edit`)
- Filtros solo-live vs VOD
- Actualizar `contexto/contexto-proyecto.txt` y manual de usuario cuando se
  despliegue a producción

### Estado

Implementado en código local (archivos nuevos + diffs listados arriba),
incluyendo plantillas personalizadas y `/social media` unificado (2026-07-17).
Pendiente de commit/deploy a Oracle y de rellenar keys reales en `.env`.
Módulo `social` aparece con `enabled: true` en `modules.json`.

---

## 2026-07-17 (bis) — Plantillas personalizadas + `/social media`

### Qué cambió respecto a la entrada anterior del mismo día

| Antes | Ahora |
|-------|-------|
| `/social twitch\|youtube\|kick add\|remove\|list` | `/social media add\|remove\|list` con `plataforma` (choices) |
| Solo embed, sin texto custom | `content` desde plantilla + embed |
| Sin rol de mención | `GuildConfig.social_role` vía `/social channel set … rol:` |
| — | `SocialSubscription.custom_message` + autocomplete de variables |

### Archivos tocados en este incremento

| Archivo | Cambio |
|---------|--------|
| `database.py` | `social_role`, `custom_message`; migraciones ALTER; `add_social_subscription(..., custom_message=)` |
| `cogs/social.py` | Grupo `media`, `render_social_message`, autocomplete, announce con content |
| `cogs/admin.py` | `/config show` muestra rol de alertas sociales |
| `bitacora.md` | Esta nota |

### Ejemplo

```
/social media add plataforma:YouTube canal:https://www.youtube.com/@lial97 mensaje:{rol} {nombre} acaba de subir un video nuevo
```

---

## 2026-07-17 (ter) — YouTube: pegar link del canal (resolución fiable)

### Motivo

Quien no sabe de informática no debería tener que sacar el ID `UC…` a mano.
`/social media add` ya aceptaba URL/`@handle`, pero el scrape usaba un regex
genérico `UC…` que podía devolver IDs basura.

### Cambio

| Pieza | Qué hace ahora |
|-------|----------------|
| `youtube_rss._scrape_channel_id` | Prioriza `feeds/videos.xml?channel_id=UC…` del HTML (link `rss+xml`); sin fallback genérico |
| `youtube_rss.resolve_channel` | Tras resolver, exige que el feed RSS responda (título o vídeos) |
| `/social media add` → `canal` | Texto de ayuda: “Pega el link… el bot lo resuelve solo” |
| `documentacion/usuario/agregar-canal-youtube.md` | Instructivo: pegar link primero; ver código fuente solo como plan B |

Uso normal:

```
/social media add plataforma:YouTube canal:https://www.youtube.com/@TuUsuario
```

---

*Última actualización: 21 de julio de 2026 — `format_isk` abrevia M/B en precios y kills + fix `rapidfuzz` en `pyproject.toml`.*

