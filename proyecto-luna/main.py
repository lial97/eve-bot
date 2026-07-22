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
from database import init_db, delete_guild_data
from utils.command_sync import clear_global_commands, sync_guild_commands
# Reutiliza el mismo menú de módulos que /config module (cogs/admin.py) para
# el asistente de bienvenida — ver send_module_setup_wizard() más abajo.
from cogs.admin import ModuleToggleView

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

# on_ready se dispara cada vez que el gateway conecta o RECONECTA (resume tras
# una caída de red, restart, etc.), no solo la primera vez pese a lo que sugiere
# su nombre. Sin este guard, cada reconexión relanzaba el sync completo (borrar
# comandos globales + re-sincronizar TODOS los guilds), lo que agotaba el
# rate-limit de Discord para el endpoint de bulk-overwrite de comandos y
# terminaba bloqueando /sync durante minutos (a veces más de los 15 min que
# dura vivo el token del webhook de la interacción, causando 401 Invalid
# Webhook Token en el followup).
_initial_sync_done = False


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
    """OJO: discord.py dispara este evento en cada conexión Y reconexión del
    gateway (resume tras caída de red, restart, etc.), no una sola vez por
    ejecución del proceso. El sync completo (borrar comandos globales +
    re-sincronizar todos los guilds) solo debe correr la primera vez; usar
    _initial_sync_done evita relanzarlo en cada reconexión y agotar el
    rate-limit de Discord para comandos.
    """
    global _initial_sync_done
    logging.info("Bot conectado como %s", bot.user)

    if _initial_sync_done:
        logging.info("on_ready se disparó de nuevo (reconexión); se omite el resync completo de comandos.")
        return
    _initial_sync_done = True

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


async def _find_inviter(guild: discord.Guild) -> discord.User | None:
    """
    Busca en el audit log quién invitó al bot (evento `bot_add`), para poder
    mandarle el asistente de módulos por DM en vez de publicarlo en un canal
    del servidor. Requiere permiso `view_audit_log`; si no está o no hay
    entrada, devuelve None y el llamador usa el canal como respaldo.
    """
    me = guild.me
    if me is None or not me.guild_permissions.view_audit_log:
        return None
    try:
        async for entry in guild.audit_logs(action=discord.AuditLogAction.bot_add, limit=10):
            if entry.target is not None and entry.target.id == bot.user.id:
                return entry.user
    except discord.HTTPException:
        pass
    return None


async def send_module_setup_wizard(guild: discord.Guild) -> None:
    """
    Ofrece el menú para elegir qué módulos dejar activos apenas el bot entra a
    un servidor nuevo. Por defecto todos vienen encendidos (is_module_enabled
    devuelve True si no hay fila en GuildModule); este mensaje deja al admin
    apagar los que no quiera sin tener que saber de antemano el comando
    /config module ni escribir nombres de módulo a mano.

    Se manda por DM a quien invitó al bot si se puede identificar vía audit
    log; si no (sin permiso de audit log, DMs cerrados, etc.), se publica en
    el canal de sistema del servidor o, en su defecto, el primer canal de
    texto donde el bot pueda escribir.
    """
    view = await ModuleToggleView.create(bot, guild.id)
    if not view.children[0].options:
        return  # no hay módulos habilitados globalmente en modules.json

    intro = (
        f"¡Gracias por invitarme a **{guild.name}**! 👋\n"
        "Por defecto todos mis módulos vienen activados. Usa el menú de abajo "
        "para desactivar los que no necesites — puedes cambiarlo cuando "
        "quieras con `/config module`."
    )

    inviter = await _find_inviter(guild)
    if inviter is not None:
        try:
            await inviter.send(intro, view=view)
            return
        except discord.Forbidden:
            pass  # DMs cerrados: cae al respaldo de canal

    target_channel = guild.system_channel
    if target_channel is None or not target_channel.permissions_for(guild.me).send_messages:
        target_channel = next(
            (c for c in guild.text_channels if c.permissions_for(guild.me).send_messages),
            None,
        )
    if target_channel is not None:
        try:
            await target_channel.send(intro, view=view)
        except discord.HTTPException:
            logging.warning("No se pudo publicar el asistente de módulos en %s", guild.name)


@bot.event
async def on_guild_join(guild: discord.Guild):
    """Cuando el bot entra a un servidor nuevo, registra sus comandos y ofrece elegir módulos."""
    await sync_guild_commands(bot, guild)
    await send_module_setup_wizard(guild)


@bot.event
async def on_guild_remove(guild: discord.Guild):
    """
    Cuando el bot es expulsado o sale de un servidor, borra toda su
    configuración de la base (canales, roles, módulos activos, warnings,
    watchlist de zkill, listas de automod, suscripciones sociales, actividad
    de miembros, prestigio). Medida de higiene/seguridad: evita que quede
    configuración de servidores donde el bot ya no está archivada
    indefinidamente en la DB. Si el servidor reinvita al bot más adelante,
    arranca desde cero — no recupera la configuración anterior.
    """
    try:
        await asyncio.to_thread(delete_guild_data, guild.id)
        logging.info("Datos de %s (%s) eliminados: el bot salió/fue expulsado del servidor.", guild.name, guild.id)
    except Exception:
        logging.exception("Error eliminando datos de %s (%s) tras salir del servidor.", guild.name, guild.id)


async def main():
    """Punto de entrada: inicializa DB, carga módulos activos y arranca el bot."""

    if not DISCORD_TOKEN:
        # Sin este chequeo, bot.start(None) fallaba dentro de discord.py/aiohttp
        # con un traceback genérico que no menciona el .env para nada.
        raise SystemExit(
            "DISCORD_TOKEN no está configurado. Revisa que exista en el .env "
            "de proyecto-luna/ (o en las variables de entorno del servicio)."
        )

    # Crea las tablas en SQLite si no existen todavía.
    # Si la DB ya existe, init_db() no la sobreescribe.
    await asyncio.to_thread(init_db)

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
