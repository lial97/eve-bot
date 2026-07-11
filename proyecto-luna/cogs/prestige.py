import random
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from database import Prestige, SessionLocal, get_or_create_guild_config, update_guild_config, is_module_enabled, toggle_guild_module
from utils.checks import check_module_enabled
from services.prestige_service import PrestigeService
from services.logging_service import LoggingService


class PrestigeCog(commands.Cog):
    """
    Cog del sistema de prestigio — registra el comportamiento de los miembros con puntos.
    Reglas del sistema (según el plan de desarrollo):
      - Todos empiezan en 0.0 puntos.
      - Sube +0.1 por mensaje, máximo una vez por minuto (evita farming).
      - Baja entre -0.1 y -3.0 puntos con /prestigiodown (valor aleatorio).
      - Si los puntos llegan a -10 o menos, el bot banea automáticamente al miembro.
    Los puntos persisten en la tabla 'prestige' de SQLite (ver database.py).
    """

    # Constantes de clase: cambiarlas aquí afecta todo el sistema de prestigio.
    REWARD_INTERVAL_MIN = 1                  # Tiempo mínimo entre recompensas por mensaje (minutos)
    REWARD_AMOUNT = 0.1                     # Puntos ganados por mensaje (dentro del intervalo)

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "prestige")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Otorga +0.1 puntos de prestigio por cada mensaje, respetando el intervalo mínimo.
        ...
        """
        if message.author.bot or not message.guild:
            return

        # Interruptor por servidor
        if not is_module_enabled(message.guild.id, "prestige"):
            return

        config = get_or_create_guild_config(message.guild.id)
        if not config.prestige_enabled:
            return

        PrestigeService.reward_message(
            message.guild.id, 
            message.author.id, 
            interval_minutes=self.REWARD_INTERVAL_MIN, 
            amount=self.REWARD_AMOUNT
        )

    @app_commands.command(name="prestigiodown", description="Penaliza a un usuario y aplica prestigio negativo (solo administradores)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def prestigiodown(self, interaction: discord.Interaction, member: discord.Member, *, reason: str = "Falta de conducta"):
        """
        Slash command: /prestigiodown @usuario [motivo]
        Aplica una penalización de prestigio y puede banear si el total cruza el umbral.
        """
        penalty = round(random.uniform(-3.0, -0.1), 2)
        
        new_points = await PrestigeService.add_prestige(
            interaction.guild.id,
            member.id,
            penalty,
            reason,
            self.bot
        )

        await interaction.response.send_message(
            f"{member.mention} ha perdido {penalty} puntos de prestigio. Total: {new_points:.2f}. Razón: {reason}"
        )

        if new_points <= PrestigeService.BAN_THRESHOLD:
            await interaction.followup.send(
                f"{member.mention} ha alcanzado {new_points:.2f} puntos y será expulsado según la regla de prestigio."
            )

    @app_commands.command(name="prestigioup", description="Otorga prestigio a un usuario manualmente (solo administradores)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def prestigioup(self, interaction: discord.Interaction, member: discord.Member, puntos: float, reason: str = "Buen comportamiento"):
        """
        Slash command: /prestigioup @usuario [puntos] [motivo]
        Aumenta el prestigio de un usuario en la cantidad especificada.
        """
        if puntos <= 0:
            await interaction.response.send_message("La cantidad de puntos debe ser mayor a 0.", ephemeral=True)
            return

        new_points = await PrestigeService.add_prestige(
            interaction.guild.id,
            member.id,
            puntos,
            reason,
            self.bot
        )

        await interaction.response.send_message(
            f"Se han añadido {puntos:.2f} puntos de prestigio a {member.mention}. Total: {new_points:.2f}. Razón: {reason}"
        )

    @app_commands.command(name="prestigioreset", description="Reinicia el prestigio de un usuario a 0.0 (solo administradores)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def prestigioreset(self, interaction: discord.Interaction, member: discord.Member):
        """
        Slash command: /prestigioreset @usuario
        Resetea el prestigio de un usuario a cero.
        """
        await PrestigeService.reset_prestige(
            interaction.guild.id,
            member.id,
            self.bot,
            interaction.user
        )

        await interaction.response.send_message(f"El prestigio de {member.mention} ha sido reseteado a 0.0.")

    @app_commands.command(name="prestigio", description="Muestra los puntos de prestigio de un usuario")
    async def prestigio(self, interaction: discord.Interaction, member: discord.Member | None = None):
        """
        Slash command: /prestigio [@usuario]
        Muestra el prestigio del usuario mencionado o del invocador si no se especifica.
        """
        target = member or interaction.user
        with SessionLocal() as session:
            record = PrestigeService.get_prestige_record(session, interaction.guild.id, target.id)
            await interaction.response.send_message(f"{target.mention} tiene {record.points:.2f} puntos de prestigio.")

    @app_commands.command(name="rankprestigio", description="Muestra el ranking de prestigio top 10")
    async def rankprestigio(self, interaction: discord.Interaction):
        """
        Slash command: /rankprestigio
        Devuelve el top 10 de prestigio en el servidor.
        """
        records = PrestigeService.get_top_prestige(interaction.guild.id, limit=10)

        if not records:
            await interaction.response.send_message("No hay datos de prestigio todavía.", ephemeral=True)
            return

        description = []
        for rank, record in enumerate(records, start=1):
            member = interaction.guild.get_member(record.user_id)
            name = member.display_name if member else f"Usuario ID {record.user_id}"
            description.append(f"**{rank}.** {name} — {record.points:.2f}")

        await interaction.response.send_message("\n".join(description))

    # ------------------------------------------------------------------
    # Grupo /prestige — activar/desactivar el sistema PARA ESTE servidor.
    # ------------------------------------------------------------------
    prestige_group = app_commands.Group(name="prestige", description="Configuración del sistema de prestigio")

    @prestige_group.command(name="enable", description="Activa el sistema de prestigio en este servidor")
    @app_commands.default_permissions(administrator=True)
    async def enable(self, interaction: discord.Interaction):
        toggle_guild_module(interaction.guild.id, "prestige", True)
        update_guild_config(interaction.guild.id, prestige_enabled=1)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Prestigio: Activado",
            "El sistema de prestigio ha sido activado en este servidor.",
            discord.Color.green(),
            interaction.user
        )
        await interaction.response.send_message("✅ Sistema de prestigio activado en este servidor.", ephemeral=True)

    @prestige_group.command(name="disable", description="Desactiva el sistema de prestigio en este servidor")
    @app_commands.default_permissions(administrator=True)
    async def disable(self, interaction: discord.Interaction):
        toggle_guild_module(interaction.guild.id, "prestige", False)
        update_guild_config(interaction.guild.id, prestige_enabled=0)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Prestigio: Desactivado",
            "El sistema de prestigio ha sido desactivado en este servidor.",
            discord.Color.red(),
            interaction.user
        )
        await interaction.response.send_message("✅ Sistema de prestigio desactivado en este servidor.", ephemeral=True)

    @prestige_group.command(name="status", description="Muestra si el sistema de prestigio está activo en este servidor")
    @app_commands.default_permissions(administrator=True)
    async def status(self, interaction: discord.Interaction):
        config = get_or_create_guild_config(interaction.guild.id)
        module_enabled = is_module_enabled(interaction.guild.id, "prestige")
        
        if not module_enabled:
            estado = "Módulo Desactivado ❌"
        else:
            estado = "Activado ✅" if config.prestige_enabled else "Desactivado (Interno) ❌"
            
        await interaction.response.send_message(f"Sistema de prestigio en este servidor: **{estado}**", ephemeral=True)


async def setup(bot):
    await bot.add_cog(PrestigeCog(bot))
