import asyncio

import discord
import logging
from database import get_or_create_guild_config, is_module_enabled, update_guild_config
from services.logging_service import LoggingService
from utils.helpers import safe_role_mention

logger = logging.getLogger(__name__)

class AutoRoleService:
    """Service to handle business logic for the AutoRole system."""

    @staticmethod
    async def set_auto_role(guild: discord.Guild, role: discord.Role):
        """
        Validates and sets the auto-assign role for a guild.
        Returns (success: bool, message: str).
        """
        # Validation: @everyone
        if role.is_default():
            return False, "❌ No se puede configurar @everyone como AutoRol."

        # Validation: Bot permissions
        if not guild.me.guild_permissions.manage_roles:
            return False, "❌ El bot no tiene permiso para gestionar roles (`Manage Roles`)."

        # Validation: Hierarchy
        if role >= guild.me.top_role:
            return False, "❌ El rol seleccionado es superior o igual al rol más alto del bot."

        # Validation: Managed roles (integrations)
        if role.managed:
            return False, "❌ El rol seleccionado es gestionado por una integración y no puede asignarse manualmente."

        # Persistencia vía update_guild_config (limpia el caché de get_or_create_guild_config)
        config = await asyncio.to_thread(get_or_create_guild_config, guild.id)
        is_update = config.role_auto_assign is not None

        await asyncio.to_thread(update_guild_config, guild.id, role_auto_assign=role.id)
        role_display = safe_role_mention(guild.id, role.id)

        if is_update:
            return True, f"✅ El AutoRol ha sido actualizado.\n\nNuevo rol:\n{role_display}"
        else:
            return True, f"✅ El AutoRol se ha configurado correctamente.\n\nRol:\n{role_display}"

    @staticmethod
    async def get_auto_role(guild: discord.Guild):
        """
        Retrieves the current auto-assign role for a guild.
        Returns the discord.Role object or None.
        """
        config = await asyncio.to_thread(get_or_create_guild_config, guild.id)
        if not config.role_auto_assign:
            return None

        role = guild.get_role(config.role_auto_assign)
        return role

    @staticmethod
    async def disable_auto_role(guild: discord.Guild):
        """
        Disables the auto-assign role for a guild.
        Returns (success: bool, message: str).
        """
        await asyncio.to_thread(update_guild_config, guild.id, role_auto_assign=None)
        return True, "✅ El AutoRol ha sido desactivado."

    @staticmethod
    async def assign_role_to_member(member: discord.Member, bot: discord.Client):
        """
        Logic for assigning the configured role to a new member.
        Called on member join event.
        """
        guild = member.guild
        if not await asyncio.to_thread(is_module_enabled, guild.id, "autorole"):
            return

        config = await asyncio.to_thread(get_or_create_guild_config, guild.id)

        if not config.role_auto_assign:
            return

        role = guild.get_role(config.role_auto_assign)
        if not role:
            logger.warning("[AutoRole] Role %s not found in guild %s", config.role_auto_assign, guild.id)
            return

        # Check permissions and hierarchy again before assigning
        if not guild.me.guild_permissions.manage_roles:
            logger.error("[AutoRole] Missing Manage Roles permission in %s", guild.name)
            return

        if role >= guild.me.top_role:
            logger.error("[AutoRole] Role %s is too high for the bot in %s", role.name, guild.name)
            return

        try:
            await member.add_roles(role, reason="AutoRol: Nuevo miembro unido.")
            logger.info("[AutoRole] Assigned %s to %s in %s", role.name, member.name, guild.name)

            await LoggingService.log_action(
                bot, guild,
                "Auto-rol · Asignación",
                f"Se asignó el rol {safe_role_mention(guild.id, role.id)} al unirse al servidor.",
                discord.Color.blue(),
                subject=member,
            )
        except Exception as e:
            logger.exception("[AutoRole] Error assigning role to %s: %s", member.name, e)
