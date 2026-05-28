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
