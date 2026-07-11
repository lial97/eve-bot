import discord
from discord import app_commands
from discord.ext import commands

from database import get_or_create_guild_config, update_guild_config, is_module_enabled
from utils.checks import check_module_enabled
from services.logging_service import LoggingService

DEFAULT_WELCOME_MESSAGE = (
    "Para continuar debes:\n\n"
    "* Leer y aceptar las reglas.\n"
    "* Presentarte indicando:\n\n"
    "  * Nombre de tu personaje en EVE.\n"
    "  * Tu rol en el juego.\n"
    "  * De qué país eres.\n"
    "  * Adjuntar una captura."
)


class Welcome(commands.Cog):
    """
    Cog de bienvenida — permite personalizar el mensaje de bienvenida por servidor.
    """

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "welcome")

    def format_welcome_message(self, message: str, member: discord.Member) -> str:
        """Reemplaza las variables dinámicas en el mensaje de bienvenida."""
        variables = {
            "{user}": member.mention,
            "{username}": member.name,
            "{display_name}": member.display_name,
            "{server}": member.guild.name,
            "{member_count}": str(member.guild.member_count),
        }
        
        formatted_message = message
        for var, value in variables.items():
            formatted_message = formatted_message.replace(var, value)
        
        return formatted_message

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Se dispara cuando un nuevo miembro entra al servidor."""
        if not is_module_enabled(member.guild.id, "welcome"):
            return

        config = get_or_create_guild_config(member.guild.id)

        # 1. Comprobar si el sistema está habilitado
        if not config.welcome_enabled:
            return

        # 2. Comprobar si hay canal configurado
        if not config.welcome_channel:
            return

        canal = self.bot.get_channel(config.welcome_channel)
        if canal is None:
            # Intentar obtenerlo si no está en caché (fetch)
            try:
                canal = await self.bot.fetch_channel(config.welcome_channel)
            except Exception:
                print(f"ERROR: No se pudo encontrar el canal {config.welcome_channel} en el servidor {member.guild.name}")
                return

        # 3. Comprobar permisos
        permissions = canal.permissions_for(member.guild.me)
        if not permissions.send_messages:
            print(f"ERROR: El bot no tiene permiso para enviar mensajes en el canal {canal.name} del servidor {member.guild.name}")
            return

        # 4. Preparar el mensaje
        raw_message = config.welcome_message or DEFAULT_WELCOME_MESSAGE
        mensaje = self.format_welcome_message(raw_message, member)

        # 5. Enviar
        try:
            await canal.send(mensaje)
        except Exception as e:
            print(f"ERROR enviando mensaje de bienvenida: {e}")

    # Grupo de comandos /welcome
    welcome_group = app_commands.Group(name="welcome", description="Configuración del sistema de bienvenida")

    @welcome_group.command(name="set_message", description="Establece el mensaje de bienvenida personalizado")
    @app_commands.describe(mensaje="El mensaje de bienvenida (usa {user}, {server}, etc.)")
    @app_commands.default_permissions(administrator=True)
    async def set_message(self, interaction: discord.Interaction, mensaje: str):
        update_guild_config(interaction.guild.id, welcome_message=mensaje)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Bienvenida: Mensaje",
            "Se ha actualizado el mensaje de bienvenida.",
            discord.Color.blue(),
            interaction.user
        )
        await interaction.response.send_message("✅ Mensaje de bienvenida actualizado.", ephemeral=True)

    @welcome_group.command(name="set_channel", description="Configura el canal donde se enviará el mensaje de bienvenida")
    @app_commands.describe(canal="El canal de texto de destino")
    @app_commands.default_permissions(administrator=True)
    async def set_channel(self, interaction: discord.Interaction, canal: discord.TextChannel):
        update_guild_config(interaction.guild.id, welcome_channel=canal.id)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Bienvenida: Canal",
            f"El canal de bienvenida ha sido cambiado a {canal.mention}.",
            discord.Color.blue(),
            interaction.user
        )
        await interaction.response.send_message(f"✅ Canal de bienvenida establecido en {canal.mention}.", ephemeral=True)

    @welcome_group.command(name="enable", description="Activa el sistema de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def enable(self, interaction: discord.Interaction):
        update_guild_config(interaction.guild.id, welcome_enabled=1)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Bienvenida: Activada",
            "El sistema de bienvenida ha sido activado.",
            discord.Color.green(),
            interaction.user
        )
        await interaction.response.send_message("✅ Sistema de bienvenida activado.", ephemeral=True)

    @welcome_group.command(name="disable", description="Desactiva el sistema de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def disable(self, interaction: discord.Interaction):
        update_guild_config(interaction.guild.id, welcome_enabled=0)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Bienvenida: Desactivada",
            "El sistema de bienvenida ha sido desactivado.",
            discord.Color.red(),
            interaction.user
        )
        await interaction.response.send_message("✅ Sistema de bienvenida desactivado.", ephemeral=True)

    @welcome_group.command(name="status", description="Muestra la configuración actual de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def status(self, interaction: discord.Interaction):
        config = get_or_create_guild_config(interaction.guild.id)
        canal = f"<#{config.welcome_channel}>" if config.welcome_channel else "No configurado"
        estado = "Activado" if config.welcome_enabled else "Desactivado"
        mensaje = config.welcome_message or DEFAULT_WELCOME_MESSAGE
        
        embed = discord.Embed(title="Configuración de Bienvenida", color=discord.Color.blue())
        embed.add_field(name="Estado", value=estado, inline=True)
        embed.add_field(name="Canal", value=canal, inline=True)
        embed.add_field(name="Mensaje Actual", value=f"```\n{mensaje}\n```", inline=False)
        embed.set_footer(text="Variables disponibles: {user}, {username}, {display_name}, {server}, {member_count}")
        
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @welcome_group.command(name="reset", description="Restaura la configuración predeterminada de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def reset(self, interaction: discord.Interaction):
        update_guild_config(interaction.guild.id, welcome_message=None, welcome_enabled=0)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración de Bienvenida: Reiniciada",
            "La configuración de bienvenida ha sido restaurada a los valores por defecto.",
            discord.Color.orange(),
            interaction.user
        )
        await interaction.response.send_message("✅ Configuración de bienvenida restaurada a los valores por defecto (desactivado y mensaje original).", ephemeral=True)

    @welcome_group.command(name="preview", description="Muestra una vista previa del mensaje de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def preview(self, interaction: discord.Interaction):
        config = get_or_create_guild_config(interaction.guild.id)
        raw_message = config.welcome_message or DEFAULT_WELCOME_MESSAGE
        mensaje = self.format_welcome_message(raw_message, interaction.user)
        
        await interaction.response.send_message(f"**Vista previa del mensaje:**\n\n{mensaje}", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Welcome(bot))
