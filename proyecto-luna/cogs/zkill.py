from datetime import datetime
from typing import Any

import discord
from discord.ext import commands, tasks

from config import EVE_CORP_ID
from database import get_or_create_guild_config
from utils.eve_api import fetch_zkill_recent
from utils.helpers import format_isk


class Zkill(commands.Cog):
    """Cog para notificaciones automáticas de killmails de la corporación."""

    def __init__(self, bot):
        self.bot = bot
        self.last_kill_id = None

    @commands.Cog.listener()
    async def on_ready(self):
        """Inicia el bucle de comprobación cuando el bot esté listo."""
        if not self.check_kills.is_running():
            self.check_kills.start()

    @tasks.loop(minutes=1, wait_first=True)
    async def check_kills(self):
        """Consulta ZKillboard periódicamente y publica nuevos killmails."""
        if EVE_CORP_ID is None:
            return

        kills = await fetch_zkill_recent(EVE_CORP_ID)
        if kills is None:
            return

        new_kills = []
        for kill in kills:
            kill_id = kill.get("killmail_id")
            if kill_id is None:
                continue
            if self.last_kill_id is None or kill_id > self.last_kill_id:
                new_kills.append(kill)

        if not new_kills:
            self.last_kill_id = max((kill.get("killmail_id") for kill in kills), default=self.last_kill_id)
            return

        for guild in self.bot.guilds:
            config = get_or_create_guild_config(guild.id)
            if config.killmails_channel is None:
                continue

            channel = self.bot.get_channel(config.killmails_channel)
            if channel is None:
                continue

            for kill in reversed(new_kills):
                await self.publish_kill(channel, kill)

        self.last_kill_id = max((kill.get("killmail_id") for kill in kills), default=self.last_kill_id)

    async def publish_kill(self, channel: discord.TextChannel, kill: dict[str, Any]) -> None:
        """Construye y envía un mensaje de Discord con los detalles del killmail."""
        victim = kill.get("victim", {})
        zkb = kill.get("zkb", {})
        value = zkb.get("totalValue", 0.0)
        ship_name = victim.get("ship_type_name", "desconocida")
        system_name = kill.get("solar_system_name") or kill.get("systemName", "desconocido")
        victim_name = victim.get("character_name") or victim.get("alliance_name") or "Desconocido"
        kill_url = f"https://zkillboard.com/kill/{kill.get('killmail_id')}/"

        embed = discord.Embed(
            title="🔥 Kill reportado",
            description=f"{victim_name} fue destruido en {system_name}",
            color=discord.Color.red(),
            timestamp=datetime.utcnow(),
            url=kill_url,
        )
        embed.add_field(name="Nave", value=ship_name, inline=True)
        embed.add_field(name="Valor", value=format_isk(value), inline=True)
        embed.add_field(name="Canal", value=system_name, inline=True)
        embed.set_footer(text="Datos proporcionados por zKillboard")

        await channel.send(embed=embed)

    @commands.command(name="zkill")
    async def manual_zkill(self, ctx: commands.Context):
        """Comando para forzar una comprobación manual de killmails."""
        await ctx.send("Buscando killmails recientes...")
        await self.check_kills()
        await ctx.send("Búsqueda completada.")


async def setup(bot):
    await bot.add_cog(Zkill(bot))
