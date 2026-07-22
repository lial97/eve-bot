# Arquitectura del Proyecto — Luna Bot

> Documento verificado contra el código fuente real (no reescrito desde la versión anterior).
> Última revisión: julio 2026 (sync por guild, módulo donate, módulo social).

## 1. Visión general

Luna Bot es un bot de Discord modular para la comunidad **Hijos de la Luna** en EVE Online.
Combina moderación, gestión de comunidad, música, utilidades de EVE Online y perfiles de
otros juegos (LoL/TFT/PUBG), todo activable/desactivable por módulos independientes.

**Importante:** el bot usa **exclusivamente slash commands** (`/comando`). No existen
comandos de prefijo `!` en el código — cualquier documentación anterior que los mencione
está desactualizada.

## 2. Estructura de archivos

```
eve-bot/
├── proyecto-luna/           # Código fuente principal
│   ├── main.py               # Arranque del bot
│   ├── config.py             # Configuración central desde .env
│   ├── database.py           # Modelos y persistencia (SQLAlchemy + SQLite)
│   ├── modules.json          # Activa/desactiva módulos (carga global)
│   ├── bot.db                # Base de datos SQLite (se genera sola)
│   ├── .env                  # Variables de entorno (NO subir a git)
│   ├── cogs/                 # Un archivo/carpeta por módulo
│   │   ├── admin.py
│   │   ├── welcome.py
│   │   ├── moderation.py
│   │   ├── roles.py
│   │   ├── prestige.py
│   │   ├── timestamps.py
│   │   ├── music.py
│   │   ├── autorole.py
│   │   ├── lunaGG.py
│   │   ├── social.py          # Alertas Twitch / YouTube / Kick
│   │   └── eve_online/        # Paquete: agrupa todo lo de EVE Online
│   │       ├── __init__.py
│   │       ├── zkill.py
│   │       ├── prices.py
│   │       ├── events_eve.py
│   │       └── fit_advisor.py
│   ├── services/              # Lógica reusable entre cogs
│   │   ├── automod_service.py
│   │   ├── autorole_service.py
│   │   ├── logging_service.py
│   │   └── prestige_service.py
│   └── utils/                 # Helpers y clientes de APIs externas
│       ├── command_sync.py    # clear_global_commands + sync por guild
│       ├── checks.py          # check_module_enabled por servidor
│       ├── eve_api.py         # ESI (EVE) + R2Z2 (zKillboard)
│       ├── riot_api.py        # Riot Games API (LoL/TFT)
│       ├── pubg_api.py        # PUBG API
│       ├── twitch_api.py      # Twitch Helix (usado por cogs/social.py)
│       ├── kick_api.py        # Kick Public API (usado por cogs/social.py)
│       ├── youtube_rss.py     # YouTube vía RSS (usado por cogs/social.py)
│       └── helpers.py
├── documentacion/             # Guías (ver documentacion/README.md)
├── pyproject.toml / uv.lock   # Dependencias (gestor uv)
└── requerimientos.txt         # Dependencias (pip tradicional)
```

## 3. Flujo de inicialización (`main.py`)

1. Crea la base de datos SQLite si no existe (`init_db()`).
2. Lee `modules.json` para saber qué módulos se cargan al arrancar (`enabled: true`).
3. Por cada módulo activo en ese archivo, carga la extensión usando la ruta
   definida en `MODULE_EXTENSIONS` (`config.py`).
4. Conecta el bot a Discord con `DISCORD_TOKEN`.
5. En `on_ready()`:
   - Elimina **todos** los slash commands globales de Discord
     (`clear_global_commands` en `utils/command_sync.py`), vía API HTTP, sin
     vaciar el árbol en memoria.
   - Por cada servidor, registra solo los comandos de los módulos activos en
     **ese** servidor (`sync_guild_commands`).
6. En `on_guild_join()`, sincroniza comandos filtrados para el servidor nuevo.

### Por qué no se usa sync global

Discord muestra en el autocompletado de `/` la **unión** de comandos globales +
comandos por servidor. Si quedaban registros globales, los comandos de un módulo
apagado en un guild seguían apareciendo. Por eso el bot **no registra comandos
globales**: viven en memoria (para poder copiarlos por guild) y en Discord solo
existen como comandos por servidor.

Un módulo apagado en `modules.json` **no se carga** y no registra comandos.
Además, por servidor, `/togglemodulo` / `/config module` filtran qué comandos
sube cada guild (tabla `guild_modules` + `is_module_enabled`).

## 4. Módulos y su función

| Módulo (`modules.json`) | Cog(s) | Función |
|---|---|---|
| `admin` | `Admin` | `/ayuda`, `/config`, `/modulos`, `/recargar`, `/togglemodulo`, `/sync`, `/limpiarsync`, `/estado`, `/donate`, `/report` |
| `welcome` | `Welcome` | Mensaje de bienvenida automático y configurable (`/welcome ...`) |
| `moderation` | `Moderation` | Kick/ban/timeout/warn/verify + AutoMod por puntaje de riesgo (texto e imágenes vía OCR) |
| `roles` | `Roles` | Rol automático de inactividad (`/inactividad` fuerza la revisión) |
| `prestige` | `PrestigeCog` | Sistema de puntos de prestigio y ranking |
| `timestamps` | `Timestamps` | Generador de timestamps con formato de Discord |
| `music` | `Music` | Reproducción de audio de YouTube (`/play`, `/stop`, `/resume`, `/playlist`...) |
| `eve_online` | `Zkill`, `Prices`, `EventsEve`, `FitAdvisor` | Todo lo relacionado con EVE Online, unificado en un solo módulo activable |
| `autorole` | `AutoRole` | Asigna un rol automáticamente a nuevos miembros |
| `lunagg` | `LunaGG` | Perfiles de LoL/TFT/PUBG estilo OP.GG (`/lol`, `/tft`, `/pubg`) |
| `social` | `Social` | Alertas de Twitch/YouTube/Kick por servidor (`/social channel`, `/social media`, `/social status`) |

`/donate` y `/report` no tienen módulo propio: viven directo en el cog `Admin`
(no en `modules.json`) a propósito, para que ningún admin de servidor los
pueda apagar con `/togglemodulo` — `Admin` es el único cog que no tiene
`interaction_check`/gating por módulo en ninguno de sus comandos.

### Por qué `eve_online` agrupa 4 cogs

Antes `zkill`, `prices`, `events_eve` y `fit_advisor` eran 4 entradas independientes en
`modules.json`. Se fusionaron en un solo módulo `eve_online` para que activar/desactivar
"todo lo de EVE" sea una sola acción, y para que `/config show` no muestre campos de
zKill si el conjunto está desactivado (antes mostraba "zKill Valor Mín." aunque zkill
estuviera apagado).

## 5. `zKill` — cómo recibe killmails realmente

Esto cambió dos veces durante el desarrollo, documentado aquí para que quede claro:

1. **Primer intento: Websocket** (`wss://zkillboard.com/websocket/`) — descartado.
   Cloudflare bloqueaba las conexiones por *fingerprint* de cliente no-navegador,
   un problema documentado también por otros proyectos de terceros, no exclusivo
   de este bot.
2. **Segundo intento: RedisQ** (`zkillredisq.stream`) — descartado. El servicio fue
   dado de baja por zKillboard (repositorio oficial archivado en GitHub).
3. **Mecanismo actual: R2Z2** (`https://r2z2.zkillboard.com/ephemeral/`) — el
   reemplazo oficial y vigente. Funciona por secuencia numérica global, no por
   sesión/queueID:
   - `GET .../sequence.json` → número de secuencia más reciente.
   - `GET .../{N}.json` → killmail de esa secuencia (200), o 404 si aún no existe.
   - El bot itera incrementando `N`, con backoff exponencial ante errores.
   - Los datos de la killmail vienen anidados bajo la clave `"esi"` del JSON (no en
     la raíz) — detalle importante si se toca este código de nuevo.

El bot recibe **todos** los killmails del juego (no solo los de la corp/alianza
vigilada) y filtra del lado del cliente contra la watchlist guardada en la base de
datos (`/zkill corporacion`, `/zkill alianza`, `/zkill add_char`).

## 6. `/precio` — cómo busca items en EVE (ESI)

El endpoint público `/search/` de ESI fue **eliminado** por CCP. El reemplazo es
`POST /universe/ids/`, con dos detalles no evidentes en la documentación oficial:

- El body debe ser un **array JSON crudo** (`["Hawk"]`), no un objeto
  (`{"names": ["Hawk"]}"`) — este último devuelve error pese a parecer correcto según
  el swagger.
- Requiere coincidencia **exacta** de nombre (no hace *fuzzy search* como el viejo
  `/search/`). El bot reintenta automáticamente con `Title Case` si la búsqueda tal
  cual no encuentra nada, para cubrir el caso típico de escribir todo en minúsculas.

## 7. Identificación ante APIs externas (`BOT_USER_AGENT`)

zKillboard **exige** un header `User-Agent` identificable en cada request (REST y,
en su momento, websocket) — sin esto, su protección puede devolver 403. Todas las
llamadas a ESI y zKillboard en `utils/eve_api.py` mandan este header, configurable
en `.env` vía `BOT_USER_AGENT`. Debe contener un contacto real (email o servidor de
Discord), no un valor genérico.

## 8. `/ayuda` — sistema de ayuda dinámico

`/ayuda` **no es una lista escrita a mano**. Se genera en cada llamada recorriendo
`bot.tree.walk_commands()`, que incluye subcomandos anidados (ej. `zkill corporacion`).
Ventajas de este diseño:

- Nunca queda desactualizado: si se agrega o quita un comando, `/ayuda` lo refleja
  sin tocar el archivo de ayuda.
- Como los módulos desactivados nunca registran comandos, `/ayuda` solo muestra lo
  que está activo en ese momento.
- Soporta autocompletado (`/ayuda <tab>`) y búsqueda de subcomandos
  (`/ayuda zkill corporacion`).

Los comandos se agrupan por el cog (clase Python) al que pertenecen, con nombres
legibles definidos en `Admin.COG_LABELS`.

## 9. Persistencia (`database.py`)

Motor: SQLite vía SQLAlchemy, archivo único `bot.db` en `proyecto-luna/`.

### Modelos principales

- `GuildConfig`: configuración por servidor (canales, roles, umbrales de AutoMod,
  filtros de zKill).
- `Prestige`: puntos de prestigio por usuario y servidor.
- `MemberActivity`: última actividad (`last_active`) de cada miembro, usada para
  el rol de inactividad.
- Watchlist de zKill (corporaciones/alianzas/personajes por servidor).
- Warnings de moderación, listas de whitelist/blacklist de AutoMod.

**Nota de producción:** `bot.db` es un único archivo local. No hay respaldo
automático — si la máquina donde corre el bot se pierde, se pierde también toda
la configuración, warnings, prestigio y watchlists. Ver
[`guia-instalacion.md`](guia-instalacion.md)
para recomendaciones de respaldo.

## 10. AutoMod — cómo puntúa mensajes

`services/automod_service.py` analiza cada mensaje (texto y, si trae imagen adjunta,
también el texto de la imagen vía OCR con Tesseract) y suma puntos por regla
detectada (dominio no confiable, acortador de links, menciones masivas, palabras de
scam, etc.). Umbrales configurables con `/config automod_setup`:

- `warn_threshold`: a partir de qué puntaje se advierte.
- `delete_threshold`: a partir de qué puntaje se borra el mensaje.
- `timeout_threshold`: a partir de qué puntaje se aplica timeout automático.

**Importante:** la whitelist/blacklist personalizada de cada servidor **se suma** a
las listas por defecto (`youtube.com`, `zkillboard.com`, `eveonline.com`, etc.), no
las reemplaza. Esto se corrigió porque antes, en cuanto un servidor tenía una sola
entrada personalizada, perdía la protección de los dominios por defecto.

## 11. Permisos de comandos

Todos los comandos administrativos/destructivos (`/kick`, `/ban`, `/timeout`,
`/warn`, `/purge`, `/sync`, etc.) llevan **dos** capas de permisos:

- `@app_commands.default_permissions(...)`: valor por defecto en la UI de Discord
  (un admin del servidor puede cambiarlo).
- `@app_commands.checks.has_permissions(...)`: validación real en el código,
  independiente de lo que un admin del servidor haya configurado en Discord.

La segunda capa es la que realmente protege el comando — la primera es solo una
sugerencia visual para Discord.

## 12. Asincronía y tareas de fondo

- `@commands.Cog.listener()` para eventos de Discord (`on_message`, `on_member_join`...).
- `@tasks.loop(...)` para tareas periódicas.
- `await bot.wait_until_ready()` antes de iniciar cualquier tarea recurrente.
- Las tareas que abren su propia conexión de red (como zKill) se inician en
  `cog_load()` usando `asyncio.create_task(...)`, **no** `bot.loop.create_task(...)`
  — `bot.loop` no existe todavía en el momento en que `main.py` carga las
  extensiones (eso ocurre antes de `bot.start()`), así que usar `bot.loop` ahí
  lanza una excepción silenciosa que main.py atrapa sin mostrar detalle.

Tareas periódicas activas:

- `Roles.check_inactivity`: revisa inactividad cada 24 horas (además, el rol se
  quita al instante en cuanto el miembro vuelve a escribir, sin esperar el ciclo).
- `Zkill.run_killstream`: iteración continua sobre R2Z2 (no es un `tasks.loop`,
  es un bucle infinito con backoff propio).
- `EventsEve.check_news`: revisa noticias oficiales de EVE cada 6 horas.

## 13. Integraciones externas — resumen

| Servicio | Uso | Requiere API key |
|---|---|---|
| ESI (EVE Online) | Precios de mercado, resolución de nombres de items | No |
| zKillboard (R2Z2) | Notificaciones de killmails | No (solo User-Agent) |
| Riot Games API | Perfiles de LoL/TFT | Sí (`RIOT_API_KEY`) |
| PUBG API | Perfiles de PUBG | Sí (`PUBG_API_KEY`) |
| Anthropic (Claude) | Asesor de fits de EVE | Sí (`ANTHROPIC_API_KEY`) |
| Twitch Helix | Alertas de streams en vivo | Sí (`TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET`) |
| Kick Public API | Alertas de streams en vivo | Sí (`KICK_CLIENT_ID`, `KICK_CLIENT_SECRET`) |
| YouTube (RSS + Data API v3) | Alertas de vídeos nuevos | No (RSS funciona sin key; `YOUTUBE_API_KEY` solo ayuda a resolver `@handles`) |

## 14. Consideraciones de despliegue

- Ejecutar siempre desde la raíz del repositorio (`eve-bot/`), no desde dentro de
  `proyecto-luna/` (salvo que el servicio systemd use `WorkingDirectory` apuntando
  a `proyecto-luna/` y ejecute `main.py` directamente — ver guía de mantenimiento).
- Nunca subir `.env` ni `bot.db` a un repositorio público.
- Si se modifica `modules.json`, reiniciar el bot (controla qué cogs se cargan al
  arrancar). Activar/desactivar por servidor se hace con `/togglemodulo` o
  `/config module` y dispara sync por guild en caliente.
- Si se agrega un módulo nuevo, registrarlo en `MODULE_EXTENSIONS` (`config.py`),
  en `modules.json`, y en `MODULE_COG_NAMES` (`utils/command_sync.py`).
- En producción con música (YouTube en IP de datacenter), hace falta `cookies.txt`
  y `deno` — ver [`../operaciones/guia-mantenimiento-bot.md`](../operaciones/guia-mantenimiento-bot.md).

## 15. Flujo de datos típico

1. El bot recibe un evento (mensaje, comando slash, nuevo miembro).
2. El cog correspondiente procesa el evento.
3. Si necesita datos persistentes, consulta `database.py`
   (`get_or_create_guild_config` / `update_guild_config` y helpers de cada tabla).
4. Si necesita datos externos, consulta un helper en `utils/` (ESI, R2Z2, Riot,
   PUBG, Twitch, Kick, YouTube RSS).
5. Responde en Discord y/o actualiza la base de datos.
