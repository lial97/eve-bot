import random
from datetime import datetime, timedelta

import discord
from discord.ext import commands

from database import Prestige, SessionLocal


class PrestigeCog(commands.Cog):
    """
    Cog del sistema de prestigio — registra el comportamiento de los miembros con puntos.
    Reglas del sistema (según el plan de desarrollo):
      - Todos empiezan en 0.0 puntos.
      - Sube +0.1 por mensaje, máximo una vez por minuto (evita farming).
      - Baja entre -0.1 y -3.0 puntos con !prestigiodown (valor aleatorio).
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

    @commands.command(name="prestigiodown")
    @commands.has_permissions(administrator=True)
    async def prestigiodown(self, ctx: commands.Context, member: discord.Member, *, reason: str = "Falta de conducta"):
        """
        Comando de prefijo: !prestigiodown @usuario [motivo]  (solo administradores)
        Aplica una penalización aleatoria entre -0.1 y -3.0 puntos.
        El valor aleatorio añade incertidumbre para que el sistema sea menos predecible.
        Si los puntos llegan a BAN_THRESHOLD (-10), ejecuta el ban automáticamente.
        Ejemplo: !prestigiodown @usuario Lenguaje inapropiado en el canal general
        """
        with SessionLocal() as session:
            record = self._get_prestige_record(session, ctx.guild.id, member.id)

            # Penalización aleatoria negativa (el signo negativo ya está en el rango)
            penalty = round(random.uniform(-3.0, -0.1), 2)
            record.points = round(record.points + penalty, 2)
            session.commit()

            await ctx.send(
                f"{member.mention} ha perdido {penalty} puntos de prestigio. Total: {record.points:.2f}. Razón: {reason}"
            )

            # Verificamos si el usuario cruzó el umbral de ban después de aplicar la penalización
            if record.points <= self.BAN_THRESHOLD:
                await ctx.send(
                    f"{member.mention} ha alcanzado {record.points:.2f} puntos y será expulsado según la regla de prestigio."
                )
                try:
                    await ctx.guild.ban(member, reason="Prestigio -10 o menor")
                except discord.Forbidden:
                    # Puede fallar si el miembro tiene un rol más alto que el bot
                    await ctx.send("No tengo permisos para banear a ese usuario.")

    @commands.command(name="prestigio")
    async def prestigio(self, ctx: commands.Context, member: discord.Member = None):
        """
        Comando de prefijo: !prestigio [@usuario]
        Sin argumento: muestra los puntos del propio autor del comando.
        Con argumento: muestra los puntos del usuario mencionado.
        Cualquier miembro puede consultar el prestigio de cualquier otro.
        """
        target = member or ctx.author  # Si no se menciona a nadie, se consulta a uno mismo
        with SessionLocal() as session:
            record = self._get_prestige_record(session, ctx.guild.id, target.id)
            await ctx.send(f"{target.mention} tiene {record.points:.2f} puntos de prestigio.")

    @commands.command(name="rankprestigio")
    async def rankprestigio(self, ctx: commands.Context):
        """
        Comando de prefijo: !rankprestigio
        Muestra el top 10 de miembros con más puntos de prestigio en el servidor.
        Si un usuario ya no está en el servidor, muestra su ID en lugar del nombre.
        Ordenado de mayor a menor puntuación.
        """
        with SessionLocal() as session:
            records = (
                session.query(Prestige)
                .filter_by(guild_id=ctx.guild.id)
                .order_by(Prestige.points.desc())  # Mayor puntaje primero
                .limit(10)
                .all()
            )

        if not records:
            await ctx.send("No hay datos de prestigio todavía.")
            return

        description = []
        for rank, record in enumerate(records, start=1):
            member = ctx.guild.get_member(record.user_id)
            # get_member() retorna None si el usuario abandonó el servidor
            name = member.display_name if member else f"Usuario ID {record.user_id}"
            description.append(f"**{rank}.** {name} — {record.points:.2f}")

        await ctx.send("\n".join(description))


async def setup(bot):
    await bot.add_cog(PrestigeCog(bot))
