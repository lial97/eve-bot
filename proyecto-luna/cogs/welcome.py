import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from database import get_or_create_guild_config, update_guild_config, is_module_enabled
from utils.checks import check_module_enabled
from services.logging_service import LoggingService

logger = logging.getLogger(__name__)

DEFAULT_WELCOME_MESSAGE = (
    "Para continuar debes:\n\n"
    "* Leer y aceptar las reglas.\n"
    "* Presentarte indicando:\n\n"
    "  * Nombre de tu personaje en EVE.\n"
    "  * Tu rol en el juego.\n"
    "  * De qué país eres.\n"
    "  * Adjuntar una captura."
)


class WelcomeMessageModal(discord.ui.Modal, title="Mensaje de bienvenida"):
    """Modal con TextInput 'paragraph' — a diferencia de un parámetro de slash
    command normal (una sola línea en el cliente de Discord), este campo sí
    admite saltos de línea con Enter."""

    def __init__(self, cog: "Welcome", current_message: str):
        super().__init__()
        self.cog = cog
        self.mensaje = discord.ui.TextInput(
            label="Mensaje de bienvenida",
            style=discord.TextStyle.paragraph,
            placeholder="Usa {user}, {server}, etc. Puedes escribir varias líneas.",
            default=current_message,
            max_length=2000,
            required=True,
        )
        self.add_item(self.mensaje)

    async def on_submit(self, interaction: discord.Interaction):
        texto = str(self.mensaje.value)
        await asyncio.to_thread(update_guild_config, interaction.guild.id, welcome_message=texto)
        await LoggingService.log_action(
            self.cog.bot, interaction.guild,
            "Bienvenida · Mensaje actualizado",
            "Se guardó un nuevo mensaje de bienvenida personalizado.",
            discord.Color.blue(),
            actor=interaction.user,
        )
        await interaction.response.send_message("✅ Mensaje de bienvenida actualizado.", ephemeral=True)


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
        if not await asyncio.to_thread(is_module_enabled, member.guild.id, "welcome"):
            return

        config = await asyncio.to_thread(get_or_create_guild_config, member.guild.id)

        # "Activo" = hay canal configurado. Ya no usamos welcome_enabled:
        # el módulo se controla con /togglemodulo; el canal decide si hay
        # algo que enviar (ver bitácora 2026-07-13).
        if not config.welcome_channel:
            return

        canal = self.bot.get_channel(config.welcome_channel)
        if canal is None:
            # Intentar obtenerlo si no está en caché (fetch)
            try:
                canal = await self.bot.fetch_channel(config.welcome_channel)
            except Exception:
                logger.exception(
                    "No se pudo encontrar el canal %s en el servidor %s",
                    config.welcome_channel, member.guild.name,
                )
                return

        permissions = canal.permissions_for(member.guild.me)
        if not permissions.send_messages:
            logger.warning(
                "El bot no tiene permiso para enviar mensajes en el canal %s del servidor %s",
                canal.name, member.guild.name,
            )
            return

        raw_message = config.welcome_message or DEFAULT_WELCOME_MESSAGE
        mensaje = self.format_welcome_message(raw_message, member)

        try:
            # allowed_mentions bloquea @everyone/@here y menciones de rol —
            # {user} sigue funcionando (mención del miembro nuevo) porque
            # users=True, pero un admin que ponga "@everyone" o "@rol" a mano
            # en el mensaje personalizado ya no dispara mass-ping en cada
            # ingreso.
            await canal.send(
                mensaje,
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
            )
        except Exception:
            logger.exception("Error enviando mensaje de bienvenida en %s", member.guild.name)

    # Grupo de comandos /welcome
    welcome_group = app_commands.Group(name="welcome", description="Configuración del sistema de bienvenida")

    @welcome_group.command(name="set_message", description="Abre un formulario para escribir el mensaje de bienvenida (admite varias líneas)")
    @app_commands.default_permissions(administrator=True)
    async def set_message(self, interaction: discord.Interaction):
        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        current_message = config.welcome_message or DEFAULT_WELCOME_MESSAGE
        await interaction.response.send_modal(WelcomeMessageModal(self, current_message))

    @welcome_group.command(name="set_channel", description="Configura el canal donde se enviará el mensaje de bienvenida")
    @app_commands.describe(canal="El canal de texto de destino")
    @app_commands.default_permissions(administrator=True)
    async def set_channel(self, interaction: discord.Interaction, canal: discord.TextChannel):
        await asyncio.to_thread(update_guild_config, interaction.guild.id, welcome_channel=canal.id)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Bienvenida · Canal configurado",
            f"Canal de destino: {canal.mention}",
            discord.Color.blue(),
            actor=interaction.user,
        )
        await interaction.response.send_message(f"✅ Canal de bienvenida establecido en {canal.mention}.", ephemeral=True)

    @welcome_group.command(name="status", description="Muestra la configuración actual de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def status(self, interaction: discord.Interaction):
        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        canal = f"<#{config.welcome_channel}>" if config.welcome_channel else "No configurado"
        estado = "Listo para enviar" if config.welcome_channel else "Falta configurar un canal"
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
        # Limpia canal y mensaje: sin canal no se envían bienvenidas
        # (equivalente práctico a "desactivar" sin el flag welcome_enabled).
        await asyncio.to_thread(update_guild_config, interaction.guild.id, welcome_message=None, welcome_channel=None)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Bienvenida · Configuración restaurada",
            "Se volvió a la configuración predeterminada (sin canal).",
            discord.Color.orange(),
            actor=interaction.user,
        )
        await interaction.response.send_message(
            "✅ Configuración de bienvenida restaurada (sin canal y mensaje original). "
            "Usa `/welcome set_channel` para reactivarla.",
            ephemeral=True,
        )

    @welcome_group.command(name="preview", description="Muestra una vista previa del mensaje de bienvenida")
    @app_commands.default_permissions(administrator=True)
    async def preview(self, interaction: discord.Interaction):
        config = await asyncio.to_thread(get_or_create_guild_config, interaction.guild.id)
        raw_message = config.welcome_message or DEFAULT_WELCOME_MESSAGE
        mensaje = self.format_welcome_message(raw_message, interaction.user)
        
        await interaction.response.send_message(f"**Vista previa del mensaje:**\n\n{mensaje}", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Welcome(bot))
