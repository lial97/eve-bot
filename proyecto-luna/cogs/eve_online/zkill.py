import asyncio
import logging
from datetime import datetime
from typing import Any

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from database import (
    get_or_create_guild_config, update_guild_config,
    add_to_watchlist, remove_from_watchlist, get_watchlist, is_module_enabled
)
from utils.checks import check_module_enabled
from services.logging_service import LoggingService
from utils.eve_api import (
    ZKILL_R2Z2_BASE, get_esi_name, DEFAULT_HEADERS,
    resolve_system_id, fetch_system_kills, fetch_killmail_esi,
)
from utils.helpers import format_isk

logger = logging.getLogger(__name__)


class Zkill(commands.Cog):
    """
    Módulo avanzado de zKillboard: consume killmails casi en tiempo real vía R2Z2
    (polling — el websocket de zKillboard quedó abandonado, ver run_killstream),
    con listas de seguimiento múltiples y enriquecimiento de datos vía ESI.
    """

    def __init__(self, bot):
        self.bot = bot
        self.processed_kills = set()  # Cache simple de IDs procesados en esta sesión
        self.killstream_task = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "eve_online")

    async def cog_load(self):
        """
        Se ejecuta cuando el cog se añade al bot, ya dentro de un contexto async con
        el event loop corriendo. NO usamos self.bot.loop.create_task aquí: en discord.py
        2.x, bot.loop no está disponible hasta que bot.start()/connect() arrancan, y
        main.py carga las extensiones ANTES de bot.start(). Acceder a bot.loop en ese
        punto lanza AttributeError y tumbaba la carga completa de este cog (silenciosamente,
        atrapado por el try/except de main.py). asyncio.create_task() sí funciona porque
        solo necesita un loop corriendo, no el atributo bot.loop.
        """
        self.killstream_task = asyncio.create_task(self.run_killstream())

    def cog_unload(self):
        if self.killstream_task is not None:
            self.killstream_task.cancel()

    async def run_killstream(self):
        """
        Bucle de iteración sobre R2Z2, el mecanismo ACTUAL de zKillboard (reemplaza
        tanto al websocket como a RedisQ, ambos dados de baja). Ver:
        https://github.com/zKillboard/zKillboard/wiki/API-(R2Z2)

        Protocolo (documentado oficialmente):
          1. GET .../sequence.json -> {"sequence": N}  (número de secuencia más reciente)
          2. GET .../{N}.json -> datos del killmail con ese número de secuencia
          3. Si 200: procesar, dormir 100ms (máx 10 req/s recomendado), N += 1
          4. Si 404: no hay killmail nuevo todavía, dormir mínimo 6s, reintentar mismo N
          5. Si 429: excedido el límite de 20 req/s por IP, esperar más
          6. Si 403: revisar que el User-Agent no esté vacío (zKillboard lo exige)
        No requiere queueID ni estado de sesión — es un contador global compartido.
        """
        await self.bot.wait_until_ready()

        error_backoff = 5
        MAX_ERROR_BACKOFF = 300

        async with aiohttp.ClientSession() as session:
            sequence = await self._get_starting_sequence(session)
            if sequence is None:
                logger.error("No se pudo obtener la secuencia inicial de R2Z2. Reintentando en 30s...")
                await asyncio.sleep(30)
                sequence = await self._get_starting_sequence(session)

            while not self.bot.is_closed():
                if sequence is None:
                    # Seguimos sin poder arrancar; reintentar con backoff normal
                    await asyncio.sleep(error_backoff)
                    error_backoff = min(error_backoff * 2, MAX_ERROR_BACKOFF)
                    sequence = await self._get_starting_sequence(session)
                    continue

                url = f"{ZKILL_R2Z2_BASE}/{sequence}.json"
                try:
                    async with session.get(url, headers=DEFAULT_HEADERS,
                                           timeout=aiohttp.ClientTimeout(total=15)) as resp:
                        if resp.status == 200:
                            error_backoff = 5  # respuesta exitosa: resetear backoff de errores
                            try:
                                data = await resp.json()
                            except (ValueError, aiohttp.ContentTypeError) as e:
                                # JSON corrupto para ESTE número de secuencia puntual —
                                # no es un problema de red, es un dato malo de zKillboard
                                # para este killmail específico. Antes esto caía en el
                                # except genérico de más abajo, que aplica backoff y NO
                                # avanza sequence: un solo payload corrupto podía trabar
                                # el consumo de killmails nuevas hasta por 300s. Acá se
                                # loguea distinto y se avanza igual (se pierde esa
                                # killmail puntual, pero el stream sigue fluyendo).
                                logger.warning(
                                    "R2Z2: JSON corrupto en secuencia %s (%s: %s); se omite y se avanza.",
                                    sequence, type(e).__name__, e,
                                )
                                sequence += 1
                                await asyncio.sleep(0.1)
                                continue

                            kill_id = data.get("killmail_id")
                            zkb = data.get("zkb", {})
                            # Los campos ESI (victim, attackers, solar_system_id, etc.) vienen
                            # anidados bajo la clave "esi", NO en la raíz del objeto — confirmado
                            # inspeccionando una respuesta real de R2Z2. Antes esto buscaba esos
                            # campos directamente en `data`, así que nunca encontraba víctima ni
                            # atacantes y por lo tanto nunca hacía match con ninguna watchlist.
                            killmail = data.get("esi", {})

                            if kill_id and kill_id not in self.processed_kills:
                                self.processed_kills.add(kill_id)
                                if len(self.processed_kills) > 1000:
                                    self.processed_kills = set(list(self.processed_kills)[-500:])
                                await self.process_killmail(kill_id, killmail, zkb)

                            sequence += 1
                            await asyncio.sleep(0.1)  # ritmo recomendado: máx ~10 req/s

                        elif resp.status == 404:
                            # Sin killmail nuevo todavía en este número de secuencia.
                            # La doc oficial pide esperar MÍNIMO 6s antes de reintentar.
                            await asyncio.sleep(6)

                        elif resp.status == 429:
                            logger.warning("R2Z2: límite de tasa alcanzado (20 req/s). Esperando 10s...")
                            await asyncio.sleep(10)

                        elif resp.status == 403:
                            logger.error(
                                "R2Z2 respondió 403. Revisa que BOT_USER_AGENT no esté vacío en el "
                                ".env (zKillboard bloquea User-Agent en blanco). Si persiste, puede "
                                "ser un baneo por exceder el rate limit — ver el canal #R2Z2 en el "
                                "Discord de zKillboard (discord.gg/sV2kkwg8UD)."
                            )
                            await asyncio.sleep(error_backoff)
                            error_backoff = min(error_backoff * 2, MAX_ERROR_BACKOFF)

                        else:
                            logger.error("R2Z2 respondió %s inesperado.", resp.status)
                            await asyncio.sleep(error_backoff)
                            error_backoff = min(error_backoff * 2, MAX_ERROR_BACKOFF)

                except Exception as e:
                    # Algunas excepciones (ej. asyncio.TimeoutError) tienen str(e) vacío —
                    # sin el tipo, el log queda "Error en run_killstream (R2Z2): " sin
                    # ninguna pista de qué falló. type(e).__name__ siempre da algo útil.
                    logger.error(f"Error en run_killstream (R2Z2): {type(e).__name__}: {e}")
                    await asyncio.sleep(error_backoff)
                    error_backoff = min(error_backoff * 2, MAX_ERROR_BACKOFF)

    async def _get_starting_sequence(self, session: aiohttp.ClientSession) -> int | None:
        """Obtiene el número de secuencia más reciente para empezar a iterar desde ahí."""
        try:
            url = f"{ZKILL_R2Z2_BASE}/sequence.json"
            async with session.get(url, headers=DEFAULT_HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    logger.info("R2Z2: secuencia inicial obtenida = %s", data.get("sequence"))
                    return data.get("sequence")
                logger.error("No se pudo obtener sequence.json de R2Z2 (status %s).", resp.status)
        except Exception as e:
            logger.error(f"Error obteniendo secuencia inicial de R2Z2: {e}")
        return None

    async def process_killmail(self, kill_id: int, killmail: dict, zkb: dict):
        """
        Analiza un killmail y decide a qué servidores enviarlo.
        """
        victim = killmail.get("victim", {})
        attackers = killmail.get("attackers", [])

        victim_char = victim.get("character_id")
        victim_corp = victim.get("corporation_id")
        victim_alliance = victim.get("alliance_id")

        attacker_chars = {a.get("character_id") for a in attackers if a.get("character_id")}
        attacker_corps = {a.get("corporation_id") for a in attackers if a.get("corporation_id")}
        attacker_alliances = {a.get("alliance_id") for a in attackers if a.get("alliance_id")}

        # Obtener toda la watchlist global para cruzar datos de forma eficiente
        full_watchlist = await asyncio.to_thread(get_watchlist, )

        # Mapa de guild_id -> lista de coincidencias (is_loss, entity_name)
        guilds_to_notify = {}

        for item in full_watchlist:
            matched = False
            is_loss = False

            if item.entity_type == "character":
                if item.entity_id == victim_char:
                    matched = True
                    is_loss = True
                elif item.entity_id in attacker_chars:
                    matched = True
            elif item.entity_type == "corporation":
                if item.entity_id == victim_corp:
                    matched = True
                    is_loss = True
                elif item.entity_id in attacker_corps:
                    matched = True
            elif item.entity_type == "alliance":
                if item.entity_id == victim_alliance:
                    matched = True
                    is_loss = True
                elif item.entity_id in attacker_alliances:
                    matched = True

            if matched:
                if item.guild_id not in guilds_to_notify:
                    guilds_to_notify[item.guild_id] = []
                guilds_to_notify[item.guild_id].append(is_loss)

        for guild_id, matches in guilds_to_notify.items():
            if not await asyncio.to_thread(is_module_enabled, guild_id, "eve_online"):
                continue

            guild = self.bot.get_guild(guild_id)
            if not guild:
                continue

            config = await asyncio.to_thread(get_or_create_guild_config, guild_id)
            if not config.killmails_channel:
                continue

            # Filtros
            value = zkb.get("totalValue", 0.0)
            if value < config.zkill_min_value:
                continue

            any_loss = any(matches)
            any_kill = any(not m for m in matches)

            # Si la misma killmail matchea a la vez un loss Y un kill de la
            # watchlist de este guild (ej. "MiCorp" como víctima y "Enemiga"
            # como atacante), hay que mostrarla si CUALQUIERA de los dos tipos
            # está habilitado — no alcanza con mirar el loss solo. Antes, el
            # primer `if` cortaba con `continue` en cuanto había un loss y
            # show_losses estaba en False, aunque el match de tipo kill (con
            # show_kills en True) debería haber mostrado igual la notificación.
            show_for_kill = any_kill and config.zkill_show_kills
            show_for_loss = any_loss and config.zkill_show_losses
            if not show_for_kill and not show_for_loss:
                continue

            channel = guild.get_channel(config.killmails_channel)
            if channel:
                await self.send_kill_embed(channel, kill_id, killmail, zkb, is_loss=any_loss)

    async def send_kill_embed(self, channel, kill_id, killmail, zkb, is_loss=False):
        """Construye y envía el embed enriquecido."""
        victim = killmail.get("victim", {})

        # Enriquecimiento vía ESI (con caché interna en eve_api.py)
        victim_name = await get_esi_name(victim.get("character_id"), "character") if victim.get(
            "character_id") else "Estructura/NPC"
        corp_name = await get_esi_name(victim.get("corporation_id"), "corporation") if victim.get(
            "corporation_id") else "N/A"
        alliance_name = await get_esi_name(victim.get("alliance_id"), "alliance") if victim.get(
            "alliance_id") else "N/A"
        ship_name = await get_esi_name(victim.get("ship_type_id"), "type")
        system_name = await get_esi_name(killmail.get("solar_system_id"), "system")

        value = zkb.get("totalValue", 0.0)
        attackers_count = len(killmail.get("attackers", []))

        color = discord.Color.red() if is_loss else discord.Color.green()
        title = "💀 Pérdida Detectada" if is_loss else "🚀 Nueva Kill"

        embed = discord.Embed(
            title=title,
            url=f"https://zkillboard.com/kill/{kill_id}/",
            color=color,
            timestamp=datetime.utcnow()
        )

        embed.set_thumbnail(url=f"https://images.evetech.net/types/{victim.get('ship_type_id')}/render?size=128")

        embed.add_field(name="Piloto", value=victim_name, inline=True)
        embed.add_field(name="Nave", value=ship_name, inline=True)
        embed.add_field(name="Sistema", value=system_name, inline=True)
        embed.add_field(name="Corporación", value=corp_name, inline=False)
        if alliance_name != "N/A":
            embed.add_field(name="Alianza", value=alliance_name, inline=False)

        embed.add_field(name="Valor", value=format_isk(value), inline=True)
        embed.add_field(name="Atacantes", value=str(attackers_count), inline=True)

        embed.set_footer(text=f"ID: {kill_id} | zKillboard R2Z2")

        await channel.send(embed=embed)

    # ----------------------------------------------------------------
    #  COMANDOS DE CONFIGURACIÓN Y LISTA DE SEGUIMIENTO
    # ----------------------------------------------------------------

    zkill_group = app_commands.Group(name="zkill", description="Gestión de notificaciones de zKillboard")

    @zkill_group.command(name="config", description="Configura los filtros de zKillboard")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def zkill_config(self, interaction: discord.Interaction,
                           min_isk: float = None,
                           show_kills: bool = None,
                           show_losses: bool = None):
        """Configura el valor mínimo y qué tipo de eventos mostrar."""
        updates = {}
        if min_isk is not None: updates["zkill_min_value"] = min_isk
        if show_kills is not None: updates["zkill_show_kills"] = 1 if show_kills else 0
        if show_losses is not None: updates["zkill_show_losses"] = 1 if show_losses else 0

        if updates:
            await asyncio.to_thread(update_guild_config, interaction.guild.id, **updates)
            await LoggingService.log_action(
                self.bot, interaction.guild,
                "zKill · Filtros actualizados",
                "Se modificó la configuración de notificaciones.",
                discord.Color.blue(),
                actor=interaction.user,
                fields={k: str(v) for k, v in updates.items()}
            )
            await interaction.response.send_message("Configuración de zKillboard actualizada.", ephemeral=True)
        else:
            config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
            msg = (f"**Configuración actual:**\n"
                   f"Valor mínimo: {format_isk(config.zkill_min_value)}\n"
                   f"Mostrar kills: {'Sí' if config.zkill_show_kills else 'No'}\n"
                   f"Mostrar pérdidas: {'Sí' if config.zkill_show_losses else 'No'}")
            await interaction.response.send_message(msg, ephemeral=True)

    @zkill_group.command(name="sistema", description="Reporte de actividad reciente (kills) en un sistema solar")
    @app_commands.describe(sistema="Nombre exacto del sistema (ej: Jita, Uedama, J115405)")
    async def zkill_system_report(self, interaction: discord.Interaction, sistema: str):
        """
        Comando público (no requiere admin, a diferencia del resto del grupo):
        útil para chequear rápido si hay actividad en un sistema puntual —
        p.ej. un wormhole propio (¿entraron y mataron a alguien?) o un hub
        concurrido como Jita/Uedama (¿están gankeando ahora mismo?).
        No depende de la watchlist ni del canal configurado: consulta zKillboard
        directamente bajo demanda.
        """
        await interaction.response.defer(ephemeral=False)

        resolved = await resolve_system_id(sistema)
        if not resolved:
            return await interaction.followup.send(
                f"❌ No se encontró el sistema **{sistema}**. Revisa que el nombre esté escrito "
                "exactamente igual que en el juego (ej: Jita, Uedama, Amarr)."
            )

        system_id = resolved["system_id"]
        system_name = resolved["name"]
        system_url = f"https://zkillboard.com/system/{system_id}/"

        kills = await fetch_system_kills(system_id, limit=10)
        if kills is None:
            return await interaction.followup.send(
                "❌ No se pudo consultar zKillboard en este momento. Intenta de nuevo más tarde."
            )

        if not kills:
            embed = discord.Embed(
                title=f"🛰️ Actividad en {system_name}",
                description="Sin killmails registradas recientemente en este sistema.",
                color=discord.Color.blue(),
                url=system_url,
            )
            return await interaction.followup.send(embed=embed)

        # La API clásica de zKillboard solo trae killmail_id + zkb (valor, hash);
        # víctima/atacantes/hora hay que resolverlos aparte vía ESI, en paralelo
        # para no encadenar 10 requests secuenciales.
        esi_details = await asyncio.gather(*(
            fetch_killmail_esi(k["killmail_id"], k["zkb"]["hash"]) for k in kills
        ))

        total_value = sum(k["zkb"].get("totalValue", 0.0) for k in kills)

        embed = discord.Embed(
            title=f"🛰️ Actividad reciente en {system_name}",
            description=f"Últimas {len(kills)} killmails · Valor total destruido: {format_isk(total_value)}",
            color=discord.Color.gold(),
            url=system_url,
        )

        lines = []
        for kill, esi_data in zip(kills, esi_details):
            if not esi_data:
                continue

            victim = esi_data.get("victim", {})
            attackers_count = len(esi_data.get("attackers", []))
            value = kill["zkb"].get("totalValue", 0.0)
            kill_url = f"https://zkillboard.com/kill/{kill['killmail_id']}/"

            ship_name = await get_esi_name(victim.get("ship_type_id"), "type")
            victim_name = (
                await get_esi_name(victim.get("character_id"), "character")
                if victim.get("character_id") else "Estructura/NPC"
            )
            kill_time = esi_data.get("killmail_time", "")

            lines.append(
                f"[{victim_name}]({kill_url}) perdió su **{ship_name}** "
                f"({attackers_count} atacantes, {format_isk(value)}) — {kill_time}"
            )

        # Discord limita el value de un field de embed a 1024 caracteres — con
        # 10 kills, cada uno con link + nombre + nave + timestamp, el texto
        # unido puede superarlo fácilmente (visto en producción: HTTPException
        # 400 "Must be 1024 or fewer in length"). Se corta por LÍNEA completa
        # (nunca a la mitad de una) dejando margen para la nota de "+N más".
        value_lines = []
        current_len = 0
        for line in lines:
            added_len = len(line) + (1 if value_lines else 0)  # +1 por el "\n" que lo une
            if current_len + added_len > 900:
                break
            value_lines.append(line)
            current_len += added_len

        field_value = "\n".join(value_lines) if value_lines else "Sin detalles disponibles."
        remaining = len(lines) - len(value_lines)
        if remaining > 0:
            field_value += f"\n… y {remaining} más — ver [zKillboard]({system_url})"

        embed.add_field(name="Últimos eventos", value=field_value, inline=False)

        await interaction.followup.send(embed=embed)

    @zkill_group.command(name="corporacion", description="Añade una corporación a la lista de seguimiento de zKill")
    @app_commands.describe(corp_id="ID numérico de la corporación")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def add_corp(self, interaction: discord.Interaction, corp_id: int):
        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        if not config.killmails_channel:
            return await interaction.response.send_message(
                "Primero debes configurar el canal de killmails con `/config channel`.", ephemeral=True
            )

        await interaction.response.defer()
        name = await get_esi_name(corp_id, "corporation")
        await asyncio.to_thread(add_to_watchlist, interaction.guild.id, corp_id, "corporation", name)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "zKill · Corporación añadida",
            f"**{name}** quedó en la lista de seguimiento.",
            discord.Color.green(),
            actor=interaction.user,
            fields={"ID EVE": str(corp_id)},
        )
        await interaction.followup.send(f"Corporación **{name}** ({corp_id}) añadida a la lista de seguimiento.")

    @zkill_group.command(name="alianza", description="Añade una alianza a la lista de seguimiento de zKill")
    @app_commands.describe(alliance_id="ID numérico de la alianza")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def add_alliance(self, interaction: discord.Interaction, alliance_id: int):
        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        if not config.killmails_channel:
            return await interaction.response.send_message(
                "Primero debes configurar el canal de killmails con `/config channel`.", ephemeral=True
            )

        await interaction.response.defer()
        name = await get_esi_name(alliance_id, "alliance")
        await asyncio.to_thread(add_to_watchlist, interaction.guild.id, alliance_id, "alliance", name)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "zKill · Alianza añadida",
            f"**{name}** quedó en la lista de seguimiento.",
            discord.Color.green(),
            actor=interaction.user,
            fields={"ID EVE": str(alliance_id)},
        )
        await interaction.followup.send(f"Alianza **{name}** ({alliance_id}) añadida a la lista de seguimiento.")

    @zkill_group.command(name="add_char", description="Añade un personaje a la lista de seguimiento")
    @app_commands.describe(char_id="ID numérico del personaje")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def add_char(self, interaction: discord.Interaction, char_id: int):
        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        if not config.killmails_channel:
            return await interaction.response.send_message(
                "Primero debes configurar el canal de killmails con `/config channel`.", ephemeral=True
            )

        await interaction.response.defer()
        name = await get_esi_name(char_id, "character")
        await asyncio.to_thread(add_to_watchlist, interaction.guild.id, char_id, "character", name)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "zKill · Personaje añadido",
            f"**{name}** quedó en la lista de seguimiento.",
            discord.Color.green(),
            actor=interaction.user,
            fields={"ID EVE": str(char_id)},
        )
        await interaction.followup.send(f"Personaje **{name}** ({char_id}) añadido a la lista de seguimiento.")

    @zkill_group.command(name="list", description="Muestra la lista de seguimiento de este servidor")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def list_watchlist(self, interaction: discord.Interaction):
        watchlist = await asyncio.to_thread(get_watchlist, interaction.guild.id)
        if not watchlist:
            return await interaction.response.send_message("La lista de seguimiento está vacía.", ephemeral=True)

        embed = discord.Embed(title="Lista de Seguimiento zKillboard", color=discord.Color.blue())
        corps = [f"{i.entity_name} ({i.entity_id})" for i in watchlist if i.entity_type == "corporation"]
        alliances = [f"{i.entity_name} ({i.entity_id})" for i in watchlist if i.entity_type == "alliance"]
        chars = [f"{i.entity_name} ({i.entity_id})" for i in watchlist if i.entity_type == "character"]

        if corps: embed.add_field(name="Corporaciones", value="\n".join(corps), inline=False)
        if alliances: embed.add_field(name="Alianzas", value="\n".join(alliances), inline=False)
        if chars: embed.add_field(name="Personajes", value="\n".join(chars), inline=False)

        await interaction.response.send_message(embed=embed)

    @zkill_group.command(name="remove", description="Elimina una entidad de la lista de seguimiento")
    @app_commands.describe(entity_id="ID numérico a eliminar")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def remove_watchlist(self, interaction: discord.Interaction, entity_id: int):
        if await asyncio.to_thread(remove_from_watchlist, interaction.guild.id, entity_id):
            await LoggingService.log_action(
                self.bot, interaction.guild,
                "zKill · Entidad eliminada",
                "Se retiró una entrada de la lista de seguimiento.",
                discord.Color.red(),
                actor=interaction.user,
                fields={"ID EVE": str(entity_id)},
            )
            await interaction.response.send_message(f"ID {entity_id} eliminado de la lista.", ephemeral=True)
        else:
            await interaction.response.send_message(f"No se encontró el ID {entity_id} en la lista.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Zkill(bot))