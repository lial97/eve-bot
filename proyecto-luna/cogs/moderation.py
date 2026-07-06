import re
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from config import NEW_ACCOUNT_DAYS
from database import get_or_create_guild_config

# Detecta links de invitación y URLs genéricas en mensajes.
# Se compila una sola vez al importar el módulo (más eficiente que compilar en cada mensaje).
INVITE_PATTERN = re.compile(r"(discord(?:\.gg|app\.com/invite)|https?://\S+)", re.IGNORECASE)


class Moderation(commands.Cog):
    """
    Cog de moderación automática y manual.
    Funciones automáticas (sin comandos):
      - on_member_join: asigna un rol de revisión a cuentas nuevas (< NEW_ACCOUNT_DAYS días)
      - on_message: restringe a usuarios no verificados y borra mensajes sospechosos
    Comandos de staff (prefijo !):
      !verify / !unverify — cambia el estado de verificación de un miembro
      !warn — registra una advertencia formal en el canal de logs de moderación
    Los IDs de roles y canales se leen de GuildConfig (DB), no del .env.
    """

    def __init__(self, bot):
        self.bot = bot

    def _has_verified_role(self, member: discord.Member, config) -> bool:
        # Si no hay rol de verificado configurado, tratamos a todos como verificados
        # para no romper el flujo en servidores sin sistema de verificación.
        if config.role_verified is None:
            return True
        return any(role.id == config.role_verified for role in member.roles)

    def _has_pending_role(self, member: discord.Member, config) -> bool:
        if config.role_not_verified is None:
            return False
        return any(role.id == config.role_not_verified for role in member.roles)

    def _is_suspicious_message(self, message: discord.Message) -> bool:
        """
        Heurísticas para detectar spam o contenido malicioso.
        Las condiciones se pueden ajustar sin tocar la lógica de on_message:
          1. Link de Discord o URL (posible publicidad o phishing)
          2. Más de 4 menciones (mass-ping)
          3. Mensaje largo con muchos puntos (texto de spam típico)
          4. Dos o más URLs en el mismo mensaje
        """
        if message.author.bot:
            return False

        content = message.clean_content.strip()
        if not content:
            return False

        if INVITE_PATTERN.search(content):
            return True

        if len(message.mentions) > 4:
            return True

        # Heurística para texto con muchos puntos: suele indicar listas de precios o spam
        if len(content) > 60 and content.count(".") > 8:
            return True

        if message.content.lower().count("http") >= 2:
            return True

        return False

    async def _report(self, message: discord.Message, description: str) -> None:
        """
        Envía un embed de alerta al canal de logs de moderación.
        Si no hay canal de logs configurado en GuildConfig, usa el canal donde ocurrió el evento.
        El mensaje se trunca a 512 caracteres para no romper el límite de campos de Discord.
        """
        config = get_or_create_guild_config(message.guild.id)
        channel_id = config.mod_logs_channel
        channel = self.bot.get_channel(channel_id) if channel_id else message.channel
        embed = discord.Embed(
            title="Moderación detectada",
            description=description,
            color=discord.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Usuario", value=message.author.mention, inline=True)
        embed.add_field(name="Canal", value=message.channel.mention, inline=True)
        embed.add_field(name="Mensaje", value=message.clean_content[:512] or "(contenido no visible)", inline=False)

        if channel is not None:
            await channel.send(embed=embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """
        Asigna un rol de cuenta nueva si la cuenta tiene menos de NEW_ACCOUNT_DAYS días.
        El umbral se configura en el .env con NEW_ACCOUNT_DAYS (ver config.py).
        El rol de cuenta nueva (role_new_account) se configura en GuildConfig por servidor.
        .replace(tzinfo=None) en created_at elimina el timezone para poder comparar con utcnow().
        """
        config = get_or_create_guild_config(member.guild.id)
        if config.role_new_account is None:
            return

        account_age = datetime.utcnow() - member.created_at.replace(tzinfo=None)
        if account_age < timedelta(days=NEW_ACCOUNT_DAYS):
            role = member.guild.get_role(config.role_new_account)
            if role is not None:
                await member.add_roles(role, reason="Cuenta nueva, aplica rol de revisión")

            if config.mod_logs_channel:
                mod_channel = self.bot.get_channel(config.mod_logs_channel)
                if mod_channel is not None:
                    await mod_channel.send(
                        f"Cuenta nueva detectada: {member.mention}. Edad de cuenta: {account_age.days} días."
                    )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Dos sistemas activos en cada mensaje:
          1. Restricción de canal: si el usuario tiene rol 'no verificado', solo puede
             escribir en el canal de verificación; mensajes en otros canales se borran.
          2. Anti-spam: si el mensaje es sospechoso se borra y se notifica en logs.
        discord.Forbidden se silencia porque el bot puede no tener permiso de eliminar
        mensajes en todos los canales (ej. canales de solo lectura para el bot).
        """
        if message.author.bot or not message.guild:
            return

        config = get_or_create_guild_config(message.guild.id)

        # Restricción de canal para usuarios no verificados
        if config.role_not_verified is not None and config.verification_channel is not None:
            if self._has_pending_role(message.author, config) and not self._has_verified_role(message.author, config):
                if message.channel.id != config.verification_channel:
                    try:
                        await message.delete()
                    except discord.Forbidden:
                        pass
                    await message.channel.send(
                        f"{message.author.mention}, espera a ser verificado antes de escribir en otros canales.",
                        delete_after=10,  # El aviso se borra solo a los 10 segundos
                    )
                    return

        # Anti-spam: detecta y elimina mensajes sospechosos
        if self._is_suspicious_message(message):
            try:
                await message.delete()
            except discord.Forbidden:
                pass

            await self._report(message, "Contenido sospechoso o spam detectado")

    @app_commands.command(name="verify", description="Marca un usuario como verificado (staff)")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def verify(self, interaction: discord.Interaction, member: discord.Member):
        """
        Slash command: /verify @usuario
        Marca al miembro como verificado y elimina el rol de no verificado.
        """
        config = get_or_create_guild_config(interaction.guild.id)
        if config.role_verified is None:
            await interaction.response.send_message("No se ha configurado el rol de verificado.", ephemeral=True)
            return

        role_verified = interaction.guild.get_role(config.role_verified)
        if role_verified is None:
            await interaction.response.send_message("El rol de verificado no existe en este servidor.", ephemeral=True)
            return

        await member.add_roles(role_verified, reason="Usuario verificado por staff")

        if config.role_not_verified is not None:
            role_pending = interaction.guild.get_role(config.role_not_verified)
            if role_pending is not None:
                await member.remove_roles(role_pending, reason="Usuario verificado por staff")

        await interaction.response.send_message(f"{member.mention} ha sido marcado como verificado.", ephemeral=True)

    @app_commands.command(name="unverify", description="Quita verificación a un usuario (staff)")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def unverify(self, interaction: discord.Interaction, member: discord.Member):
        """
        Slash command: /unverify @usuario
        Marca al miembro como no verificado y quita el rol de verificado.
        """
        config = get_or_create_guild_config(interaction.guild.id)
        if config.role_not_verified is None:
            await interaction.response.send_message("No se ha configurado el rol de no verificado.", ephemeral=True)
            return

        role_pending = interaction.guild.get_role(config.role_not_verified)
        if role_pending is None:
            await interaction.response.send_message("El rol de no verificado no existe en este servidor.", ephemeral=True)
            return

        await member.add_roles(role_pending, reason="Usuario marcado como no verificado")
        if config.role_verified is not None:
            role_verified = interaction.guild.get_role(config.role_verified)
            if role_verified is not None:
                await member.remove_roles(role_verified, reason="Usuario desverificado")

        await interaction.response.send_message(f"{member.mention} ha sido marcado como no verificado.", ephemeral=True)

    @app_commands.command(name="warn", description="Envía una advertencia a un usuario (moderadores)")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.describe(reason="Razón de la advertencia")
    async def warn(self, interaction: discord.Interaction, member: discord.Member, *, reason: str = "Sin razón proporcionada"):
        """
        Slash command: /warn @usuario [motivo]
        Envía una advertencia al canal de moderación configurado o al canal actual.
        """
        config = get_or_create_guild_config(interaction.guild.id)
        if config.mod_logs_channel is None:
            await interaction.response.send_message(f"Advertencia: {member.mention} — {reason}")
            return

        mod_channel = self.bot.get_channel(config.mod_logs_channel)
        if mod_channel is None:
            await interaction.response.send_message("No se encontró el canal de moderación configurado.", ephemeral=True)
            return

        embed = discord.Embed(
            title="Advertencia de moderación",
            color=discord.Color.orange(),
            description=reason,
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Usuario", value=member.mention, inline=True)
        embed.add_field(name="Moderador", value=interaction.user.mention, inline=True)

        await mod_channel.send(embed=embed)
        await interaction.response.send_message(f"Advertencia enviada para {member.mention}.")


async def setup(bot):
    await bot.add_cog(Moderation(bot))
