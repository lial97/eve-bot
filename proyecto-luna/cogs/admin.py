import json
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from config import MODULE_EXTENSIONS
from database import get_or_create_guild_config, update_guild_config


class ChannelTypeSelect(discord.ui.Select):
    """Menu de selección para elegir el tipo de canal que se desea configurar."""

    def __init__(self, admin_cog: "Admin"):
        options = [
            discord.SelectOption(label="welcome", description="Canal de bienvenida", value="welcome"),
            discord.SelectOption(label="mod_logs", description="Canal de moderación", value="mod_logs"),
            discord.SelectOption(label="verification", description="Canal de verificación", value="verification"),
            discord.SelectOption(label="killmails", description="Canal de killmails", value="killmails"),
            discord.SelectOption(label="announcements", description="Canal de anuncios", value="announcements"),
            discord.SelectOption(label="config_logs", description="Canal de logs de configuración", value="config_logs"),
        ]
        super().__init__(placeholder="Selecciona el tipo de canal a configurar...", min_values=1, max_values=1, options=options)
        self.admin_cog = admin_cog

    async def callback(self, interaction: discord.Interaction):
        # Se elige un tipo de configuración; luego se muestra el menú de canales.
        channel_type = self.values[0]
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("Este comando solo puede utilizarse en un servidor.", ephemeral=True)
            return

        text_channels = [c for c in guild.channels if isinstance(c, discord.TextChannel)]
        if not text_channels:
            await interaction.response.send_message("No encontré canales de texto en este servidor.", ephemeral=True)
            return

        options = [
            discord.SelectOption(label=ch.name, description=f"#{ch.name}", value=str(ch.id))
            for ch in text_channels[:25]
        ]

        select = ChannelSelect(self.admin_cog, channel_type)
        select.options = options

        view = discord.ui.View()
        view.add_item(select)
        await interaction.response.send_message(
            f"Has elegido configurar: **{channel_type}**. Ahora selecciona el canal del servidor:",
            view=view,
            ephemeral=True,
        )


class ChannelSelect(discord.ui.Select):
    """Menu de selección para elegir el canal objetivo dentro del servidor."""

    def __init__(self, admin_cog: "Admin", channel_type: str):
        super().__init__(placeholder="Selecciona un canal del servidor...", min_values=1, max_values=1, options=[])
        self.admin_cog = admin_cog
        self.channel_type = channel_type

    async def callback(self, interaction: discord.Interaction):
        try:
            channel_id = int(self.values[0])
        except ValueError:
            await interaction.response.send_message("ID de canal inválido.", ephemeral=True)
            return

        key_map = {
            "welcome": "welcome_channel",
            "mod_logs": "mod_logs_channel",
            "verification": "verification_channel",
            "killmails": "killmails_channel",
            "announcements": "announcements_channel",
            "config_logs": "config_logs_channel",
        }
        key_name = key_map.get(self.channel_type)
        if key_name is None:
            await interaction.response.send_message("Tipo de canal inválido.", ephemeral=True)
            return

        update_guild_config(interaction.guild.id, **{key_name: channel_id})
        await interaction.response.send_message(
            f"Configuración actualizada: **{self.channel_type}** = <#{channel_id}>",
            ephemeral=True,
        )


class ChannelSelectView(discord.ui.View):
    """Vista que inicia la selección de tipo de canal para configuración."""

    def __init__(self, admin_cog: "Admin"):
        super().__init__(timeout=180)
        self.add_item(ChannelTypeSelect(admin_cog))


class Admin(commands.Cog):
    """Cog de administración con comandos y slash commands para la configuración del bot."""

    config = app_commands.Group(name="config", description="Configuración del servidor")

    def __init__(self, bot):
        self.bot = bot

    def _load_modules(self) -> dict[str, Any]:
        """Carga modules.json y devuelve el diccionario de módulos."""
        try:
            with open("modules.json", encoding="utf-8") as modules_file:
                return json.load(modules_file).get("modules", {})
        except FileNotFoundError:
            return {}

    def _write_modules(self, modules: dict[str, Any]) -> None:
        """Escribe el archivo modules.json con el estado actualizado de los módulos."""
        with open("modules.json", "w", encoding="utf-8") as modules_file:
            json.dump({"modules": modules}, modules_file, indent=2, ensure_ascii=False)

    def _normalize_module_name(self, module_name: str, modules: dict[str, Any]) -> str | None:
        """Normaliza el nombre de módulo ignorando mayúsculas/minúsculas."""
        candidate = module_name.lower()
        for name in modules.keys():
            if name.lower() == candidate:
                return name
        return None

    def _get_config_channel(self, guild_id: int) -> discord.TextChannel | None:
        """Obtiene el canal de logs apropiado donde se deben enviar mensajes de configuración."""
        config = get_or_create_guild_config(guild_id)
        if config.config_logs_channel:
            return self.bot.get_channel(config.config_logs_channel)
        if config.mod_logs_channel:
            return self.bot.get_channel(config.mod_logs_channel)
        return None

    @commands.command(name="modulos")
    async def modulos(self, ctx: commands.Context):
        """Lista los módulos activados/desactivados usando el prefijo legacy."""
        modules = self._load_modules()
        embed = discord.Embed(title="Estado de los módulos", color=discord.Color.blurple())
        for module_name, module_data in modules.items():
            enabled = module_data.get("enabled", False)
            description = module_data.get("category", "sin categoría")
            embed.add_field(
                name=module_name,
                value=f"{'✅ Activo' if enabled else '❌ Inactivo'} — {description}",
                inline=False,
            )
        await ctx.send(embed=embed)

    @commands.command(name="recargar")
    @commands.has_permissions(administrator=True)
    async def recargar(self, ctx: commands.Context, module_name: str):
        """Recarga un módulo usando el prefijo legacy."""
        if module_name not in MODULE_EXTENSIONS:
            await ctx.send(f"No existe el módulo `{module_name}`.")
            return

        extension_path = MODULE_EXTENSIONS[module_name]
        try:
            await self.bot.reload_extension(extension_path)
            await ctx.send(f"Módulo `{module_name}` recargado correctamente.")
        except Exception as error:
            await ctx.send(f"Error recargando `{module_name}`: {error}")

    @commands.command(name="togglemodulo")
    @commands.has_permissions(administrator=True)
    async def togglemodulo(self, ctx: commands.Context, module_name: str):
        """Activa o desactiva un módulo usando el prefijo legacy."""
        modules = self._load_modules()
        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await ctx.send(f"No existe el módulo `{module_name}` en modules.json.")
            return

        modules[normalized]["enabled"] = not modules[normalized].get("enabled", False)
        self._write_modules(modules)
        estado = "activado" if modules[normalized]["enabled"] else "desactivado"
        await ctx.send(f"Módulo `{normalized}` {estado}. Reinicia el bot para aplicar el cambio.")

    @commands.command(name="config")
    @commands.has_permissions(administrator=True)
    async def config_command(self, ctx: commands.Context, category: str = None, key: str = None, value: str = None):
        """Comando legacy para mostrar y cambiar configuración."""
        if category is None:
            await self._show_config(ctx)
            return

        category = category.lower()
        if category == "module":
            await self._set_module(ctx, key, value)
            return

        if category not in {"channel", "role"}:
            await ctx.send(
                "Uso: `!config`, `!config channel <tipo> <id>`, `!config role <tipo> <id>` o `!config module <módulo> enable|disable`."
            )
            return

        if category == "channel" and (key is None and value is None):
            view = ChannelSelectView(self)
            embed = discord.Embed(
                title="Configurar canal",
                description="Selecciona el tipo de canal que quieres configurar, y después elige el canal del servidor.",
                color=discord.Color.blurple(),
            )
            await ctx.send(embed=embed, view=view)
            return

        if key is None or value is None:
            await ctx.send(
                "Uso: `!config channel <tipo> <id>` o `!config role <tipo> <id>`."
            )
            return

        await self._set_setting(ctx, category, key, value)

    async def _send_help_embed(self, interaction: discord.Interaction, command_name: str | None = None):
        """Genera y envía el embed de ayuda para slash commands."""
        if command_name is None:
            embed = discord.Embed(title="Ayuda del bot", color=discord.Color.green())
            embed.description = "Usa `/help command_name` o `/ayuda command_name` para ver detalles de un comando específico."
            embed.add_field(name="Configuración", value="/config show\n/config channel\n/config role\n/config module", inline=False)
            embed.add_field(name="Moderación", value="/verify <usuario>\n/unverify <usuario>\n/warn <usuario> <razón>", inline=False)
            embed.add_field(name="Música", value="/join\n/leave\n/play <texto>\n/skip\n/stop\n/queue", inline=False)
            embed.add_field(name="Utilidades", value="/timestamp <fecha>\n/precio <item>", inline=False)
            await interaction.response.send_message(embed=embed)
            return

        cmd = self.bot.get_command(command_name)
        if cmd is not None:
            embed = discord.Embed(title=f"Ayuda: {cmd.name}", color=discord.Color.blue())
            embed.add_field(name="Uso", value=f"!{cmd.qualified_name} {cmd.signature}" if cmd.signature else f"!{cmd.qualified_name}", inline=False)
            embed.add_field(name="Descripción", value=cmd.help or "Sin descripción", inline=False)
            await interaction.response.send_message(embed=embed)
            return

        await interaction.response.send_message(f"No encontré un comando llamado `{command_name}`.")

    @app_commands.command(name="help")
    async def help_slash(self, interaction: discord.Interaction, command_name: str | None = None):
        """Slash command para mostrar ayuda global o de comandos específicos."""
        await self._send_help_embed(interaction, command_name)

    @app_commands.command(name="ayuda")
    async def ayuda_slash(self, interaction: discord.Interaction, command_name: str | None = None):
        """Alias en español del comando /help."""
        await self._send_help_embed(interaction, command_name)

    async def _send_status_embed(self, interaction: discord.Interaction):
        """Genera y envía el embed de estado del bot."""
        modules = self._load_modules()
        active_modules = [name for name, info in modules.items() if info.get("enabled")]
        embed = discord.Embed(title="Estado del bot", color=discord.Color.blurple())
        embed.add_field(name="Servidor", value=interaction.guild.name if interaction.guild else "No disponible", inline=False)
        embed.add_field(name="Módulos activos", value=", ".join(active_modules) or "Ninguno", inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="status")
    async def status_slash(self, interaction: discord.Interaction):
        """Slash command: muestra información básica del bot."""
        await self._send_status_embed(interaction)

    @app_commands.command(name="estado")
    async def estado_slash(self, interaction: discord.Interaction):
        """Alias en español del comando /status."""
        await self._send_status_embed(interaction)

    @app_commands.command(name="modulos")
    @app_commands.default_permissions(administrator=True)
    async def modulos_slash(self, interaction: discord.Interaction):
        """Slash command: muestra el estado de los módulos activados o desactivados."""
        modules = self._load_modules()
        embed = discord.Embed(title="Estado de los módulos", color=discord.Color.blurple())
        for module_name, module_data in modules.items():
            enabled = module_data.get("enabled", False)
            description = module_data.get("category", "sin categoría")
            embed.add_field(
                name=module_name,
                value=f"{'✅ Activo' if enabled else '❌ Inactivo'} — {description}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="recargar")
    @app_commands.default_permissions(administrator=True)
    async def recargar_slash(self, interaction: discord.Interaction, module_name: str):
        """Slash command: recarga un módulo del bot."""
        if module_name not in MODULE_EXTENSIONS:
            await interaction.response.send_message(f"No existe el módulo `{module_name}`.")
            return

        extension_path = MODULE_EXTENSIONS[module_name]
        try:
            await self.bot.reload_extension(extension_path)
            await interaction.response.send_message(f"Módulo `{module_name}` recargado correctamente.")
        except Exception as error:
            await interaction.response.send_message(f"Error recargando `{module_name}`: {error}")

    @app_commands.command(name="togglemodulo")
    @app_commands.default_permissions(administrator=True)
    async def togglemodulo_slash(self, interaction: discord.Interaction, module_name: str):
        """Slash command: activa o desactiva un módulo del bot."""
        modules = self._load_modules()
        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await interaction.response.send_message(f"No existe el módulo `{module_name}` en modules.json.")
            return

        modules[normalized]["enabled"] = not modules[normalized].get("enabled", False)
        self._write_modules(modules)
        estado = "activado" if modules[normalized]["enabled"] else "desactivado"
        await interaction.response.send_message(f"Módulo `{normalized}` {estado}. Reinicia el bot para aplicar el cambio.")

    @config.command(name="show")
    @app_commands.default_permissions(administrator=True)
    async def config_show(self, interaction: discord.Interaction):
        """Slash command: muestra la configuración guardada del servidor."""
        config = get_or_create_guild_config(interaction.guild.id)
        embed = discord.Embed(
            title="Configuración del servidor",
            description="Valores configurados actualmente para este servidor.",
            color=discord.Color.green(),
        )
        embed.add_field(name="Canal de bienvenida", value=str(config.welcome_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de moderación", value=str(config.mod_logs_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de verificación", value=str(config.verification_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de killmails", value=str(config.killmails_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de anuncios", value=str(config.announcements_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de logs de config", value=str(config.config_logs_channel or "No configurado"), inline=False)
        embed.add_field(name="Rol verificado", value=str(config.role_verified or "No configurado"), inline=False)
        embed.add_field(name="Rol no verificado", value=str(config.role_not_verified or "No configurado"), inline=False)
        embed.add_field(name="Rol inactivo", value=str(config.role_inactive or "No configurado"), inline=False)
        embed.add_field(name="Rol cuenta nueva", value=str(config.role_new_account or "No configurado"), inline=False)
        await interaction.response.send_message(embed=embed)

    @config.command(name="channel")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(channel_type="Tipo de canal a configurar", destination="Canal de texto donde se aplicará la configuración")
    @app_commands.choices(channel_type=[
        app_commands.Choice(name="Canal de bienvenida", value="welcome"),
        app_commands.Choice(name="Canal de moderación", value="mod_logs"),
        app_commands.Choice(name="Canal de verificación", value="verification"),
        app_commands.Choice(name="Canal de killmails", value="killmails"),
        app_commands.Choice(name="Canal de anuncios", value="announcements"),
        app_commands.Choice(name="Canal de logs de configuración", value="config_logs"),
    ])
    async def config_channel(self, interaction: discord.Interaction, channel_type: app_commands.Choice[str], destination: discord.TextChannel):
        """Slash command: configura un canal del servidor sin usar IDs manuales."""
        key_map = {
            "welcome": "welcome_channel",
            "mod_logs": "mod_logs_channel",
            "verification": "verification_channel",
            "killmails": "killmails_channel",
            "announcements": "announcements_channel",
            "config_logs": "config_logs_channel",
        }
        key_name = key_map.get(channel_type.value)
        update_guild_config(interaction.guild.id, **{key_name: destination.id})
        await interaction.response.send_message(f"Canal de configuración actualizado: **{channel_type.name}** → {destination.mention}")

    @config.command(name="role")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(role_type="Tipo de rol a configurar", target_role="Rol a asignar")
    @app_commands.choices(role_type=[
        app_commands.Choice(name="Rol verificado", value="verified"),
        app_commands.Choice(name="Rol no verificado", value="not_verified"),
        app_commands.Choice(name="Rol inactivo", value="inactive"),
        app_commands.Choice(name="Rol cuenta nueva", value="new_account"),
    ])
    async def config_role(self, interaction: discord.Interaction, role_type: app_commands.Choice[str], target_role: discord.Role):
        """Slash command: configura un rol del servidor sin usar IDs manuales."""
        role_map = {
            "verified": "role_verified",
            "not_verified": "role_not_verified",
            "inactive": "role_inactive",
            "new_account": "role_new_account",
        }
        key_name = role_map.get(role_type.value)
        update_guild_config(interaction.guild.id, **{key_name: target_role.id})
        await interaction.response.send_message(f"Rol actualizado: **{role_type.name}** → {target_role.mention}")

    @config.command(name="module")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(module_name="Nombre del módulo", action="Activar o desactivar el módulo")
    @app_commands.choices(action=[
        app_commands.Choice(name="Activar", value="enable"),
        app_commands.Choice(name="Desactivar", value="disable"),
    ])
    async def config_module(self, interaction: discord.Interaction, module_name: str, action: app_commands.Choice[str]):
        """Slash command: activa o desactiva un módulo del bot."""
        modules = self._load_modules()
        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await interaction.response.send_message("Ese módulo no existe en modules.json.")
            return

        desired_state = action.value == "enable"
        modules[normalized]["enabled"] = desired_state
        self._write_modules(modules)
        await interaction.response.send_message(f"Módulo **{normalized}** {'activado' if desired_state else 'desactivado'}. Reinicia el bot para aplicar el cambio.")

    async def _show_config(self, ctx: commands.Context, category: str = None, key: str = None, value: str = None):
        """Muestra la configuración actual con soporte de prefijo legacy."""
        config = get_or_create_guild_config(ctx.guild.id)
        embed = discord.Embed(
            title="Configuración del servidor",
            description=(
                "Usa `!config channel <tipo> <id>` o `!config role <tipo> <id>` para actualizar.\n"
                "Usa `!config module <módulo> enable|disable` para cambiar módulos."
            ),
            color=discord.Color.green(),
        )
        embed.add_field(name="Canal de bienvenida", value=str(config.welcome_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de moderación", value=str(config.mod_logs_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de verificación", value=str(config.verification_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de killmails", value=str(config.killmails_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de anuncios", value=str(config.announcements_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de logs de config", value=str(config.config_logs_channel or "No configurado"), inline=False)
        embed.add_field(name="Rol verificado", value=str(config.role_verified or "No configurado"), inline=False)
        embed.add_field(name="Rol no verificado", value=str(config.role_not_verified or "No configurado"), inline=False)
        embed.add_field(name="Rol inactivo", value=str(config.role_inactive or "No configurado"), inline=False)
        embed.add_field(name="Rol cuenta nueva", value=str(config.role_new_account or "No configurado"), inline=False)
        await ctx.send(embed=embed)

    async def _set_setting(self, ctx: commands.Context, category: str, setting: str, value: str):
        channel_keys = {
            "welcome": "welcome_channel",
            "mod_logs": "mod_logs_channel",
            "verification": "verification_channel",
            "killmails": "killmails_channel",
            "announcements": "announcements_channel",
            "config_logs": "config_logs_channel",
        }
        role_keys = {
            "verified": "role_verified",
            "not_verified": "role_not_verified",
            "inactive": "role_inactive",
            "new_account": "role_new_account",
        }

        key_name = channel_keys.get(setting.lower()) if category == "channel" else role_keys.get(setting.lower())
        if key_name is None:
            await ctx.send(
                "Tipo inválido. Canales válidos: welcome, mod_logs, verification, killmails, announcements, config_logs. "
                "Roles válidos: verified, not_verified, inactive, new_account."
            )
            return

        if not value.isdigit():
            await ctx.send("El valor debe ser un ID numérico de Discord.")
            return

        update_guild_config(ctx.guild.id, **{key_name: int(value)})
        await ctx.send(f"Configuración actualizada: `{key_name}` = `{value}`.")

        log_channel = self._get_config_channel(ctx.guild.id)
        if log_channel is not None:
            await log_channel.send(f"{ctx.author.mention} actualizó `{key_name}` a `{value}`.")

    async def _set_module(self, ctx: commands.Context, module_name: str | None, action: str | None):
        if module_name is None or action is None:
            await ctx.send("Uso: `!config module <módulo> enable|disable`.")
            return

        modules = self._load_modules()
        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await ctx.send("Módulo inválido. Usa `!config` para ver la lista de módulos disponibles.")
            return

        action_lower = action.lower()
        if action_lower not in {"enable", "disable"}:
            await ctx.send("Acción inválida. Usa `enable` o `disable`.")
            return

        desired_state = action_lower == "enable"
        modules[normalized]["enabled"] = desired_state
        self._write_modules(modules)

        status_text = "activado" if desired_state else "desactivado"
        await ctx.send(f"Módulo `{normalized}` {status_text}. Reinicia el bot para aplicar el cambio.")

        log_channel = self._get_config_channel(ctx.guild.id)
        if log_channel is not None:
            await log_channel.send(f"{ctx.author.mention} {status_text} el módulo `{normalized}`.")


async def setup(bot):
    await bot.add_cog(Admin(bot))
