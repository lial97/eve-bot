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

# ID de la corporación en EVE Online. Lo usa cogs/zkill.py para filtrar
# solo los killmails que pertenecen a la corp.
# Se convierte a int solo si el valor existe, para no crashear si no está en .env.
EVE_CORP_ID = int(os.getenv("EVE_CORP_ID")) if os.getenv("EVE_CORP_ID") else None

# ID de la región de Jita (el hub principal de mercado en EVE).
# Lo usa cogs/prices.py para consultar precios. 10000002 = The Forge (región de Jita).
EVE_REGION_JITA = int(os.getenv("EVE_REGION_JITA", "10000002"))

# API key de Anthropic para el fit advisor con Claude AI.
# Solo necesaria si el módulo fit_advisor está habilitado en modules.json.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# ----------------------------------------------------------------
#  LUNA GG (Riot y PUBG)
# ----------------------------------------------------------------

# API Keys para League of Legends, TFT y PUBG.
# Se obtienen en los portales de desarrolladores de Riot y PUBG.
RIOT_API_KEY = os.getenv("RIOT_API_KEY")
PUBG_API_KEY = os.getenv("PUBG_API_KEY")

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
    "zkill":      "cogs.zkill",       # Notificaciones de killmails desde zKillboard
    "prices":     "cogs.prices",      # Consulta de precios de items en EVE Online
    "events_eve": "cogs.events_eve",  # Noticias y eventos oficiales de EVE Online
    "fit_advisor":"cogs.fit_advisor", # Consejos de fit con Claude AI (Anthropic)
    "autorole":   "cogs.autorole",    # Asignación automática de roles a nuevos miembros
    "lunagg":     "cogs.lunaGG",      # Estadísticas de LoL, TFT y PUBG
}
