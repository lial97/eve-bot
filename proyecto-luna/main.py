import asyncio
import json
import logging
from pathlib import Path

import discord
from discord.ext import commands

# BASE_DIR apunta siempre a la carpeta donde está este archivo (proyecto-luna/).
# Usar rutas absolutas derivadas de BASE_DIR evita errores cuando el bot se
# ejecuta desde un directorio diferente (ej: python proyecto-luna/main.py).
BASE_DIR = Path(__file__).parent

# config.py centraliza todos los IDs de canales, roles y el token del bot
from config import DISCORD_TOKEN, MODULE_EXTENSIONS
# database.py inicializa las tablas de SQLite al arrancar
from database import init_db
from utils.command_sync import clear_global_commands, sync_guild_commands

# Logs a nivel INFO: registra eventos importantes sin saturar la consola
logging.basicConfig(level=logging.INFO)

# members: necesario para detectar cuando alguien entra al servidor (on_member_join)
# message_content: necesario para leer mensajes en el anti-spam
# Ambos deben estar activados también en el Discord Developer Portal
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

# El bot usa únicamente slash commands (/comando).
# commands.when_mentioned permite invocar el bot mencionándolo, pero no
# activa ningún prefijo de texto (no hay comandos con "!").
bot = commands.Bot(command_prefix=commands.when_mentioned, intents=intents)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: discord.app_commands.AppCommandError):
    """
    Handler global para slash commands. has_permissions() en cada comando lanza
    MissingPermissions/CheckFailure cuando el usuario no tiene el rol requerido;
    sin este handler Discord solo muestra "La aplicación no respondió".
    """
    if isinstance(error, (discord.app_commands.MissingPermissions, discord.app_commands.CheckFailure)):
        message = "No tienes permisos suficientes para usar este comando."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
        return

    logging.exception("Error no controlado en slash command", exc_info=error)


@bot.event
async def on_ready():
    """Se ejecuta una sola vez cuando el bot se conecta a Discord."""
    logging.info("Bot conectado como %s", bot.user)
    try:
        # Los comandos viven solo en memoria (árbol global local). En Discord NO
        # deben existir comandos globales: si los hay, aparecen en TODOS los
        # servidores aunque el sync por guild los haya filtrado correctamente.
        removed = await clear_global_commands(bot)
        logging.info(
            "Comandos globales eliminados de Discord: %d. "
            "El autocompletado de / queda definido solo por cada servidor.",
            removed,
        )
    except Exception as error:
        logging.exception("Error eliminando comandos globales de Discord: %s", error)

    # Cada guild recibe solo los comandos de sus módulos activos (instantáneo).
    # Pausa entre servidores para no saturar el rate limit de Discord (429).
    for index, guild in enumerate(bot.guilds):
        if index > 0:
            await asyncio.sleep(1)
        await sync_guild_commands(bot, guild)
    logging.info("Comandos filtrados por módulo sincronizados en %d servidores.", len(bot.guilds))


@bot.event
async def on_guild_join(guild: discord.Guild):
    """Cuando el bot entra a un servidor nuevo, le registra sus comandos (todos los módulos activos por defecto)."""
    await sync_guild_commands(bot, guild)


async def main():
    """Punto de entrada: inicializa DB, carga módulos activos y arranca el bot."""

    # Crea las tablas en SQLite si no existen todavía.
    # Si la DB ya existe, init_db() no la sobreescribe.
    init_db()

    # modules.json define qué módulos están activos sin tocar el código.
    # Ruta absoluta: funciona sin importar desde qué directorio se ejecute el bot.
    modules_path = BASE_DIR / "modules.json"
    try:
        with open(modules_path, encoding="utf-8") as modules_file:
            modules = json.load(modules_file).get("modules", {})
    except FileNotFoundError:
        # Si falta el archivo el bot arranca sin módulos.
        # Crea modules.json en proyecto-luna/ para activarlos.
        logging.error("No se encontró modules.json en %s", modules_path)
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

    # Cog del dueño (/broadcast): siempre cargado, no pasa por modules.json.
    # En Discord solo se publica en OWNER_GUILD_ID (ver command_sync).
    try:
        await bot.load_extension("cogs.owner")
        logging.info("Cargado cog owner (comandos privados del dueño)")
    except Exception as error:
        logging.exception("Error al cargar cogs.owner: %s", error)

    await bot.start(DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
