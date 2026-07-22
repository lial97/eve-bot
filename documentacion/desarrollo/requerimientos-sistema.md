# Requerimientos del Sistema — Luna Bot

## 1. Software del sistema operativo (no-Python)

| Software | Para qué | Obligatorio |
|---|---|---|
| Python 3.10+ (recomendado 3.12+) | Runtime del bot | Sí |
| FFmpeg | Procesamiento de audio para el módulo de música | Sí, si `music` está activo |
| Tesseract OCR (+ paquetes de idioma `eng` y `spa`) | Lectura de texto en imágenes para AutoMod | Sí, si `moderation` está activo |
| SQLite3 | Motor de base de datos (suele venir con Python) | Sí |
| Acceso a internet saliente | Discord API, ESI, zKillboard (R2Z2), Riot API, PUBG API, Anthropic | Sí |

### Instalación en Arch Linux / derivados (Omarchy, Manjaro, etc.)

```bash
sudo pacman -S ffmpeg tesseract tesseract-data-eng tesseract-data-spa sqlite
```

### Instalación en Debian/Ubuntu

```bash
sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa sqlite3
```

### Verificar que quedaron instalados

```bash
ffmpeg -version
tesseract --version
```

Si cualquiera de los dos comandos falla con "command not found", esa parte del
bot no va a funcionar aunque el resto del código esté bien.

## 2. Dependencias de Python

Se gestionan con `uv` (recomendado) o `pip` tradicional — ambos métodos instalan
lo mismo, `pyproject.toml`/`uv.lock` y `requerimientos.txt` están sincronizados.

| Paquete | Versión mínima | Para qué |
|---|---|---|
| `discord.py[voice]` | 2.3.0 | Framework del bot + soporte de audio |
| `python-dotenv` | 1.0.0 | Carga de `.env` |
| `aiohttp` | 3.9.0 | Cliente HTTP asíncrono (ESI, zKillboard, Riot, PUBG) |
| `yt-dlp` | 2024.1.0 | Streaming de audio desde YouTube |
| `ffmpeg-python` | 0.2.0 | Interfaz Python para FFmpeg |
| `SQLAlchemy` | 2.0.0 | ORM / persistencia |
| `apscheduler` | 3.10.0 | Tareas programadas |
| `anthropic` | 0.25.0 | Cliente de Claude para `/fit` |
| `tldextract` | 5.1.0 | Extracción de dominios en AutoMod |
| `httpx` | 0.27.0 | Cliente HTTP con seguimiento de redirecciones (AutoMod) |
| `better-profanity` | 0.7.0 | Filtro de palabras prohibidas |
| `pytesseract` | 0.3.10 | Interfaz Python para Tesseract OCR |
| `Pillow` | 10.0.0 | Procesamiento de imágenes antes del OCR |

> **Nota de mantenimiento:** estas 13 dependencias deben estar declaradas tanto
> en `pyproject.toml` como en `requerimientos.txt`. En una revisión anterior,
> `pytesseract` y `Pillow` estaban en `requerimientos.txt` pero faltaban en
> `pyproject.toml` — esto hacía que `uv sync` (el método recomendado) NO las
> instalara, dejando el OCR de AutoMod roto en cualquier instalación hecha con
> `uv`. Ya está corregido y `uv.lock` regenerado; si en el futuro se agrega una
> dependencia nueva, hay que añadirla en **ambos** archivos.

## 3. Variables de entorno (`.env`)

Ubicación: `proyecto-luna/.env` (nunca lo subas a un repositorio). Hay una plantilla
con todas las variables en [`proyecto-luna/.env.example`](../../proyecto-luna/.env.example)
— cópiala a `.env` y rellena solo lo que tu instalación necesite.

### Obligatorias

| Variable | Descripción |
|---|---|
| `DISCORD_TOKEN` | Token del bot (Discord Developer Portal → Bot → Reset Token) |

### Recomendadas (tienen valor por defecto, pero conviene revisarlas)

| Variable | Default | Descripción |
|---|---|---|
| `DATABASE_PATH` | `bot.db` | Ruta del archivo SQLite |
| `NEW_ACCOUNT_DAYS` | `7` | Días para considerar una cuenta de Discord "nueva" |
| `INACTIVITY_DAYS` | `90` | Días sin escribir para marcar a alguien como inactivo |
| `BOT_USER_AGENT` | genérico | **Cámbialo siempre.** zKillboard exige un User-Agent identificable (nombre + contacto real) o puede bloquear las peticiones con 403. |

### Opcionales, según qué módulos uses

| Variable | Necesaria para |
|---|---|
| `EVE_CORP_ID` | Funciones que referencien tu corporación por ID |
| `ANTHROPIC_API_KEY` | Fit advisor dentro de `eve_online` (`/fit`) |
| `RIOT_API_KEY` | Módulo `lunagg`, comandos `/lol` y `/tft` |
| `PUBG_API_KEY` | Módulo `lunagg`, comando `/pubg` |
| `PAYPAL_DONATE_URL` | Comando `/donate` (siempre activo, tiene un placeholder por defecto) |
| `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` | Módulo `social`, alertas de Twitch |
| `KICK_CLIENT_ID`, `KICK_CLIENT_SECRET` | Módulo `social`, alertas de Kick |
| `YOUTUBE_API_KEY` | Módulo `social`, opcional — el RSS de YouTube funciona sin ella |
| `REPORT_CHANNEL_ID` | Comando `/report` (siempre activo) — canal de Discord donde te llegan los reportes de cualquier servidor. Sin esto configurado, `/report` responde con un error claro en vez de fallar en silencio. |

### Canales y roles

Los canales y roles (bienvenida, logs de moderación, verificación, killmails,
anuncios, verificado, inactivo, cuenta nueva, redes sociales, etc.) **no se
configuran por `.env`** — no existen variables de entorno para esto. Se asignan
por servidor, en caliente, desde Discord con `/config channel <tipo> <#canal>` y
`/config role <tipo> <@rol>`, y se guardan en la base de datos (`GuildConfig`).

## 4. Permisos de Discord que necesita el bot

Al generar el link de invitación (OAuth2 URL Generator en el Developer Portal),
marcar como mínimo:

- Leer y enviar mensajes
- Insertar enlaces (embeds)
- Gestionar roles (para verificación, inactividad, autorole)
- Gestionar mensajes (para AutoMod y `/purge`)
- Moderar miembros (para `/timeout`)
- Expulsar y banear miembros
- Conectarse y hablar en voz (para música)
- **Intents privilegiados** (Developer Portal → Bot): `Server Members Intent` y
  `Message Content Intent`, ambos deben estar activados manualmente ahí, no solo
  en el código.

## 5. Resumen de instalación rápida

Con `uv` (recomendado):
```bash
uv sync
```

Con `pip` tradicional:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requerimientos.txt
```

Ver la Guía de Instalación (`guia-instalacion.md`) para el paso a paso completo,
incluyendo la configuración del `.env` y la obtención de cada API key.
