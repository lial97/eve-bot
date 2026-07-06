import random
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from database import Prestige, SessionLocal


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
    REWARD_INTERVAL = timedelta(minutes=1)  # Tiempo mínimo entre recompensas por mensaje
    REWARD_AMOUNT = 0.1                     # Puntos ganados por mensaje (dentro del intervalo)
    BAN_THRESHOLD = -10.0                   # Puntos mínimos antes del ban automático

    def __init__(self, bot):
        self.bot = bot

    def _get_prestige_record(self, session, guild_id: int, user_id: int) -> Prestige:
        """
        Obtiene el registro de prestigio de un usuario. Si no existe, lo crea con 0 puntos.
        Usar siempre esta función en lugar de queries directas para garantizar
        que todo usuario tenga su registro antes de operar sobre él.
        """
        record = (
            session.query(Prestige)
            .filter_by(guild_id=guild_id, user_id=user_id)
            .first()
        )
        if record is None:
            record = Prestige(guild_id=guild_id, user_id=user_id, points=0.0)
            session.add(record)
            session.commit()
            # refresh actualiza el objeto con el ID generado por la DB
            session.refresh(record)
        return record

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Otorga +0.1 puntos de prestigio por cada mensaje, respetando el intervalo mínimo.
        El cooldown de 1 minuto evita que los usuarios hagan farming enviando mensajes
        vacíos o repetidos para acumular puntos rápidamente.
        Ignoramos bots y mensajes fuera de servidores (DMs).
        """
        if message.author.bot or not message.guild:
            return

        with SessionLocal() as session:
            record = self._get_prestige_record(session, message.guild.id, message.author.id)
            now = datetime.utcnow()
            # Solo otorgamos puntos si pasó al menos REWARD_INTERVAL desde el último mensaje
            if record.last_message_at is None or now - record.last_message_at >= self.REWARD_INTERVAL:
                record.points = round(record.points + self.REWARD_AMOUNT, 2)
                record.last_message_at = now
                session.commit()

    @app_commands.command(name="prestigiodown", description="Penaliza a un usuario y aplica prestigio negativo (solo administradores)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def prestigiodown(self, interaction: discord.Interaction, member: discord.Member, *, reason: str = "Falta de conducta"):
        """
        Slash command: /prestigiodown @usuario [motivo]
        Aplica una penalización de prestigio y puede banear si el total cruza el umbral.
        """
        with SessionLocal() as session:
            record = self._get_prestige_record(session, interaction.guild.id, member.id)

            penalty = round(random.uniform(-3.0, -0.1), 2)
            record.points = round(record.points + penalty, 2)
            session.commit()

            await interaction.response.send_message(
                f"{member.mention} ha perdido {penalty} puntos de prestigio. Total: {record.points:.2f}. Razón: {reason}"
            )

            if record.points <= self.BAN_THRESHOLD:
                await interaction.followup.send(
                    f"{member.mention} ha alcanzado {record.points:.2f} puntos y será expulsado según la regla de prestigio."
                )
                try:
                    await interaction.guild.ban(member, reason="Prestigio -10 o menor")
                except discord.Forbidden:
                    await interaction.followup.send("No tengo permisos para banear a ese usuario.")

    @app_commands.command(name="prestigio", description="Muestra los puntos de prestigio de un usuario")
    async def prestigio(self, interaction: discord.Interaction, member: discord.Member | None = None):
        """
        Slash command: /prestigio [@usuario]
        Muestra el prestigio del usuario mencionado o del invocador si no se especifica.
        """
        target = member or interaction.user
        with SessionLocal() as session:
            record = self._get_prestige_record(session, interaction.guild.id, target.id)
            await interaction.response.send_message(f"{target.mention} tiene {record.points:.2f} puntos de prestigio.")

    @app_commands.command(name="rankprestigio", description="Muestra el ranking de prestigio top 10")
    async def rankprestigio(self, interaction: discord.Interaction):
        """
        Slash command: /rankprestigio
        Devuelve el top 10 de prestigio en el servidor.
        """
        with SessionLocal() as session:
            records = (
                session.query(Prestige)
                .filter_by(guild_id=interaction.guild.id)
                .order_by(Prestige.points.desc())
                .limit(10)
                .all()
            )

        if not records:
            await interaction.response.send_message("No hay datos de prestigio todavía.", ephemeral=True)
            return

        description = []
        for rank, record in enumerate(records, start=1):
            member = interaction.guild.get_member(record.user_id)
            name = member.display_name if member else f"Usuario ID {record.user_id}"
            description.append(f"**{rank}.** {name} — {record.points:.2f}")

        await interaction.response.send_message("\n".join(description))


async def setup(bot):
    await bot.add_cog(PrestigeCog(bot))
