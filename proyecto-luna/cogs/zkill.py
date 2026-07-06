import asyncio
from datetime import datetime
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import EVE_CORP_ID
from database import get_or_create_guild_config
from utils.eve_api import fetch_zkill_recent
from utils.helpers import format_isk


class Zkill(commands.Cog):
    """Cog para notificaciones automáticas de killmails de la corporación."""

    def __init__(self, bot):
        self.bot = bot
        # Guarda el ID del último killmail procesado para no repetir notificaciones.
        # Se resetea a None cada vez que el bot reinicia (no persiste en DB).
        # Si se quiere persistencia entre reinicios, guardar este valor en la DB.
        self.last_kill_id = None

    @commands.Cog.listener()
    async def on_ready(self):
        """Inicia el bucle de polling cuando el bot está conectado y listo."""
        # is_running() evita iniciar el loop dos veces si on_ready se dispara más de una vez
        if not self.check_kills.is_running():
            self.check_kills.start()

    @tasks.loop(minutes=1)
    async def check_kills(self):
        """
        Tarea que corre cada 1 minuto y publica killmails nuevos en cada servidor.
        El intervalo de 1 minuto respeta el rate limit de zKillboard.
        """
        # Si EVE_CORP_ID no está configurado en .env, no hay nada que consultar
        if EVE_CORP_ID is None:
            return

        kills = await fetch_zkill_recent(EVE_CORP_ID)
        if kills is None:
            return

        # Filtramos solo los kills con ID mayor al último que ya procesamos
        new_kills = []
        for kill in kills:
            kill_id = kill.get("killmail_id")
            if kill_id is None:
                continue
            if self.last_kill_id is None or kill_id > self.last_kill_id:
                new_kills.append(kill)

        if not new_kills:
            # Aunque no haya kills nuevos, actualizamos el marcador con el más reciente
            self.last_kill_id = max((kill.get("killmail_id") for kill in kills), default=self.last_kill_id)
            return

        # Publicamos en todos los servidores donde el bot esté activo
        for guild in self.bot.guilds:
            config = get_or_create_guild_config(guild.id)
            # Si el servidor no tiene canal de killmails configurado, lo saltamos
            if config.killmails_channel is None:
                continue

            channel = self.bot.get_channel(config.killmails_channel)
            if channel is None:
                continue

            # reversed() para publicar del más antiguo al más nuevo (orden cronológico)
            for kill in reversed(new_kills):
                await self.publish_kill(channel, kill)

        # Actualizamos el marcador al kill más reciente de esta tanda
        self.last_kill_id = max((kill.get("killmail_id") for kill in kills), default=self.last_kill_id)

    @check_kills.before_loop
    async def before_check_kills(self):
        # Espera hasta que el bot esté listo y luego 60 s antes de la primera ejecución.
        # Equivale al wait_first=True eliminado en discord.py 2.4+
        await self.bot.wait_until_ready()
        await asyncio.sleep(60)

    async def publish_kill(self, channel: discord.TextChannel, kill: dict[str, Any]) -> None:
        """
        Construye el embed con los datos del killmail y lo envía al canal.
        Los campos se extraen con .get() y valores por defecto para no crashear
        si zKillboard devuelve un killmail con datos incompletos.
        """
        victim = kill.get("victim", {})
        zkb = kill.get("zkb", {})

        value = zkb.get("totalValue", 0.0)
        ship_name = victim.get("ship_type_name", "desconocida")
        # solar_system_name y systemName son campos alternativos según la versión de la API
        system_name = kill.get("solar_system_name") or kill.get("systemName", "desconocido")
        # character_name puede no existir si quien murió es una estructura (no un jugador)
        victim_name = victim.get("character_name") or victim.get("alliance_name") or "Desconocido"
        kill_url = f"https://zkillboard.com/kill/{kill.get('killmail_id')}/"

        embed = discord.Embed(
            title="🔥 Kill reportado",
            description=f"{victim_name} fue destruido en {system_name}",
            color=discord.Color.red(),
            timestamp=datetime.utcnow(),
            url=kill_url,  # El título del embed se convierte en enlace clickeable
        )
        embed.add_field(name="Nave", value=ship_name, inline=True)
        embed.add_field(name="Valor", value=format_isk(value), inline=True)
        embed.add_field(name="Sistema", value=system_name, inline=True)
        embed.set_footer(text="Datos proporcionados por zKillboard")

        await channel.send(embed=embed)

    @app_commands.command(name="zkill", description="Forzar comprobación manual de killmails (solo administradores)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def manual_zkill(self, interaction: discord.Interaction):
        """
        Slash command: /zkill
        Fuerza una comprobación inmediata de killmails de la corporación.
        """
        await interaction.response.defer(ephemeral=True)
        await self.check_kills()
        await interaction.followup.send("Búsqueda completada.")


async def setup(bot):
    await bot.add_cog(Zkill(bot))
