# Bitácora de Versiones — Luna Bot

Registro cronológico de cambios. Los números de versión son informativos
(el proyecto no publica releases formales todavía) — lo importante es el orden
y el contenido de cada entrada.

Complementa a `bitacora.md` (detalle día a día).

---

## v0.8.0 — Sync por guild, donate y pulido de módulos (actual)

### Añadido
- Módulo `donate`: comando `/donate` con link de PayPal (`PAYPAL_DONATE_URL`).
- `utils/command_sync.py`: `clear_global_commands()` + `sync_guild_commands()`
  para que cada servidor solo vea los comandos de sus módulos activos.

### Cambiado
- Los slash commands **ya no se registran como globales** en Discord. Al
  arrancar se borran los globales y se sincroniza por guild. Motivo: Discord
  muestra la unión global + guild, y módulos apagados seguían apareciendo en `/`.
- `/sync` sin parámetros: borra globales + re-sync de todos los servidores
  (emergencia). Con `guild_id`: solo ese servidor.
- Quitados `enable`/`disable` redundantes dentro de welcome, prestige y lunagg —
  el interruptor canónico es `/togglemodulo` / `/config module`.

### Operaciones
- En Oracle Cloud, la música (YouTube) requiere cookies de cuenta dedicada +
  `deno` + descarga a archivo temporal (ver guía de mantenimiento).

---

## v0.7.0 — Fase 2: Ayuda dinámica y pulido de UX

### Añadido
- `/ayuda` reescrito para ser **100% dinámico**: se genera recorriendo los
  comandos realmente registrados en el bot, incluyendo subcomandos anidados
  (`/ayuda zkill corporacion` ahora funciona). Antes era una lista escrita a
  mano que ya estaba desactualizada.
- Autocompletado al escribir `/ayuda <tab>`.
- `/modulos` ahora muestra una descripción corta de qué hace cada módulo,
  no solo su categoría.
- Autocompletado en `/togglemodulo` y `/recargar` (antes eran campos de texto
  libre sin ninguna pista de qué módulos existen).
- Música: nuevo comando `/resume`, y `/queue` renombrado a `/playlist` (nombre
  más congruente con su función).

### Cambiado
- Música: `/stop` ahora **pausa** la reproducción en vez de detenerla y borrar
  la cola. `/resume` retoma exactamente por donde iba (usa el pause/resume
  nativo de discord.py, no hace falta re-buscar ni re-descargar nada).
- `/skip` ahora también funciona si la reproducción está en pausa.

### Corregido
- `pyproject.toml` no declaraba `pytesseract` ni `Pillow` como dependencias,
  pese a que `automod_service.py` las usa para el OCR de imágenes. Esto hacía
  que `uv sync` (el método de instalación recomendado) dejara el OCR roto.
  `uv.lock` regenerado con las dependencias correctas.

---

## v0.6.0 — Corrección de bugs post-integración de LunaGG

### Corregido
- **Rol de inactividad no se quitaba al volver a escribir**: antes solo se
  quitaba en el ciclo automático de 24h. Ahora se quita al instante en cuanto
  el miembro envía un mensaje.
- **`/precio` completamente roto**: CCP eliminó el endpoint público `/search/`
  de ESI. Reemplazado por `/universe/ids/`, con dos detalles no evidentes:
  requiere un array JSON crudo como body (no `{"names": [...]}"`, pese a lo que
  sugiere la documentación), y exige coincidencia exacta de nombre (se agregó
  un reintento automático con `Title Case`).
- **Formato de valores ISK mostraba guion bajo en vez de coma** (`10_000.00`
  en vez de `10,000.00`) — bug literal en `utils/helpers.py`, una línea de
  reemplazo de caracteres mal pensada.

---

## v0.5.0 — Integración de LunaGG (LoL / TFT / PUBG)

### Añadido
- Nuevo módulo `lunagg`: comandos `/lol`, `/tft`, `/pubg` para consultar
  perfiles (rango, KDA, winrate) usando las APIs oficiales de Riot Games y PUBG.
- Se evaluó agregar Valorant, CS2 y Roblox — descartados: Valorant requiere
  aprobación de Riot + login OAuth por jugador; CS2 no tiene API pública de
  rango competitivo; Roblox no tiene el concepto de rango/KDA/winrate.
- Variables de entorno nuevas: `RIOT_API_KEY`, `PUBG_API_KEY`.

---

## v0.4.0 — La saga de zKill: de Websocket a R2Z2

Tres mecanismos distintos se probaron para recibir killmails en tiempo real,
documentado aquí porque el motivo de cada cambio es importante si se vuelve a
tocar este código.

### v0.4.1 — Websocket (descartado)
- Implementación inicial vía `wss://zkillboard.com/websocket/`.
- **Problema real:** Cloudflare bloqueaba la conexión con 403 por *fingerprint*
  de cliente no-navegador — problema documentado también por otros proyectos
  de terceros, no exclusivo de este bot. No se resolvía agregando headers.

### v0.4.2 — RedisQ (descartado)
- Cambio a `zkillredisq.stream` (HTTP long-polling en vez de websocket).
- **Problema real:** el servicio fue dado de baja de verdad por zKillboard
  (repositorio oficial `zKillboard/RedisQ` marcado como archivado en GitHub).
  El dominio dejó de resolver a una IP real.

### v0.4.3 — R2Z2 (mecanismo actual)
- Cambio a `https://r2z2.zkillboard.com/ephemeral/`, el reemplazo oficial
  vigente. Funciona por secuencia numérica global, sin queueID ni sesión.
- **Bug encontrado tras el cambio:** las notificaciones no llegaban pese a
  configurar corps/alianzas correctamente. Causa: los campos del killmail
  (`victim`, `attackers`, etc.) vienen anidados bajo la clave `"esi"` del JSON,
  no en la raíz — el código buscaba en el lugar equivocado. Corregido.

### Corregido (aplica a las 3 versiones)
- `self.bot.loop.create_task(...)` en el constructor del cog fallaba porque
  `bot.loop` no existe todavía en el momento en que `main.py` carga las
  extensiones (eso ocurre antes de `bot.start()`). Cambiado a `cog_load()` +
  `asyncio.create_task(...)`.
- Se agregó `BOT_USER_AGENT` configurable — zKillboard exige un User-Agent
  identificable en cada request o puede bloquear con 403.
- Backoff exponencial en reconexiones fallidas para no agravar bloqueos
  temporales por exceso de reintentos.

---

## v0.3.0 — Restructuración: módulo unificado `eve_online`

### Cambiado
- `zkill`, `prices`, `events_eve` y `fit_advisor` (antes 4 entradas
  independientes en `modules.json`) se fusionaron en un solo módulo
  `eve_online`, activable/desactivable como conjunto.
- `/config show` ahora es condicional: si `eve_online` está desactivado, no
  muestra ningún campo relacionado (antes mostraba "zKill Valor Mín." aunque
  zkill estuviera apagado). El mismo principio aplica a otros módulos
  opcionales (AutoMod, bienvenida).
- Comandos de zKill normalizados bajo el grupo `/zkill` (`/zkill corporacion`,
  `/zkill alianza`) — antes `/corporacion` y `/alianza` eran comandos sueltos
  en la raíz, inconsistentes con el resto (`/zkill add_char`, `/zkill list`).

---

## v0.2.0 — Auditoría inicial y corrección de bugs críticos

### Corregido
- **Comandos duplicados en el selector `/`**: causado por `/sync <guild_id>`,
  que crea una copia local de comandos por servidor, independiente de la copia
  global. Se agregó `/limpiarsync` para revertirlo.
- **Hueco de seguridad en comandos de moderación**: `/kick`, `/ban`, `/timeout`,
  `/warn`, `/purge`, etc. solo tenían `@app_commands.default_permissions(...)`
  (un valor por defecto de la UI de Discord, no una validación real). Se agregó
  `@app_commands.checks.has_permissions(...)` a los 14 comandos afectados.
- **AutoMod borraba enlaces legítimos de YouTube**: la whitelist personalizada
  de un servidor reemplazaba por completo la whitelist por defecto en cuanto
  tenía una sola entrada propia, en vez de sumarse a ella.
- **Música**: `/play` fallaba con "Unknown interaction" cuando la búsqueda en
  YouTube tardaba más de 3 segundos. Corregido con `defer()` + `followup.send()`.
- Corrección de documentación: una nota anterior afirmaba que RedisQ había
  cerrado en julio 2026 por "cierre del servicio antiguo" — esto era falso en
  ese momento (más adelante, en v0.4.2, sí se confirmó el cierre real).

---

## v0.1.0 — Concepción del proyecto

Lista original de funciones planeadas para el bot de Discord de la comunidad
Hijos de la Luna (EVE Online):

1. Notificaciones de bajas vía zKillboard.
2. Consulta de precios de mercado de EVE en tiempo real.
3. Rol automático de inactividad tras 90 días sin actividad.
4. Reproducción de música de YouTube.
5. Comando de timestamps de Discord.
6. Consejero de fits basado en IA.
7. Notificaciones de eventos/comunicados oficiales de EVE Online.
8. Moderación anti-spam y gestión de usuarios.
9. Mensaje de bienvenida automático con instrucciones de presentación.
10. Sistema de prestigio con penalizaciones y ban automático en -10 puntos.

Todas estas funciones ya están implementadas a la fecha de esta vitácora.
