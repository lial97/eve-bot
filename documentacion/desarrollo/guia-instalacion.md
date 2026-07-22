# Guía de Instalación — Luna Bot

Guía paso a paso para dejar el bot corriendo desde cero. Para la lista completa de
requisitos, ver `requerimientos-sistema.md`. Índice de toda la documentación:
`../README.md`.

## Paso 1 — Instalar software del sistema

```bash
# Arch Linux / Omarchy
sudo pacman -S python ffmpeg tesseract tesseract-data-eng tesseract-data-spa sqlite

# Debian / Ubuntu
sudo apt install python3 python3-venv ffmpeg tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa sqlite3
```

Verifica que quedaron accesibles:

```bash
python3 --version   # 3.10 o superior
ffmpeg -version
tesseract --version
```

## Paso 2 — Obtener el código

Descomprime el proyecto o clónalo, de forma que quede así:

```
eve-bot/
├── proyecto-luna/
├── documentacion/
├── pyproject.toml
├── uv.lock
└── requerimientos.txt
```

Todos los comandos de esta guía se ejecutan desde la **raíz** (`eve-bot/`), no
desde dentro de `proyecto-luna/`.

## Paso 3 — Instalar dependencias de Python

### Opción A: con `uv` (recomendado, más rápido)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # si no tienes uv instalado
uv sync
```

### Opción B: con `pip` tradicional

```bash
python3 -m venv .venv
source .venv/bin/activate          # en Windows: .venv\Scripts\activate
pip install -r requerimientos.txt
```

## Paso 4 — Crear el bot en Discord

1. Ve a [discord.com/developers/applications](https://discord.com/developers/applications).
2. **New Application** → dale un nombre.
3. En la pestaña **Bot**:
   - **Reset Token** y copia el token (lo vas a necesitar en el paso 5). Guárdalo
     ya en algún lugar seguro — Discord no te lo vuelve a mostrar completo.
   - Activa **Message Content Intent** y **Server Members Intent** (interruptores
     en esta misma página — si no los activas aquí, el bot no va a recibir
     ciertos eventos aunque el código los pida).
   - Si planeas que otros inviten el bot a sus servidores, activa **Public Bot**.
4. En **OAuth2 → URL Generator**:
   - Scopes: `bot` y `applications.commands`.
   - Bot Permissions: los listados en `requerimientos-sistema.md` sección 4.
   - Copia la URL generada — es el link de invitación del bot.

## Paso 5 — Configurar el `.env`

Crea `proyecto-luna/.env` (no existe por defecto, ni se sube al repositorio). La
forma más simple es copiar la plantilla ya comentada:

```bash
cp proyecto-luna/.env.example proyecto-luna/.env
```

Y rellenar al menos lo obligatorio, más lo opcional que vayas a usar:

```env
# --- Obligatorio ---
DISCORD_TOKEN=el_token_que_copiaste_en_el_paso_4

# --- Identificación ante zKillboard/ESI (evita bloqueos 403) ---
BOT_USER_AGENT=LunaBot/1.0 (contacto: tu_email_o_link_de_discord)

# --- Canal donde te llegan los reportes de /report (opcional, pero /report
#     no funciona sin esto) — el ID de un canal de texto de TU servidor ---
REPORT_CHANNEL_ID=

# --- Reglas de moderación (opcional, valores por defecto razonables) ---
NEW_ACCOUNT_DAYS=7
INACTIVITY_DAYS=90

# --- EVE Online (opcional) ---
EVE_CORP_ID=tu_corp_id

# --- Fit Advisor (opcional, requiere cuenta de Anthropic) ---
ANTHROPIC_API_KEY=

# --- LunaGG: LoL/TFT (opcional) ---
RIOT_API_KEY=

# --- LunaGG: PUBG (opcional) ---
PUBG_API_KEY=

# --- Donaciones (comando /donate, siempre activo — opcional dejar el default) ---
PAYPAL_DONATE_URL=https://paypal.me/TU_LINK_AQUI

# --- Redes sociales: Twitch/Kick/YouTube (opcional, módulo social) ---
TWITCH_CLIENT_ID=
TWITCH_CLIENT_SECRET=
KICK_CLIENT_ID=
KICK_CLIENT_SECRET=
YOUTUBE_API_KEY=
```

Los canales y roles **no se configuran por `.env`** — no existen variables de
entorno para eso. Se asignan después, por servidor, desde Discord con
`/config channel` y `/config role` (paso 9).

### Cómo obtener cada API key opcional

**`ANTHROPIC_API_KEY`** (para `/fit`): consola de Anthropic → API Keys → crear
una nueva.

**`RIOT_API_KEY`** (para `/lol`, `/tft`): [developer.riotgames.com](https://developer.riotgames.com)
→ inicia sesión con tu cuenta de Riot → copia la "Development API Key" en el
dashboard. **Dura 24 horas** — para que no haya que regenerarla a mano cada día,
solicita una "Production Key" desde la misma web (proceso de aprobación de Riot,
puede tardar días).

**`PUBG_API_KEY`** (para `/pubg`): [developer.pubg.com](https://developer.pubg.com)
→ crear una app → esta key no expira.

**`TWITCH_CLIENT_ID` / `TWITCH_CLIENT_SECRET`** (para alertas de Twitch en el
módulo `social`): [dev.twitch.tv/console](https://dev.twitch.tv/console) → Registrar
aplicación.

**`KICK_CLIENT_ID` / `KICK_CLIENT_SECRET`** (para alertas de Kick): [kick.com/settings/developer](https://kick.com/settings/developer).

**`YOUTUBE_API_KEY`** (opcional, módulo `social`): las alertas de YouTube
funcionan sin esta key (usan RSS); solo ayuda a resolver `@handles` si el scrape
del canal falla. Se obtiene en Google Cloud Console (Data API v3).

## Paso 6 — Revisar `modules.json`

Decide qué módulos quieres activos desde el arranque. Por defecto, todos vienen
en `true` salvo los que dependan de una API key que aún no tengas configurada
(en ese caso, actívalos cuando la tengas lista).

```json
{
  "modules": {
    "admin": { "enabled": true },
    "welcome": { "enabled": true },
    "moderation": { "enabled": true },
    "roles": { "enabled": true },
    "prestige": { "enabled": true },
    "timestamps": { "enabled": true },
    "music": { "enabled": true },
    "eve_online": { "enabled": true },
    "autorole": { "enabled": true },
    "lunagg": { "enabled": false },
    "social": { "enabled": false }
  }
}
```

`modules.json` controla qué cogs se **cargan al arrancar**. Activar o desactivar
un módulo **por servidor** se hace después con `/togglemodulo` (sincroniza los
slash commands de ese guild al momento).

`/donate` y `/report` no aparecen acá — viven dentro del módulo `admin`
(siempre cargado) y no se pueden desactivar por servidor.

## Paso 7 — Arrancar el bot

```bash
# Con uv
uv run python proyecto-luna/main.py

# Con venv activado
python proyecto-luna/main.py
```

Deberías ver en la terminal, en orden:

```
INFO:root:Cargado módulo: admin
INFO:root:Cargado módulo: welcome
...
INFO:discord.client:logging in using static token
INFO:discord.gateway:Shard ID None has connected to Gateway
INFO:root:Bot conectado como TuBot#1234
INFO:root:Comandos globales eliminados de Discord: N
INFO:root:Comandos filtrados por módulo sincronizados en X servidores.
```

Si ves errores en vez de esto, ve a la sección de Troubleshooting más abajo.

## Paso 8 — Invitar el bot a tu servidor

Usa la URL de invitación que generaste en el paso 4. Los slash commands pueden
tardar hasta unos minutos en aparecer la primera vez.

## Paso 9 — Configurar canales y roles desde Discord

Ya con el bot dentro del servidor, como administrador:

```
/config channel channel_type: welcome destination: #tu-canal-de-bienvenida
/config channel channel_type: mod_logs destination: #logs-moderacion
/config role role_type: verified target_role: @Verificado
/config channel channel_type: social destination: #alertas-streams   (si activaste el módulo social)
```

Repite para cada canal/rol que quieras usar. Confirma todo con:

```
/config show
```

## Paso 10 — Verificación final

```
/ayuda         → confirma que ves los comandos de los módulos que activaste
/modulos       → confirma el estado activo/inactivo de cada módulo
/estado        → confirma que el bot ve el servidor correctamente
```

---

## Troubleshooting

### `ModuleNotFoundError: No module named 'discord'`

El entorno virtual no está activado o no tiene las dependencias.
- Con `venv`: `source .venv/bin/activate`.
- Con `uv`: usa siempre `uv run python proyecto-luna/main.py` (no `python` a secas).

### `401 Unauthorized` / `Improper token has been passed`

El `DISCORD_TOKEN` en `.env` está mal copiado o fue regenerado en el Developer
Portal después de copiarlo. Genera uno nuevo y actualiza el `.env`.

### Un módulo no carga

Revisa `modules.json` — debe decir `"enabled": true` para ese módulo. Reinicia
el bot después de cambiarlo (o usa `/recargar <módulo>` en caliente).

### Los slash commands no aparecen en Discord

- Espera un par de minutos tras el primer arranque.
- Confirma que no haya otra instancia del bot corriendo con el mismo token:
  ```bash
  ps -ef | grep -E 'python.*main.py' | grep -v grep
  ```

### Un mismo comando aparece duplicado en el selector `/`

Ejecuta `/limpiarsync` en ese servidor (requiere admin). Ver `arquitectura.md`
sección 3 para el detalle de por qué pasa esto (unión de comandos globales +
por guild).

### zKill responde con error 403

Revisa que `BOT_USER_AGENT` en el `.env` tenga un valor real (no el placeholder),
con un contacto identificable. zKillboard bloquea peticiones sin esto.

### AutoMod no analiza imágenes / error de Tesseract

Confirma que Tesseract está instalado a nivel de sistema (`tesseract --version`
debe funcionar en la terminal, no solo la librería de Python `pytesseract`).

### El bot no reproduce música

Confirma que `ffmpeg -version` funciona en la misma terminal/usuario donde corre
el bot. Si el bot corre como servicio (systemd, Docker, etc.), FFmpeg debe estar
accesible en el `PATH` de ese contexto, no solo en tu sesión de usuario normal.

En un VPS / Oracle Cloud (IP de datacenter), YouTube suele exigir además cookies
de una cuenta dedicada y el runtime `deno`. Ver la guía de mantenimiento:
`../operaciones/guia-mantenimiento-bot.md`.

### `/precio` o `/lol`/`/tft`/`/pubg` no encuentran nada

- `/precio`: el nombre debe ser el nombre exacto del item en el juego.
- `/lol`/`/tft`: el usuario debe estar en formato `Nombre#TAG` (Riot ID actual,
  no el viejo "nombre de invocador" solo).
- `/pubg`: el nombre debe ser exacto, sensible a mayúsculas/minúsculas.

## Mantenimiento continuo

- Haz respaldo periódico de `proyecto-luna/bot.db` — es la única copia de toda
  la configuración, warnings, prestigio y watchlists. No hay respaldo automático.
  Ver `../operaciones/guia-publicacion.md` sección 2.
- Si cambias `.env`, reinicia el bot (las variables se leen solo al arrancar).
- Antes de un despliegue importante, valida sintaxis de todos los cogs:
  ```bash
  python -m py_compile proyecto-luna/main.py
  ```
