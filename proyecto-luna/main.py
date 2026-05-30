import asyncio
import json
import logging

import discord
from discord.ext import commands

from config import DISCORD_TOKEN, MODULE_EXTENSIONS
from database import init_db

logging.basicConfig(level=logging.INFO)

# Intents necesarios para recibir eventos de miembros y contenido de mensajes
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

# Bot basado en comandos de prefijo "!" y soporte de slash commands.
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    """Evento que se ejecuta cuando el bot está listo y sincroniza los comandos slash."""
    logging.info("Bot conectado como %s", bot.user)
    try:
        await bot.tree.sync()
        logging.info("Slash commands sincronizados correctamente.")
    except Exception as error:
        logging.exception("Error sincronizando los slash commands: %s", error)

async def main():
    """Inicializa la base de datos, carga los módulos activos y arranca el bot."""
    init_db()

    try:
        with open("modules.json", encoding="utf-8") as modules_file:
            modules = json.load(modules_file).get("modules", {})
    except FileNotFoundError:
        logging.error("No se encontró el archivo modules.json")
        modules = {}

    for module_name, module_config in modules.items():
        # Solo cargamos módulos que estén activados en modules.json
        if not module_config.get("enabled", False):
            logging.info("Módulo deshabilitado: %s", module_name)
            continue

        module_path = MODULE_EXTENSIONS.get(module_name)
        if not module_path:
            logging.warning("No hay ruta de extensión definida para el módulo %s", module_name)
            continue

        try:
            await bot.load_extension(module_path)
            logging.info("Cargado módulo: %s", module_name)
        except Exception as error:
            logging.exception("Error al cargar el módulo %s: %s", module_name, error)

    await bot.start(DISCORD_TOKEN)

if __name__ == "__main__":
    asyncio.run(main())
