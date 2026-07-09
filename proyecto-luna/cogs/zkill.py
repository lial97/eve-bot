import asyncio
import logging
from datetime import datetime
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from database import (
    get_or_create_guild_config, update_guild_config,
    add_to_watchlist, remove_from_watchlist, get_watchlist
)
from services.logging_service import LoggingService
from utils.eve_api import ZKILL_WS_URL, get_esi_name
from utils.helpers import format_isk

logger = logging.getLogger(__name__)

class Zkill(commands.Cog):
    """
    Módulo avanzado de zKillboard con soporte para Websockets, listas de seguimiento múltiples
    y enriquecimiento de datos vía ESI.
    """

    def __init__(self, bot):
        self.bot = bot
        self.processed_kills = set()  # Cache simple de IDs procesados en esta sesión
        self.killstream_task = self.bot.loop.create_task(self.run_killstream())

    def cog_unload(self):
        self.killstream_task.cancel()

    async def run_killstream(self):
        """
        Bucle de conexión persistente al Websocket de zKillboard.
        """
        await self.bot.wait_until_ready()
        
        while not self.bot.is_closed():
            try:
                import aiohttp
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(ZKILL_WS_URL, timeout=30) as ws:
                        logger.info("Conectado al Websocket de zKillboard.")
                        # Suscribirse al canal global de killmails
                        await ws.send_json({"action": "sub", "channel": "killstream"})
                        
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                data = msg.json()
                                kill_id = data.get("killID")
                                
                                if not kill_id or kill_id in self.processed_kills:
                                    continue

                                self.processed_kills.add(kill_id)
                                if len(self.processed_kills) > 1000:
                                    # Mantener el set pequeño: rotar los más antiguos
                                    # En un set no hay orden, pero esto evita crecimiento infinito
                                    self.processed_kills = set(list(self.processed_kills)[-500:])

                                await self.process_killmail(kill_id, data.get("killmail", {}), data.get("zkb", {}))
                            
                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                logger.warning("Websocket de zKillboard cerrado o con error. Reconectando...")
                                break
            except Exception as e:
                logger.error(f"Error en run_killstream: {e}")
            
            # Esperar 10 segundos antes de intentar reconectar para no saturar
            await asyncio.sleep(10)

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
        full_watchlist = get_watchlist()
        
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
            guild = self.bot.get_guild(guild_id)
            if not guild:
                continue

            config = get_or_create_guild_config(guild_id)
            if not config.killmails_channel:
                continue

            # Filtros
            value = zkb.get("totalValue", 0.0)
            if value < config.zkill_min_value:
                continue

            any_loss = any(matches)
            any_kill = any(not m for m in matches)

            if any_loss and not config.zkill_show_losses:
                continue
            if any_kill and not config.zkill_show_kills and not any_loss:
                continue

            channel = guild.get_channel(config.killmails_channel)
            if channel:
                await self.send_kill_embed(channel, kill_id, killmail, zkb, is_loss=any_loss)

    async def send_kill_embed(self, channel, kill_id, killmail, zkb, is_loss=False):
        """Construye y envía el embed enriquecido."""
        victim = killmail.get("victim", {})
        
        # Enriquecimiento vía ESI (con caché interna en eve_api.py)
        victim_name = await get_esi_name(victim.get("character_id"), "character") if victim.get("character_id") else "Estructura/NPC"
        corp_name = await get_esi_name(victim.get("corporation_id"), "corporation") if victim.get("corporation_id") else "N/A"
        alliance_name = await get_esi_name(victim.get("alliance_id"), "alliance") if victim.get("alliance_id") else "N/A"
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
        
        embed.set_footer(text=f"ID: {kill_id} | zKillboard Websocket")
        
        await channel.send(embed=embed)

    # ----------------------------------------------------------------
    #  COMANDOS DE CONFIGURACIÓN Y LISTA DE SEGUIMIENTO
    # ----------------------------------------------------------------

    zkill_group = app_commands.Group(name="zkill", description="Gestión de notificaciones de zKillboard")

    @zkill_group.command(name="config", description="Configura los filtros de zKillboard")
    @app_commands.default_permissions(administrator=True)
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
            update_guild_config(interaction.guild.id, **updates)
            await LoggingService.log_action(
                self.bot, interaction.guild,
                "Configuración de zKillboard Actualizada",
                "Se han modificado los filtros de zKillboard.",
                discord.Color.blue(),
                interaction.user,
                fields={k: str(v) for k, v in updates.items()}
            )
            await interaction.response.send_message("Configuración de zKillboard actualizada.", ephemeral=True)
        else:
            config = get_or_create_guild_config(interaction.guild.id)
            msg = (f"**Configuración actual:**\n"
                   f"Valor mínimo: {format_isk(config.zkill_min_value)}\n"
                   f"Mostrar kills: {'Sí' if config.zkill_show_kills else 'No'}\n"
                   f"Mostrar pérdidas: {'Sí' if config.zkill_show_losses else 'No'}")
            await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="corporacion", description="Añade una corporación a la lista de seguimiento de zKill")
    @app_commands.describe(corp_id="ID numérico de la corporación")
    @app_commands.default_permissions(administrator=True)
    async def add_corp(self, interaction: discord.Interaction, corp_id: int):
        config = get_or_create_guild_config(interaction.guild.id)
        if not config.killmails_channel:
            return await interaction.response.send_message(
                "Primero debes configurar el canal de killmails con `/config channel`.", ephemeral=True
            )
        
        await interaction.response.defer()
        name = await get_esi_name(corp_id, "corporation")
        add_to_watchlist(interaction.guild.id, corp_id, "corporation", name)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "zKillboard: Entidad Añadida",
            f"Se ha añadido la corporación **{name}** ({corp_id}) a la lista de seguimiento.",
            discord.Color.green(),
            interaction.user
        )
        await interaction.followup.send(f"Corporación **{name}** ({corp_id}) añadida a la lista de seguimiento.")

    @app_commands.command(name="alianza", description="Añade una alianza a la lista de seguimiento de zKill")
    @app_commands.describe(alliance_id="ID numérico de la alianza")
    @app_commands.default_permissions(administrator=True)
    async def add_alliance(self, interaction: discord.Interaction, alliance_id: int):
        config = get_or_create_guild_config(interaction.guild.id)
        if not config.killmails_channel:
            return await interaction.response.send_message(
                "Primero debes configurar el canal de killmails con `/config channel`.", ephemeral=True
            )

        await interaction.response.defer()
        name = await get_esi_name(alliance_id, "alliance")
        add_to_watchlist(interaction.guild.id, alliance_id, "alliance", name)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "zKillboard: Entidad Añadida",
            f"Se ha añadido la alianza **{name}** ({alliance_id}) a la lista de seguimiento.",
            discord.Color.green(),
            interaction.user
        )
        await interaction.followup.send(f"Alianza **{name}** ({alliance_id}) añadida a la lista de seguimiento.")

    @zkill_group.command(name="add_char", description="Añade un personaje a la lista de seguimiento")
    @app_commands.describe(char_id="ID numérico del personaje")
    @app_commands.default_permissions(administrator=True)
    async def add_char(self, interaction: discord.Interaction, char_id: int):
        config = get_or_create_guild_config(interaction.guild.id)
        if not config.killmails_channel:
            return await interaction.response.send_message(
                "Primero debes configurar el canal de killmails con `/config channel`.", ephemeral=True
            )

        await interaction.response.defer()
        name = await get_esi_name(char_id, "character")
        add_to_watchlist(interaction.guild.id, char_id, "character", name)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "zKillboard: Entidad Añadida",
            f"Se ha añadido el personaje **{name}** ({char_id}) a la lista de seguimiento.",
            discord.Color.green(),
            interaction.user
        )
        await interaction.followup.send(f"Personaje **{name}** ({char_id}) añadido a la lista de seguimiento.")

    @zkill_group.command(name="list", description="Muestra la lista de seguimiento de este servidor")
    @app_commands.default_permissions(administrator=True)
    async def list_watchlist(self, interaction: discord.Interaction):
        watchlist = get_watchlist(interaction.guild.id)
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
    async def remove_watchlist(self, interaction: discord.Interaction, entity_id: int):
        if remove_from_watchlist(interaction.guild.id, entity_id):
            await LoggingService.log_action(
                self.bot, interaction.guild,
                "zKillboard: Entidad Eliminada",
                f"Se ha eliminado el ID `{entity_id}` de la lista de seguimiento.",
                discord.Color.red(),
                interaction.user
            )
            await interaction.response.send_message(f"ID {entity_id} eliminado de la lista.", ephemeral=True)
        else:
            await interaction.response.send_message(f"No se encontró el ID {entity_id} en la lista.", ephemeral=True)

async def setup(bot):
    await bot.add_cog(Zkill(bot))
