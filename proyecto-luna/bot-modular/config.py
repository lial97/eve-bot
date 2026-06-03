import os
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_BIENVENIDA = int(os.getenv("CHANNEL_BIENVENIDA"))
