import asyncio
import json
import logging

import discord
from discord.ext import commands

# config.py centraliza todos los IDs de canales, roles y el token del bot
from config import DISCORD_TOKEN, MODULE_EXTENSIONS
# database.py inicializa las tablas de SQLite al arrancar
from database import init_db

# Logs a nivel INFO: registra eventos importantes sin saturar la consola
logging.basicConfig(level=logging.INFO)

# members: necesario para detectar cuando alguien entra al servidor (on_member_join)
# message_content: necesario para leer mensajes en el anti-spam
# Ambos deben estar activados también en el Discord Developer Portal
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

# El bot seguirá usando intents de mensaje solo para listeners específicos.
# La lógica de comandos legacy con prefijo se migrará a Slash Commands.
bot = commands.Bot(command_prefix=None, intents=intents)


@bot.event
async def on_ready():
    """Se ejecuta una sola vez cuando el bot se conecta a Discord."""
    logging.info("Bot conectado como %s", bot.user)
    try:
        # tree.sync() registra los comandos slash en Discord
        # Puede tardar hasta 1 hora en propagarse globalmente la primera vez
        await bot.tree.sync()
        logging.info("Slash commands sincronizados correctamente.")
    except Exception as error:
        logging.exception("Error sincronizando los slash commands: %s", error)


async def main():
    """Punto de entrada: inicializa DB, carga módulos activos y arranca el bot."""

    # Crea las tablas en SQLite si no existen todavía
    # Si la DB ya existe, init_db() no la sobreescribe
    init_db()

    # modules.json define qué módulos están activos sin tocar el código
    # Para activar/desactivar un módulo: cambia "enabled" en ese archivo
    try:
        with open("modules.json", encoding="utf-8") as modules_file:
            modules = json.load(modules_file).get("modules", {})
    except FileNotFoundError:
        # Si falta el archivo el bot arranca igual, sin ningún módulo
        logging.error("No se encontró el archivo modules.json")
        modules = {}

    for module_name, module_config in modules.items():
        # Saltamos módulos marcados como disabled para no cargarlos en memoria
        if not module_config.get("enabled", False):
            logging.info("Módulo deshabilitado: %s", module_name)
            continue

        # MODULE_EXTENSIONS en config.py mapea nombre → ruta del cog
        # Ejemplo: "moderation" → "cogs.moderation"
        module_path = MODULE_EXTENSIONS.get(module_name)
        if not module_path:
            logging.warning("No hay ruta de extensión definida para el módulo %s", module_name)
            continue

        try:
            await bot.load_extension(module_path)
            logging.info("Cargado módulo: %s", module_name)
        except Exception as error:
            # Un módulo roto no detiene el bot; los demás siguen cargando
            logging.exception("Error al cargar el módulo %s: %s", module_name, error)

    await bot.start(DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
