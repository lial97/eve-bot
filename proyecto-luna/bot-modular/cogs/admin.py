import json
from typing import Any

import discord
from discord.ext import commands

from config import MODULE_EXTENSIONS
from database import get_or_create_guild_config, update_guild_config


class Admin(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _load_modules(self) -> dict[str, Any]:
        try:
            with open("modules.json", encoding="utf-8") as modules_file:
                return json.load(modules_file).get("modules", {})
        except FileNotFoundError:
            return {}

    def _write_modules(self, modules: dict[str, Any]) -> None:
        with open("modules.json", "w", encoding="utf-8") as modules_file:
            json.dump({"modules": modules}, modules_file, indent=2, ensure_ascii=False)

    def _normalize_module_name(self, module_name: str, modules: dict[str, Any]) -> str | None:
        candidate = module_name.lower()
        for name in modules.keys():
            if name.lower() == candidate:
                return name
        return None

    def _get_config_channel(self, guild_id: int) -> discord.TextChannel | None:
        config = get_or_create_guild_config(guild_id)
        if config.config_logs_channel:
            return self.bot.get_channel(config.config_logs_channel)
        if config.mod_logs_channel:
            return self.bot.get_channel(config.mod_logs_channel)
        return None

    @commands.command(name="modulos")
    async def modulos(self, ctx: commands.Context):
        modules = self._load_modules()
        embed = discord.Embed(
            title="Estado de los módulos",
            color=discord.Color.blurple(),
        )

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
    async def config(self, ctx: commands.Context, category: str = None, key: str = None, value: str = None):
        """Muestra o actualiza la configuración del servidor."""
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

        if key is None or value is None:
            await ctx.send(
                "Uso: `!config channel <tipo> <id>` o `!config role <tipo> <id>`."
            )
            return

        await self._set_setting(ctx, category, key, value)

    async def _show_config(self, ctx: commands.Context):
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
