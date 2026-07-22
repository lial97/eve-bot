import asyncio
import itertools
import logging
import time

from config import OWNER_GUILD_ID
from database import is_module_enabled

logger = logging.getLogger(__name__)

# Mapea cada nombre de módulo (los mismos de modules.json / guild_modules) al
# nombre de la(s) clase(s) Cog que lo implementan. Un módulo puede tener más
# de un Cog (ej. "eve_online" agrupa 4 cogs distintos en cogs/eve_online/).
# Si agregas un módulo nuevo, agrégalo aquí también o sus comandos nunca se
# ocultarán correctamente cuando el módulo esté desactivado en un servidor.
MODULE_COG_NAMES = {
    "admin": ["Admin"],
    "welcome": ["Welcome"],
    "moderation": ["Moderation"],
    "roles": ["Roles"],
    "prestige": ["PrestigeCog"],
    "timestamps": ["Timestamps"],
    "music": ["Music"],
    "eve_online": ["Zkill", "Prices", "EventsEve", "FitAdvisor"],
    "autorole": ["AutoRole"],
    "lunagg": ["LunaGG"],
    "social": ["Social"],
    # "donate" no está acá a propósito: /donate vive en el cog Admin, que
    # nunca se filtra por módulo (ver MODULE_EXTENSIONS en config.py).
}

# Comandos del cog Owner: viven en el árbol en memoria, pero en Discord solo
# se suben al guild OWNER_GUILD_ID. Así nadie más los ve en el autocompletado.
OWNER_ONLY_COMMANDS = ("broadcast",)

# Guilds con un sync en curso ahora mismo (bulk-overwrite PUT en vuelo).
# Sin esto, si el PUT de un guild queda esperando el backoff de un 429 (puede
# tardar varios minutos) y alguien dispara otro sync para ESE MISMO guild
# mientras tanto (ej. /sync repetido con impaciencia, o /togglemodulo +
# /sync casi al mismo tiempo), el segundo intento suma otro PUT al mismo
# endpoint ya castigado — alarga la espera en vez de acortarla. Visto en
# producción: reintentos manuales de /sync contra un guild que seguía en
# cola de 429 desde un intento anterior.
#
# Estructura: { guild_id: (started_at_monotonic, token) }. El token (entero
# único por intento) sirve para que, si un sync se considera "colgado" y se
# libera el candado para dejar entrar a uno nuevo, el intento viejo — que
# puede seguir corriendo de fondo y terminar más tarde — no borre por
# accidente el candado del intento nuevo al llegar a su propio `finally`.
_syncing_guilds: dict[int, tuple[float, int]] = {}
_sync_lock_tokens = itertools.count()

# Tiempo máximo que un sync puede quedar "en curso" antes de considerarse
# colgado (ej. un 429 con un backoff anormalmente largo, o un cuelgue real de
# la librería). Pasado este tiempo, el candado se libera solo para no dejar
# un servidor bloqueado indefinidamente esperando un reinicio manual.
_SYNC_LOCK_TIMEOUT_SECONDS = 300  # 5 minutos


async def clear_global_commands(bot) -> int:
    """
    Elimina todos los slash commands registrados GLOBALMENTE en Discord.

    Usa la API HTTP directamente para no llamar a bot.tree.clear_commands(),
    porque eso vaciaría el árbol en memoria y copy_global_to() dejaría de
    tener comandos que copiar a cada guild.

    Discord muestra en el autocompletado la UNIÓN de comandos globales + guild.
    Si quedan comandos globales vivos, los de módulos desactivados siguen
    apareciendo aunque el sync por servidor esté correcto.
  """
    global_cmds = await bot.http.get_global_commands(bot.application_id)
    for cmd in global_cmds:
        await bot.http.delete_global_command(bot.application_id, cmd["id"])
    logger.info("Comandos globales eliminados de Discord: %d", len(global_cmds))
    return len(global_cmds)


async def sync_guild_commands(bot, guild) -> bool:
    """
    Registra en Discord SOLO los comandos de los módulos que están activos
    para ESTE servidor específico. Antes, los 46 comandos se registraban
    globalmente para todos los servidores por igual: aunque un módulo
    estuviera desactivado en un servidor, su comando seguía apareciendo en
    el autocompletado de "/" (solo se bloqueaba al intentar usarlo).

    Cómo funciona:
    1. copy_global_to() copia el árbol completo de comandos globales como una
       "capa" propia para este guild (independiente de la copia global).
    2. Por cada módulo desactivado en este guild, se eliminan de esa copia
       los comandos que pertenecen a sus Cogs — así ya no aparecen en Discord
       para ESTE servidor, sin afectar a los demás.
    3. sync(guild=guild) sube esa copia filtrada. A diferencia del sync
       global (que puede tardar hasta 1 hora en propagarse), un sync por
       guild se aplica casi al instante.

    Se debe llamar: al iniciar el bot (para cada guild), al entrar a un
    servidor nuevo, y cada vez que /togglemodulo o /config module cambian
    el estado de un módulo para un guild.

    Devuelve True si el sync se ejecutó, False si se omitió porque ya había
    uno en curso para este guild (ver _syncing_guilds).
    """
    existing = _syncing_guilds.get(guild.id)
    if existing is not None:
        started_at, _ = existing
        elapsed = time.monotonic() - started_at
        if elapsed < _SYNC_LOCK_TIMEOUT_SECONDS:
            logger.warning(
                "sync_guild_commands: ya hay un sync en curso para %s (%s) hace %.0fs — se omite este pedido.",
                guild.name, guild.id, elapsed,
            )
            return False
        logger.warning(
            "sync_guild_commands: el sync anterior para %s (%s) lleva %.0fs sin terminar "
            "(> %ds) — se considera colgado, se libera el candado y se reintenta.",
            guild.name, guild.id, elapsed, _SYNC_LOCK_TIMEOUT_SECONDS,
        )

    my_lock = (time.monotonic(), next(_sync_lock_tokens))
    _syncing_guilds[guild.id] = my_lock
    try:
        bot.tree.clear_commands(guild=guild)
        bot.tree.copy_global_to(guild=guild)

        for module_name, cog_names in MODULE_COG_NAMES.items():
            if await asyncio.to_thread(is_module_enabled, guild.id, module_name):
                continue  # Módulo activo: sus comandos se quedan tal cual

            # [sync-debug] a nivel DEBUG a propósito: son varias líneas por
            # módulo/comando en cada sync (arranque, join, toggle) — a INFO
            # generaban ruido significativo en el log de producción. Para
            # verlas de nuevo (ej. diagnosticando un problema puntual de
            # sync), subir el nivel de logging a DEBUG temporalmente.
            logger.debug("[sync-debug] %s: módulo '%s' desactivado, buscando sus comandos...", guild.name, module_name)
            for cog_name in cog_names:
                cog = bot.get_cog(cog_name)
                if cog is None:
                    logger.debug("[sync-debug]   cog '%s' NO encontrado (bot.get_cog devolvió None)", cog_name)
                    continue
                # get_app_commands() omite el grupo raíz de GroupCog (parent != None
                # en los hijos). Hay que incluir cog.app_command para quitar /social etc.
                app_cmds = list(cog.get_app_commands())
                root_group = getattr(cog, "app_command", None)
                if root_group is not None and root_group not in app_cmds:
                    app_cmds.append(root_group)
                logger.debug("[sync-debug]   cog '%s' encontrado, comandos: %s", cog_name, [c.name for c in app_cmds])
                for command in app_cmds:
                    removed = bot.tree.remove_command(command.name, guild=guild)
                    logger.debug(
                        "[sync-debug]     remove_command('%s') -> %s",
                        command.name,
                        "OK" if removed else "NO ENCONTRADO EN EL ÁRBOL DEL GUILD",
                    )

        # Owner-only: quitar de todos los guilds excepto OWNER_GUILD_ID.
        # Si OWNER_GUILD_ID no está en .env, no se publica en ninguno.
        for command_name in OWNER_ONLY_COMMANDS:
            if OWNER_GUILD_ID is not None and guild.id == OWNER_GUILD_ID:
                continue
            removed = bot.tree.remove_command(command_name, guild=guild)
            logger.debug(
                "[sync-debug] %s: owner-only '%s' -> %s",
                guild.name,
                command_name,
                "ocultado" if removed else "no estaba",
            )

        synced = await bot.tree.sync(guild=guild)
        logger.debug(
            "[sync-debug] %s: sync final subió %d comandos: %s",
            guild.name,
            len(synced),
            [c.name for c in synced],
        )
        return True
    except Exception:
        # Un fallo al sincronizar un guild puntual no debe tumbar el bot
        # ni impedir que se sincronicen los demás servidores.
        logger.exception("Error sincronizando comandos por-guild para %s (%s)", guild.name, guild.id)
        return False
    finally:
        # Solo liberamos el candado si sigue siendo el nuestro: si este intento
        # se consideró colgado y otro más nuevo ya tomó el candado, no hay que
        # borrar el de ese otro cuando este (el viejo) finalmente termina.
        if _syncing_guilds.get(guild.id) is my_lock:
            del _syncing_guilds[guild.id]
