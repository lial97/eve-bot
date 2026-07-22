import asyncio

import discord
from discord import app_commands
from discord.ext import commands
from database import is_module_enabled
from services.autorole_service import AutoRoleService
from utils.checks import check_module_enabled
from utils.helpers import safe_role_mention

class AutoRole(commands.Cog):
    """Cog para gestionar la asignación automática de roles a nuevos miembros."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "autorole")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Se dispara cuando un nuevo miembro entra al servidor."""
        if not await asyncio.to_thread(is_module_enabled, member.guild.id, "autorole"):
            return
        await AutoRoleService.assign_role_to_member(member, self.bot)

    # Grupo de comandos /autorole
    autorole = app_commands.Group(name="autorole", description="Configuración del sistema de AutoRol")

    @autorole.command(name="set", description="Configura el rol que recibirán los nuevos miembros al entrar.")
    @app_commands.describe(role="El rol que se asignará automáticamente.")
    @app_commands.default_permissions(administrator=True)
    async def set_role(self, interaction: discord.Interaction, role: discord.Role):
        """Slash command: /autorole set [role]"""
        success, message = await AutoRoleService.set_auto_role(interaction.guild, role)
        await interaction.response.send_message(message, ephemeral=True)

    @autorole.command(name="view", description="Muestra el rol configurado actualmente para AutoRol.")
    @app_commands.default_permissions(administrator=True)
    async def view_role(self, interaction: discord.Interaction):
        """Slash command: /autorole view"""
        role = await AutoRoleService.get_auto_role(interaction.guild)
        
        if role:
            await interaction.response.send_message(
                f"ℹ️ El AutoRol configurado actualmente es: {safe_role_mention(interaction.guild.id, role.id)}",
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                "❌ No hay ningún AutoRol configurado en este servidor.",
                ephemeral=True
            )

    @autorole.command(name="disable", description="Desactiva el sistema de AutoRol.")
    @app_commands.default_permissions(administrator=True)
    async def disable_role(self, interaction: discord.Interaction):
        """Slash command: /autorole disable"""
        success, message = await AutoRoleService.disable_auto_role(interaction.guild)
        await interaction.response.send_message(message, ephemeral=True)

async def setup(bot: commands.Bot):
    """Función obligatoria para cargar el cog en el bot."""
    await bot.add_cog(AutoRole(bot))
