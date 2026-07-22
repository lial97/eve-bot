import os
from pathlib import Path

from dotenv import load_dotenv

# Carga el .env desde la carpeta donde está config.py (proyecto-luna/).
# Usar la ruta absoluta evita que falle si el bot se ejecuta desde otro directorio.
load_dotenv(Path(__file__).parent / ".env")

# ----------------------------------------------------------------
#  DISCORD
# ----------------------------------------------------------------

# Token de autenticación del bot. Se obtiene en:
# discord.com/developers/applications → Tu app → Bot → Reset Token
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")

# ----------------------------------------------------------------
#  DUEÑO DEL BOT (comandos privados tipo /broadcast)
# ----------------------------------------------------------------

# Tu Discord user ID (clic derecho en tu avatar con Modo desarrollador → Copiar ID).
# Solo ese/esos IDs pueden ejecutar comandos owner-only. administrator NO basta.
def _parse_owner_ids() -> frozenset[int]:
    ids: set[int] = set()
    single = os.getenv("OWNER_ID", "").strip()
    if single:
        ids.add(int(single))
    for part in os.getenv("OWNER_IDS", "").split(","):
        part = part.strip()
        if part:
            ids.add(int(part))
    return frozenset(ids)


OWNER_IDS = _parse_owner_ids()

# Servidor donde Discord muestra /broadcast en el autocompletado.
# En el resto de guilds el comando NO se sincroniza (nadie lo ve).
# Clic derecho en el icono del servidor → Copiar ID de servidor.
OWNER_GUILD_ID = int(os.getenv("OWNER_GUILD_ID")) if os.getenv("OWNER_GUILD_ID") else None

# ----------------------------------------------------------------
#  IDENTIFICACIÓN ANTE APIs EXTERNAS
# ----------------------------------------------------------------

# zKillboard EXIGE un User-Agent identificable en cada request (REST y Websocket) —
# ver https://github.com/zKillboard/zKillboard/wiki/API-(Killmails).
# Sin esto, Cloudflare/zKillboard puede devolver 403 al conectar.
# Cámbialo por algo que te identifique de verdad (nombre del bot + un contacto real).
BOT_USER_AGENT = os.getenv(
    "BOT_USER_AGENT",
    "LunaBot/1.0 (Discord bot; contacto: configura BOT_USER_AGENT en tu .env)",
)

# ----------------------------------------------------------------
#  BASE DE DATOS
# ----------------------------------------------------------------

# Ruta del archivo SQLite en disco. Se asegura que sea relativa a la carpeta del proyecto
# para evitar que se creen múltiples archivos .db si el bot se lanza desde carpetas distintas.
DEFAULT_DB_PATH = str(Path(__file__).parent / "bot.db")
DATABASE_PATH = os.getenv("DATABASE_PATH", DEFAULT_DB_PATH)

# URL que SQLAlchemy usa para conectarse. Path.resolve() convierte la ruta a absoluta,
# lo que evita problemas si el bot se ejecuta desde un directorio diferente.
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{Path(DATABASE_PATH).resolve()}")

# ----------------------------------------------------------------
#  REGLAS DE MODERACIÓN
# ----------------------------------------------------------------

# Cuentas con menos de estos días de antigüedad se marcan como "cuenta nueva".
# Se puede ajustar desde el .env sin tocar código. Por defecto: 7 días.
NEW_ACCOUNT_DAYS = int(os.getenv("NEW_ACCOUNT_DAYS", "7"))

# Miembros sin actividad por esta cantidad de días reciben el rol Inactivo.
# Lo usa cogs/roles.py en su tarea programada. Por defecto: 90 días.
INACTIVITY_DAYS = int(os.getenv("INACTIVITY_DAYS", "90"))

# ----------------------------------------------------------------
#  EVE ONLINE
# ----------------------------------------------------------------

# ID de la corporación en EVE Online. Lo usa cogs/eve_online/zkill.py para filtrar
# solo los killmails que pertenecen a la corp.
# Se convierte a int solo si el valor existe, para no crashear si no está en .env.
EVE_CORP_ID = int(os.getenv("EVE_CORP_ID")) if os.getenv("EVE_CORP_ID") else None

# API key de Anthropic para el fit advisor con Claude AI.
# Solo necesaria si el módulo eve_online está habilitado en modules.json.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# ----------------------------------------------------------------
#  LUNA GG (Riot y PUBG)
# ----------------------------------------------------------------

# API Keys para League of Legends, TFT y PUBG.
# Se obtienen en los portales de desarrolladores de Riot y PUBG.
RIOT_API_KEY = os.getenv("RIOT_API_KEY")
PUBG_API_KEY = os.getenv("PUBG_API_KEY")

# ----------------------------------------------------------------
#  DONACIONES
# ----------------------------------------------------------------

# Link de PayPal para donaciones.
# Alternativa: PAYPAL_DONATE_URL = os.getenv("PAYPAL_DONATE_URL", "https://paypal.me/TU_LINK_AQUI")
PAYPAL_DONATE_URL = os.getenv("PAYPAL_DONATE_URL", "https://paypal.me/TU_LINK_AQUI")

# ----------------------------------------------------------------
#  MÚSICA (módulo music: YouTube vía yt-dlp)
# ----------------------------------------------------------------

# Cookies de una cuenta de YouTube dedicada — necesarias en servidores con IP de
# datacenter (ej. Oracle Cloud), donde YouTube exige "Sign in to confirm you're
# not a bot" sin sesión. Ruta absoluta al archivo cookies.txt exportado; None
# (sin configurar) deja que yt-dlp intente sin cookies.
YTDL_COOKIEFILE = os.getenv("YTDL_COOKIEFILE")

# Ruta al binario de "deno" (runtime de JS que yt-dlp usa para resolver el
# challenge de YouTube). Default "deno": confía en que esté en el PATH del
# proceso. Si el bot corre como servicio systemd sin ~/.deno/bin en su PATH,
# fijar YTDL_DENO_PATH a la ruta absoluta (ej. /home/usuario/.deno/bin/deno).
YTDL_DENO_PATH = os.getenv("YTDL_DENO_PATH", "deno")

# ----------------------------------------------------------------
#  REDES SOCIALES (módulo social: Twitch / YouTube / Kick)
# ----------------------------------------------------------------
# Solo credenciales de apps aquí. Las cuentas a vigilar las elige cada
# servidor con /social … y se guardan en SQLite (NO en este .env).

# Twitch Helix — https://dev.twitch.tv/console
TWITCH_CLIENT_ID = os.getenv("TWITCH_CLIENT_ID")
TWITCH_CLIENT_SECRET = os.getenv("TWITCH_CLIENT_SECRET")

# Kick Public API — https://kick.com/settings/developer
KICK_CLIENT_ID = os.getenv("KICK_CLIENT_ID")
KICK_CLIENT_SECRET = os.getenv("KICK_CLIENT_SECRET")

# YouTube Data API v3 — OPCIONAL. El RSS funciona sin key; la key solo
# ayuda a resolver @handles si el scrape falla. console.cloud.google.com
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

# ----------------------------------------------------------------
#  MÓDULOS (mapeo nombre → ruta del cog)
# ----------------------------------------------------------------

# main.py usa este diccionario para saber qué archivo cargar por cada módulo.
# modules.json controla cuáles están activos (enabled: true/false).
# Para agregar un módulo nuevo: crea el archivo en /cogs y añade la entrada aquí.
MODULE_EXTENSIONS = {
    "admin":      "cogs.admin",       # Comandos de administración general
    "welcome":    "cogs.welcome",     # Bienvenida automática a nuevos miembros
    "moderation": "cogs.moderation",  # Anti-spam, mute, verificación de miembros
    "roles":      "cogs.roles",       # Rol de inactivo por falta de actividad (+90 días)
    "prestige":   "cogs.prestige",    # Sistema de prestigio y auto-ban en -10 puntos
    "timestamps": "cogs.timestamps",  # Generador de timestamps de Discord
    "music":      "cogs.music",       # Reproducción de música de YouTube con yt-dlp
    "eve_online": "cogs.eve_online",  # Módulo unificado de EVE Online
    "autorole":   "cogs.autorole",    # Asignación automática de roles a nuevos miembros
    "lunagg":     "cogs.lunaGG",      # Estadísticas de LoL, TFT y PUBG
    "donate":     "cogs.donate",      # Comandos de donación
    "social":     "cogs.social",      # Alertas Twitch / YouTube / Kick
}
