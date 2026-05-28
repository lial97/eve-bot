import os
from pathlib import Path

from dotenv import load_dotenv

# Carga variables desde .env en la raíz del bot
load_dotenv()

# Token del bot de Discord
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")

# Base de datos SQLite local
DATABASE_PATH = os.getenv("DATABASE_PATH", "bot.db")
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{Path(DATABASE_PATH).resolve()}")

# IDs de canales en Discord (usar enteros)
CHANNEL_BIENVENIDA = int(os.getenv("CHANNEL_BIENVENIDA")) if os.getenv("CHANNEL_BIENVENIDA") else None
CHANNEL_MOD_LOGS = int(os.getenv("CHANNEL_MOD_LOGS")) if os.getenv("CHANNEL_MOD_LOGS") else None
CHANNEL_VERIFICATION = int(os.getenv("CHANNEL_VERIFICATION")) if os.getenv("CHANNEL_VERIFICATION") else None
CHANNEL_KILLMAILS = int(os.getenv("CHANNEL_KILLMAILS")) if os.getenv("CHANNEL_KILLMAILS") else None
CHANNEL_ANNOUNCEMENTS = int(os.getenv("CHANNEL_ANNOUNCEMENTS")) if os.getenv("CHANNEL_ANNOUNCEMENTS") else None
CHANNEL_CONFIG_LOGS = int(os.getenv("CHANNEL_CONFIG_LOGS")) if os.getenv("CHANNEL_CONFIG_LOGS") else None

# Roles de Discord para moderación y verificación
ROLE_VERIFIED = int(os.getenv("ROLE_VERIFIED")) if os.getenv("ROLE_VERIFIED") else None
ROLE_NOT_VERIFIED = int(os.getenv("ROLE_NOT_VERIFIED")) if os.getenv("ROLE_NOT_VERIFIED") else None
ROLE_INACTIVE = int(os.getenv("ROLE_INACTIVE")) if os.getenv("ROLE_INACTIVE") else None
ROLE_NEW_ACCOUNT = int(os.getenv("ROLE_NEW_ACCOUNT")) if os.getenv("ROLE_NEW_ACCOUNT") else None

# Días de antigüedad para cuentas nuevas o inactivos
NEW_ACCOUNT_DAYS = int(os.getenv("NEW_ACCOUNT_DAYS", "7"))
INACTIVITY_DAYS = int(os.getenv("INACTIVITY_DAYS", "90"))

# Configuración de EVE Online
EVE_CORP_ID = int(os.getenv("EVE_CORP_ID")) if os.getenv("EVE_CORP_ID") else None
EVE_REGION_JITA = int(os.getenv("EVE_REGION_JITA", "10000002"))
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# Mapeo de nombres lógicos a rutas de cogs
MODULE_EXTENSIONS = {
    "admin": "cogs.admin",
    "welcome": "cogs.welcome",
    "moderation": "cogs.moderation",
    "roles": "cogs.roles",
    "prestige": "cogs.prestige",
    "timestamps": "cogs.timestamps",
    "music": "cogs.music",
    "zkill": "cogs.zkill",
    "prices": "cogs.prices",
    "events_eve": "cogs.events_eve",
    "fit_advisor": "cogs.fit_advisor"
}
