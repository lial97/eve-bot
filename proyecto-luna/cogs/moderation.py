# Importaciones necesarias
import asyncio
import logging
import re
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from config import NEW_ACCOUNT_DAYS
from database import get_or_create_guild_config, add_warning, get_user_warnings, add_to_automod_list, is_module_enabled
from utils.checks import check_module_enabled
from services.automod_service import AutoModService
from services.logging_service import LoggingService
from services.prestige_service import PrestigeService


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

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "moderation")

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

    async def _log(self, guild: discord.Guild, embed: discord.Embed, admin: bool = False) -> None:
        """
        Envía un embed al canal de logs usando el LoggingService centralizado.
        """
        await LoggingService.log_action(self.bot, guild, admin=admin, embed=embed)

    async def _check_moderation_hierarchy(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        verb: str,
        bot_permission: str,
        permission_label: str,
    ) -> bool:
        """
        Valida jerarquía de roles (invocador vs. objetivo, bot vs. objetivo) y el
        permiso propio del bot antes de kick/ban/softban/timeout — los 4 comandos
        repetían este mismo bloque de 3 checks copy-pasteado. Si algo falla, ya
        respondió el mensaje de error correspondiente; el caller debe retornar
        sin hacer nada más.

        verb: infinitivo para los mensajes ("expulsar", "banear", "silenciar").
        bot_permission: atributo de discord.Permissions a chequear (ej. "kick_members").
        permission_label: texto para "No tengo permiso para {permission_label}."
        """
        if member.top_role >= interaction.user.top_role:
            await interaction.response.send_message(
                f"No puedes {verb} a alguien con un rol igual o superior al tuyo.", ephemeral=True
            )
            return False

        if member.top_role >= interaction.guild.me.top_role:
            await interaction.response.send_message(
                f"No puedo {verb} a este usuario porque tiene un rol superior o igual al mío.", ephemeral=True
            )
            return False

        if not getattr(interaction.guild.me.guild_permissions, bot_permission):
            await interaction.response.send_message(
                f"No tengo permiso para {permission_label}.", ephemeral=True
            )
            return False

        return True

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """
        Se ejecuta cuando un nuevo miembro se une al servidor.
        1. Aplica restricciones de cuenta nueva si aplica.
        2. Registra la entrada en los logs.
        """
        if not await asyncio.to_thread(is_module_enabled, member.guild.id, "moderation"):
            return

        config = await asyncio.to_thread(get_or_create_guild_config, member.guild.id)
        
        # 1. Restricción por cuenta nueva
        account_age = datetime.utcnow() - member.created_at.replace(tzinfo=None)
        is_new = account_age < timedelta(days=NEW_ACCOUNT_DAYS)
        
        if is_new and config.role_new_account:
            role_new = member.guild.get_role(config.role_new_account)
            if role_new:
                if role_new < member.guild.me.top_role:
                    try:
                        await member.add_roles(role_new, reason="Cuenta nueva, aplica rol de revisión")
                    except discord.Forbidden:
                        pass
                else:
                    logging.warning(f"No se pudo asignar el rol de cuenta nueva {role_new.name} en {member.guild.name} por jerarquía.")

        # 2. Logs de entrada
        embed = discord.Embed(
            title="Moderación · Nuevo miembro",
            description=f"{member.mention} se unió al servidor.",
            color=discord.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Cuenta creada hace", value=f"{account_age.days} días", inline=True)
        if is_new:
            embed.add_field(name="Aviso", value="⚠️ Cuenta sospechosamente nueva", inline=False)
            
        await self._log(member.guild, embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        """Registra cuando un miembro sale del servidor."""
        if not await asyncio.to_thread(is_module_enabled, member.guild.id, "moderation"):
            return

        embed = discord.Embed(
            title="Moderación · Miembro salió",
            description=f"{member.mention} abandonó el servidor.",
            color=discord.Color.orange(),
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await self._log(member.guild, embed)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        """Registra mensajes eliminados."""
        if message.author.bot or not message.guild:
            return

        if not await asyncio.to_thread(is_module_enabled, message.guild.id, "moderation"):
            return

        embed = discord.Embed(
            title="Mensaje eliminado",
            description=f"En {message.channel.mention} por {message.author.mention}",
            color=discord.Color.red(),
            timestamp=datetime.utcnow()
        )
        content = message.clean_content[:1024] or "(sin contenido de texto)"
        embed.add_field(name="Contenido", value=content, inline=False)
        
        await self._log(message.guild, embed, admin=True)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        """Registra ediciones de mensajes."""
        if before.author.bot or not before.guild or before.content == after.content:
            return

        if not await asyncio.to_thread(is_module_enabled, before.guild.id, "moderation"):
            return

        embed = discord.Embed(
            title="Mensaje editado",
            description=f"En {before.channel.mention} por {before.author.mention}",
            color=discord.Color.blue(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Antes", value=before.clean_content[:512] or "...", inline=False)
        embed.add_field(name="Después", value=after.clean_content[:512] or "...", inline=False)
        
        await self._log(before.guild, embed, admin=True)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """
        Sistemas activos en cada mensaje:
          1. Restricción de canal para no verificados.
          2. AutoModeración por puntuación (Spam, Phishing, Scam).
        """
        if message.author.bot or not message.guild:
            return

        if not await asyncio.to_thread(is_module_enabled, message.guild.id, "moderation"):
            return

        config = await asyncio.to_thread(get_or_create_guild_config, message.guild.id)

        # 1. Restricción de canal para usuarios no verificados
        if config.role_not_verified is not None and config.verification_channel is not None:
            if self._has_pending_role(message.author, config) and not self._has_verified_role(message.author, config):
                if message.channel.id != config.verification_channel:
                    try:
                        await message.delete()
                    except discord.Forbidden:
                        pass
                    await message.channel.send(
                        f"{message.author.mention}, espera a ser verificado antes de escribir en otros canales.",
                        delete_after=10,
                    )
                    return

        # 2. AutoModeración Inteligente (Puntuación)
        if not getattr(config, 'automod_enabled', 0):
            return

        analysis = await AutoModService.analyze_message(message)
        score = analysis["score"]
        
        if score <= 20:
            return

        # Determinar acciones basadas en umbrales configurados
        threshold_warn = getattr(config, 'automod_threshold_warn', 21)
        threshold_delete = getattr(config, 'automod_threshold_delete', 41)
        threshold_timeout = getattr(config, 'automod_threshold_timeout', 61)
        
        rules_str = "\n".join([f"• {rule}" for rule in analysis["rules"]])
        
        # ACCIÓN: 61+ puntos (Borrado + Timeout + Log)
        if score >= threshold_timeout:
            try:
                await message.delete()
                # Penalización automática de prestigio
                await PrestigeService.add_prestige(
                    message.guild.id,
                    message.author.id,
                    -1.0,
                    f"AutoMod: {', '.join(analysis['rules'])}",
                    self.bot
                )
            except discord.Forbidden:
                pass
            
            timeout_min = getattr(config, 'automod_timeout_duration', 10)
            reason = f"AutoMod: Puntuación de riesgo {score} excedida.\nReglas:\n{rules_str}"
            
            try:
                await message.author.timeout(timedelta(minutes=timeout_min), reason=reason)
                warn_msg = f"⚠️ {message.author.mention} ha sido silenciado {timeout_min} min por seguridad (Puntaje: {score})."
            except discord.Forbidden:
                warn_msg = f"⚠️ {message.author.mention}, tu mensaje ha sido borrado por alta sospecha de spam/scam (Puntaje: {score})."
            
            await message.channel.send(warn_msg, delete_after=15)
            await self._report_automod(message, analysis, "Borrado + Timeout")
            return

        # ACCIÓN: 41-60 puntos (Borrado + Aviso + Log)
        if score >= threshold_delete:
            try:
                await message.delete()
                # Penalización automática de prestigio
                await PrestigeService.add_prestige(
                    message.guild.id,
                    message.author.id,
                    -1.0,
                    f"AutoMod: {', '.join(analysis['rules'])}",
                    self.bot
                )
            except discord.Forbidden:
                pass
            
            await message.channel.send(
                f"⚠️ {message.author.mention}, tu mensaje fue eliminado por sospecha de spam (Puntaje: {score}).",
                delete_after=10
            )
            await self._report_automod(message, analysis, "Borrado")
            return

        # ACCIÓN: 21-40 puntos (Aviso al usuario)
        if score >= threshold_warn:
            await message.channel.send(
                f"⚠️ {message.author.mention}, evita enviar contenido sospechoso o enlaces no permitidos.",
                delete_after=10
            )
            # Solo logueamos en admin_logs para no saturar mod_logs si es solo un aviso
            await self._report_automod(message, analysis, "Advertencia Visual", admin_only=True)

    async def _report_automod(self, message: discord.Message, analysis: dict, action: str, admin_only: bool = False) -> None:
        """Genera un reporte detallado del AutoMod."""
        score = analysis["score"]
        rules = "\n".join([f"• {rule}" for rule in analysis["rules"]])
        
        embed = discord.Embed(
            title="AutoMod · Detección de riesgo",
            description=f"**Acción:** {action}",
            color=discord.Color.red() if score >= 41 else discord.Color.orange(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Miembro", value=message.author.mention, inline=True)
        embed.add_field(name="Puntuación", value=str(score), inline=True)
        embed.add_field(name="Canal", value=message.channel.mention, inline=True)
        embed.add_field(name="Reglas Activadas", value=rules or "Ninguna", inline=False)
        
        content = message.clean_content[:512] or "(sin texto)"
        embed.add_field(name="Contenido del Mensaje", value=f"```{content}```", inline=False)
        
        # Detalle de URLs si existen
        if analysis["urls_info"]:
            urls_detail = ""
            for info in analysis["urls_info"][:5]: # Mostrar max 5
                orig = info.get("original_domain", "desconocido")
                final = info.get("final_domain", orig)
                if orig != final:
                    urls_detail += f"• `{orig}` → `{final}`\n"
                else:
                    urls_detail += f"• `{orig}`\n"
            
            if urls_detail:
                embed.add_field(name="Dominios Detectados", value=urls_detail, inline=False)

        await self._log(message.guild, embed, admin=admin_only)

    @app_commands.command(name="verify", description="Marca un usuario como verificado (staff)")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def verify(self, interaction: discord.Interaction, member: discord.Member):
        """
        Slash command: /verify @usuario
        Marca al miembro como verificado y elimina el rol de no verificado.
        """
        if not interaction.guild.me.guild_permissions.manage_roles:
            await interaction.response.send_message("No tengo permiso para gestionar roles en este servidor.", ephemeral=True)
            return

        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        if config.role_verified is None:
            await interaction.response.send_message("No se ha configurado el rol de verificado.", ephemeral=True)
            return

        role_verified = interaction.guild.get_role(config.role_verified)
        if role_verified is None:
            await interaction.response.send_message("El rol de verificado no existe en este servidor.", ephemeral=True)
            return

        if role_verified >= interaction.guild.me.top_role:
            await interaction.response.send_message("No puedo asignar este rol porque es superior o igual a mi rol más alto.", ephemeral=True)
            return

        try:
            await member.add_roles(role_verified, reason="Usuario verificado por staff")

            if config.role_not_verified is not None:
                role_pending = interaction.guild.get_role(config.role_not_verified)
                if role_pending is not None and role_pending < interaction.guild.me.top_role:
                    await member.remove_roles(role_pending, reason="Usuario verificado por staff")

            # Log de verificación
            embed = discord.Embed(
                title="Usuario Verificado",
                description=f"**Usuario:** {member.mention}\n**Moderador:** {interaction.user.mention}",
                color=discord.Color.green(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            
            await interaction.response.send_message(f"{member.mention} ha sido marcado como verificado.")
        except discord.Forbidden:
            await interaction.response.send_message("Error de permisos al intentar gestionar los roles del usuario. Verifica mi posición en la lista de roles.", ephemeral=True)

    @app_commands.command(name="unverify", description="Quita verificación a un usuario (staff)")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def unverify(self, interaction: discord.Interaction, member: discord.Member):
        """
        Slash command: /unverify @usuario
        Marca al miembro como no verificado y quita el rol de verificado.
        """
        if not interaction.guild.me.guild_permissions.manage_roles:
            await interaction.response.send_message("No tengo permiso para gestionar roles en este servidor.", ephemeral=True)
            return

        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        if config.role_not_verified is None:
            await interaction.response.send_message("No se ha configurado el rol de no verificado.", ephemeral=True)
            return

        role_pending = interaction.guild.get_role(config.role_not_verified)
        if role_pending is None:
            await interaction.response.send_message("El rol de no verificado no existe en este servidor.", ephemeral=True)
            return

        if role_pending >= interaction.guild.me.top_role:
            await interaction.response.send_message("No puedo asignar el rol de pendiente porque es superior o igual a mi rol más alto.", ephemeral=True)
            return

        try:
            await member.add_roles(role_pending, reason="Usuario marcado como no verificado")
            if config.role_verified is not None:
                role_verified = interaction.guild.get_role(config.role_verified)
                if role_verified is not None and role_verified < interaction.guild.me.top_role:
                    await member.remove_roles(role_verified, reason="Usuario desverificado")

            # Log de desverificación
            embed = discord.Embed(
                title="Usuario Desverificado",
                description=f"**Usuario:** {member.mention}\n**Moderador:** {interaction.user.mention}",
                color=discord.Color.orange(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            
            await interaction.response.send_message(f"{member.mention} ha sido marcado como no verificado.")
        except discord.Forbidden:
            await interaction.response.send_message("Error de permisos al intentar gestionar los roles del usuario.", ephemeral=True)

    @app_commands.command(name="warn", description="Registra una advertencia para un usuario")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.describe(member="Usuario a advertir", reason="Razón de la advertencia")
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: str):
        """
        Slash command: /warn @usuario [motivo]
        Registra la advertencia en la base de datos y lo notifica en logs.
        """
        await asyncio.to_thread(add_warning, interaction.guild.id, member.id, interaction.user.id, reason)
        
        embed = discord.Embed(
            title="Advertencia Registrada",
            description=f"**Usuario:** {member.mention}\n**Moderador:** {interaction.user.mention}\n**Razón:** {reason}",
            color=discord.Color.orange(),
            timestamp=datetime.utcnow()
        )
        
        await self._log(interaction.guild, embed)
        await interaction.response.send_message(f"Se ha registrado una advertencia para {member.mention}.")
        
        # Opcional: Avisar al usuario por DM
        try:
            await member.send(f"Has recibido una advertencia en **{interaction.guild.name}**.\n**Razón:** {reason}")
        except discord.Forbidden:
            pass

    @app_commands.command(name="warns", description="Muestra el historial de advertencias de un usuario")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def warns(self, interaction: discord.Interaction, member: discord.Member):
        """Slash command: /warns @usuario"""
        warnings = await asyncio.to_thread(get_user_warnings, interaction.guild.id, member.id)
        
        if not warnings:
            await interaction.response.send_message(f"{member.mention} no tiene advertencias registradas.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"Historial de advertencias: {member.display_name}",
            color=discord.Color.yellow(),
            timestamp=datetime.utcnow()
        )
        
        for i, w in enumerate(warnings, 1):
            moderator = self.bot.get_user(w.moderator_id)
            mod_name = moderator.mention if moderator else f"ID: {w.moderator_id}"
            date_str = w.timestamp.strftime("%Y-%m-%d %H:%M")
            embed.add_field(
                name=f"#{i} - {date_str}",
                value=f"**Moderador:** {mod_name}\n**Razón:** {w.reason}",
                inline=False
            )
            
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="kick", description="Expulsa a un miembro del servidor")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
    async def kick(self, interaction: discord.Interaction, member: discord.Member, reason: str = "Sin razón"):
        """Slash command: /kick @usuario [motivo]"""
        if not await self._check_moderation_hierarchy(interaction, member, "expulsar", "kick_members", "expulsar miembros"):
            return

        try:
            await member.kick(reason=f"Por {interaction.user}: {reason}")
            
            embed = discord.Embed(
                title="Moderación · Expulsión",
                description=f"**Miembro:** {member.mention}\n**Moderador:** {interaction.user.mention}\n**Motivo:** {reason}",
                color=discord.Color.red(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            await interaction.response.send_message(f"{member} ha sido expulsado.")
        except discord.Forbidden:
            await interaction.response.send_message("No pude expulsar al miembro. Verifica mis permisos y jerarquía.", ephemeral=True)

    @app_commands.command(name="ban", description="Banea a un miembro del servidor")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban(self, interaction: discord.Interaction, member: discord.Member, reason: str = "Sin razón", delete_message_days: int = 0):
        """Slash command: /ban @usuario [motivo]"""
        if not await self._check_moderation_hierarchy(interaction, member, "banear", "ban_members", "banear miembros"):
            return

        try:
            await member.ban(reason=f"Por {interaction.user}: {reason}", delete_message_days=delete_message_days)
            
            embed = discord.Embed(
                title="Moderación · Baneo",
                description=f"**Miembro:** {member.mention}\n**Moderador:** {interaction.user.mention}\n**Motivo:** {reason}",
                color=discord.Color.dark_red(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            await interaction.response.send_message(f"{member} ha sido baneado.")
        except discord.Forbidden:
            await interaction.response.send_message("No pude banear al miembro. Verifica mis permisos y jerarquía.", ephemeral=True)

    @app_commands.command(name="softban", description="Banea y desbanea inmediatamente a un usuario para limpiar sus mensajes")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    async def softban(self, interaction: discord.Interaction, member: discord.Member, reason: str = "Sin razón"):
        """Slash command: /softban @usuario [motivo]"""
        if not await self._check_moderation_hierarchy(interaction, member, "banear", "ban_members", "banear miembros"):
            return

        try:
            await member.ban(reason=f"Softban por {interaction.user}: {reason}", delete_message_days=1)
            await interaction.guild.unban(member, reason="Softban: limpieza de mensajes completada")
            
            embed = discord.Embed(
                title="Moderación · Softban",
                description=f"**Miembro:** {member.mention}\n**Moderador:** {interaction.user.mention}\n**Motivo:** {reason}",
                color=discord.Color.light_grey(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            await interaction.response.send_message(f"{member} ha sido softbaneado (mensajes limpiados).")
        except discord.Forbidden:
            await interaction.response.send_message("No pude realizar el softban. Verifica mis permisos.", ephemeral=True)

    @app_commands.command(name="unban", description="Quita el baneo a un usuario")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    async def unban(self, interaction: discord.Interaction, user_id: str, reason: str = "Sin razón"):
        """Slash command: /unban <user_id> [motivo]"""
        try:
            user = await self.bot.fetch_user(int(user_id))
            await interaction.guild.unban(user, reason=f"Por {interaction.user}: {reason}")
            
            embed = discord.Embed(
                title="Moderación · Desbaneo",
                description=f"**Miembro:** {user.mention}\n**Moderador:** {interaction.user.mention}\n**Motivo:** {reason}",
                color=discord.Color.green(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            await interaction.response.send_message(f"{user} ha sido desbaneado.")
        except Exception as e:
            await interaction.response.send_message(f"Error al desbanear: {e}", ephemeral=True)

    @app_commands.command(name="timeout", description="Aplica un tiempo muerto a un usuario")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(minutes="Minutos de duración")
    async def timeout(self, interaction: discord.Interaction, member: discord.Member, minutes: int, reason: str = "Sin razón"):
        """Slash command: /timeout @usuario <minutos> [motivo]"""
        if not await self._check_moderation_hierarchy(
            interaction, member, "silenciar", "moderate_members", "aplicar tiempo muerto a miembros"
        ):
            return

        try:
            duration = timedelta(minutes=minutes)
            await member.timeout(duration, reason=f"Por {interaction.user}: {reason}")
            
            embed = discord.Embed(
                title="Usuario en Tiempo Muerto",
                description=f"**Usuario:** {member.mention}\n**Duración:** {minutes} min\n**Moderador:** {interaction.user.mention}\n**Razón:** {reason}",
                color=discord.Color.dark_grey(),
                timestamp=datetime.utcnow()
            )
            await self._log(interaction.guild, embed)
            await interaction.response.send_message(f"{member.mention} ha sido silenciado por {minutes} minutos.")
        except discord.Forbidden:
            await interaction.response.send_message("No pude aplicar el tiempo muerto. Verifica mis permisos.", ephemeral=True)

    @app_commands.command(name="purge", description="Elimina una cantidad de mensajes de un canal")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.describe(amount="Cantidad de mensajes a eliminar (1-500)")
    async def purge(self, interaction: discord.Interaction, amount: int):
        """Slash command: /purge <cantidad>"""
        if not 1 <= amount <= 500:
            await interaction.response.send_message("La cantidad debe estar entre 1 y 500.", ephemeral=True)
            return

        if not interaction.guild.me.guild_permissions.manage_messages:
            await interaction.response.send_message("No tengo permiso para eliminar mensajes en este canal.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        try:
            deleted = await interaction.channel.purge(limit=amount)
        except discord.Forbidden:
            await interaction.followup.send("No pude eliminar mensajes. Verifica mis permisos en este canal.", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.followup.send(f"Error al eliminar mensajes: {e}", ephemeral=True)
            return

        embed = discord.Embed(
            title="Canal Limpiado",
            description=f"**Canal:** {interaction.channel.mention}\n**Mensajes eliminados:** {len(deleted)}\n**Moderador:** {interaction.user.mention}",
            color=discord.Color.purple(),
            timestamp=datetime.utcnow()
        )
        await self._log(interaction.guild, embed, admin=True)
        await interaction.followup.send(f"Se han eliminado {len(deleted)} mensajes.", ephemeral=True)

    @app_commands.command(name="slowmode", description="Establece el modo lento en un canal")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.describe(seconds="Segundos de espera entre mensajes (0-21600, el máximo que permite Discord)")
    async def slowmode(self, interaction: discord.Interaction, seconds: int):
        """Slash command: /slowmode <segundos>"""
        if not 0 <= seconds <= 21600:
            await interaction.response.send_message(
                "Los segundos deben estar entre 0 (desactivado) y 21600 (6 horas, el máximo de Discord).",
                ephemeral=True,
            )
            return

        if not interaction.guild.me.guild_permissions.manage_channels:
            await interaction.response.send_message("No tengo permiso para editar este canal.", ephemeral=True)
            return

        try:
            await interaction.channel.edit(slowmode_delay=seconds)
        except discord.Forbidden:
            await interaction.response.send_message("No pude cambiar el modo lento. Verifica mis permisos en este canal.", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(f"Error al cambiar el modo lento: {e}", ephemeral=True)
            return

        embed = discord.Embed(
            title="Modo Lento Actualizado",
            description=f"**Canal:** {interaction.channel.mention}\n**Segundos:** {seconds}\n**Moderador:** {interaction.user.mention}",
            color=discord.Color.blue(),
            timestamp=datetime.utcnow()
        )
        await self._log(interaction.guild, embed)
        await interaction.response.send_message(f"Modo lento establecido en {seconds} segundos.")


    @app_commands.command(name="addscam", description="Agrega un dominio o palabra a la lista negra de scam")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def addscam(self, interaction: discord.Interaction, item: str):
        """Agrega un item a la lista de scam (dominio o palabra)."""
        await asyncio.to_thread(add_to_automod_list, interaction.guild.id, "blacklist", item)
        await interaction.response.send_message(f"✅ `{item}` agregado a la lista negra de scam.", ephemeral=True)

    @app_commands.command(name="addpermitido", description="Agrega un dominio a la lista blanca")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def addpermitido(self, interaction: discord.Interaction, dominio: str):
        """Agrega un dominio a la lista blanca."""
        await asyncio.to_thread(add_to_automod_list, interaction.guild.id, "whitelist", dominio)
        await interaction.response.send_message(f"✅ `{dominio}` agregado a la lista blanca.", ephemeral=True)

    @app_commands.command(name="verificarmensaje", description="Analiza un texto para ver su puntaje de AutoMod")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def verificarmensaje(self, interaction: discord.Interaction, texto: str):
        """Analiza un texto simulado y muestra el puntaje."""
        await interaction.response.defer(ephemeral=True)
        
        # Simulamos un mensaje para el análisis
        # Nota: Algunos criterios como velocidad o duplicados no se verán igual
        # pero el análisis de texto y URLs sí funcionará.
        class MockMessage:
            def __init__(self, content, author, guild, channel):
                self.content = content
                self.author = author
                self.guild = guild
                self.channel = channel
                self.attachments = []
                self.mentions = []

        mock_msg = MockMessage(texto, interaction.user, interaction.guild, interaction.channel)
        analysis = await AutoModService.analyze_message(mock_msg)
        
        score = analysis["score"]
        rules = "\n".join([f"• {rule}" for rule in analysis["rules"]])
        
        embed = discord.Embed(
            title="🔍 Resultado del Análisis Manual",
            color=discord.Color.blue()
        )
        embed.add_field(name="Texto", value=f"```{texto[:500]}```", inline=False)
        embed.add_field(name="Puntaje", value=str(score), inline=True)
        embed.add_field(name="Reglas Detectadas", value=rules or "Ninguna", inline=False)
        
        await interaction.followup.send(embed=embed, ephemeral=True)

async def setup(bot):
    await bot.add_cog(Moderation(bot))
