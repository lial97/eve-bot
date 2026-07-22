import asyncio
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import INACTIVITY_DAYS
from database import MemberActivity, get_or_create_guild_config, SessionLocal, is_module_enabled
from services.logging_service import LoggingService
from utils.checks import check_module_enabled


def _touch_member_activity(guild_id: int, user_id: int) -> None:
    """Actualiza (o crea) el registro de última actividad. Síncrona a propósito:
    el caller la ejecuta en un hilo aparte con asyncio.to_thread (SQLAlchemy/SQLite
    son bloqueantes)."""
    with SessionLocal() as session:
        activity = (
            session.query(MemberActivity)
            .filter_by(guild_id=guild_id, user_id=user_id)
            .first()
        )
        if activity is None:
            # Primera vez que el miembro escribe: creamos su registro
            activity = MemberActivity(
                guild_id=guild_id,
                user_id=user_id,
                last_active=datetime.utcnow(),
            )
            session.add(activity)
        else:
            # Ya existe: solo actualizamos la fecha
            activity.last_active = datetime.utcnow()
        session.commit()


def _get_guild_activity_map(guild_id: int) -> dict[int, datetime]:
    """Igual que _touch_member_activity: I/O síncrono aislado para hilo aparte."""
    with SessionLocal() as session:
        all_activity = (
            session.query(MemberActivity)
            .filter(MemberActivity.guild_id == guild_id)
            .all()
        )
    return {a.user_id: a.last_active for a in all_activity}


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

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "roles")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Actualiza la fecha de última actividad del miembro en cada mensaje.
        Si el miembro no tiene registro en la DB todavía, crea uno nuevo.
        Ignoramos bots y mensajes de DMs (solo registramos actividad en servidores).
        Si el miembro tenía el rol de Inactivo puesto, se lo quitamos al instante
        (antes esto solo pasaba en el ciclo de 24h de check_inactivity).
        """
        if message.author.bot or not message.guild:
            return

        if not await asyncio.to_thread(is_module_enabled, message.guild.id, "roles"):
            return

        await asyncio.to_thread(_touch_member_activity, message.guild.id, message.author.id)

        # Quitar el rol de Inactivo al instante si el miembro lo tenía puesto
        config = await asyncio.to_thread(get_or_create_guild_config, message.guild.id)
        if config.role_inactive is None:
            return

        inactive_role = message.guild.get_role(config.role_inactive)
        if inactive_role is None or inactive_role not in message.author.roles:
            return

        try:
            await message.author.remove_roles(inactive_role, reason="Usuario volvió a escribir")
            await LoggingService.log_action(
                self.bot, message.guild,
                "Inactividad · Rol retirado",
                "El miembro volvió a participar y ya no se considera inactivo.",
                discord.Color.green(),
                subject=message.author,
            )
        except discord.Forbidden:
            pass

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
            if not await asyncio.to_thread(is_module_enabled, guild.id, "roles"):
                continue

            config = await asyncio.to_thread(get_or_create_guild_config, guild.id)
            if config.role_inactive is None:
                continue

            inactive_role = guild.get_role(config.role_inactive)
            if inactive_role is None:
                continue

            # Obtener toda la actividad del guild de una sola vez para evitar miles de queries
            activity_map = await asyncio.to_thread(_get_guild_activity_map, guild.id)

            # --- PASADA 1: asignar rol a inactivos ---
            # Solo iteramos sobre los miembros que el bot puede ver y que no son bots
            for member in guild.members:
                if member.bot:
                    continue

                last_active = activity_map.get(member.id)

                if last_active is None:
                    # Sin ningún registro de actividad: no podemos confirmar que esté
                    # inactivo (puede ser por un corte temporal del tracking, no porque
                    # la persona no hable). Si por error quedó con el rol puesto, se lo
                    # quitamos aquí mismo — esto además sirve para auto-reparar a quien
                    # haya quedado mal marcado por el incidente de módulos cruzados.
                    if inactive_role in member.roles:
                        try:
                            await member.remove_roles(inactive_role, reason="Sin registro de actividad — se retira la marca por precaución")
                            await LoggingService.log_action(
                                self.bot, guild,
                                "Inactividad · Reparación automática",
                                "Se retiró el rol **Inactivo** por falta de historial de actividad (medida de precaución).",
                                discord.Color.green(),
                                subject=member,
                            )
                        except discord.Forbidden:
                            pass
                    continue

                # --- PASADA 1: asignar rol a inactivos ---
                if last_active < threshold:
                    if inactive_role not in member.roles:
                        try:
                            await member.add_roles(inactive_role, reason=f"Inactividad de {INACTIVITY_DAYS} días")
                            await LoggingService.log_action(
                                self.bot, guild,
                                "Inactividad · Rol asignado",
                                f"Sin actividad registrada en los últimos **{INACTIVITY_DAYS}** días.",
                                discord.Color.dark_grey(),
                                subject=member,
                            )
                        except discord.Forbidden:
                            pass

                # --- PASADA 2: quitar rol a quienes volvieron a estar activos ---
                else:
                    if inactive_role in member.roles:
                        try:
                            await member.remove_roles(inactive_role, reason="Usuario activo otra vez")
                            await LoggingService.log_action(
                                self.bot, guild,
                                "Inactividad · Rol retirado",
                                "El miembro volvió a estar activo y ya no requiere el rol **Inactivo**.",
                                discord.Color.green(),
                                subject=member,
                            )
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
