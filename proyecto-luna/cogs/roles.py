from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import INACTIVITY_DAYS
from database import MemberActivity, get_or_create_guild_config, SessionLocal


class Roles(commands.Cog):
    """
    Cog para gestión automática del rol de inactividad.
    Lógica en dos partes:
      1. on_message → registra en DB cada vez que un miembro escribe (actualiza last_active)
      2. check_inactivity → corre cada 24h y asigna/quita el rol Inactivo según last_active
    El umbral de días se configura con INACTIVITY_DAYS en el .env (por defecto 90 días).
    """

    def __init__(self, bot):
        self.bot = bot
        # Iniciamos el loop aquí (no en on_ready) porque before_inactivity_check
        # ya se encarga de esperar a que el bot esté listo antes de la primera ejecución.
        self.check_inactivity.start()

    def cog_unload(self):
        # Cancelamos el loop al descargar el cog para no dejar tareas huérfanas en memoria
        self.check_inactivity.cancel()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Actualiza la fecha de última actividad del miembro en cada mensaje.
        Si el miembro no tiene registro en la DB todavía, crea uno nuevo.
        Ignoramos bots y mensajes de DMs (solo registramos actividad en servidores).
        """
        if message.author.bot or not message.guild:
            return

        with SessionLocal() as session:
            activity = (
                session.query(MemberActivity)
                .filter_by(guild_id=message.guild.id, user_id=message.author.id)
                .first()
            )
            if activity is None:
                # Primera vez que el miembro escribe: creamos su registro
                activity = MemberActivity(
                    guild_id=message.guild.id,
                    user_id=message.author.id,
                    last_active=datetime.utcnow(),
                )
                session.add(activity)
            else:
                # Ya existe: solo actualizamos la fecha
                activity.last_active = datetime.utcnow()
            session.commit()

    @tasks.loop(hours=24)
    async def check_inactivity(self):
        """
        Tarea que corre cada 24 horas y sincroniza el rol Inactivo en todos los servidores.
        Hace dos pasadas por servidor:
          1. Asigna el rol a miembros cuyo last_active sea anterior al umbral.
          2. Quita el rol a miembros que ya estaban marcados pero volvieron a estar activos.
        discord.Forbidden se silencia intencionalmente: si el bot no puede tocar un rol
        (ej. rol más alto que el bot) simplemente lo omite sin romper el loop.
        """
        # Fecha límite: cualquier last_active anterior a esto = inactivo
        threshold = datetime.utcnow() - timedelta(days=INACTIVITY_DAYS)

        for guild in self.bot.guilds:
            config = get_or_create_guild_config(guild.id)
            # Si el servidor no tiene configurado el rol Inactivo, no hay nada que hacer
            if config.role_inactive is None:
                continue

            inactive_role = guild.get_role(config.role_inactive)
            # get_role() retorna None si el rol fue eliminado del servidor
            if inactive_role is None:
                continue

            # --- PASADA 1: asignar rol a inactivos ---
            with SessionLocal() as session:
                inactive_members = (
                    session.query(MemberActivity)
                    .filter(MemberActivity.guild_id == guild.id)
                    .filter(MemberActivity.last_active < threshold)
                    .all()
                )

                for record in inactive_members:
                    member = guild.get_member(record.user_id)
                    # get_member() retorna None si el usuario ya no está en el servidor
                    if member is None or member.bot:
                        continue

                    if inactive_role not in member.roles:
                        try:
                            await member.add_roles(inactive_role, reason="Inactividad de 90 días")
                        except discord.Forbidden:
                            pass  # El bot no tiene jerarquía suficiente para este miembro

            # --- PASADA 2: quitar rol a quienes volvieron a estar activos ---
            for member in guild.members:
                if member.bot:
                    continue
                if inactive_role not in member.roles:
                    continue  # Solo procesamos a los que ya tienen el rol Inactivo

                with SessionLocal() as session:
                    activity = (
                        session.query(MemberActivity)
                        .filter_by(guild_id=guild.id, user_id=member.id)
                        .first()
                    )
                    # Si tiene actividad reciente, le quitamos el rol Inactivo
                    if activity is not None and activity.last_active >= threshold:
                        try:
                            await member.remove_roles(inactive_role, reason="Usuario activo otra vez")
                        except discord.Forbidden:
                            pass

    @check_inactivity.before_loop
    async def before_inactivity_check(self):
        # Espera a que el bot termine de conectarse antes de empezar el loop.
        # Sin esto el loop arrancaría antes de que guild.members esté disponible.
        await self.bot.wait_until_ready()

    @app_commands.command(name="inactividad", description="Forza la revisión de inactividad manualmente")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def inactivity(self, interaction: discord.Interaction):
        """
        Slash command: /inactividad
        Ejecuta inmediatamente la revisión de inactividad del servidor.
        """
        await interaction.response.defer(ephemeral=True)
        await self.check_inactivity()
        await interaction.followup.send("Revisión de inactividad completada.")


async def setup(bot):
    await bot.add_cog(Roles(bot))
