import json

import discord
from discord.ext import commands

from config import MODULE_EXTENSIONS


class Admin(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _load_modules(self):
        try:
            with open("modules.json", encoding="utf-8") as modules_file:
                return json.load(modules_file).get("modules", {})
        except FileNotFoundError:
            return {}

    def _write_modules(self, modules):
        with open("modules.json", "w", encoding="utf-8") as modules_file:
            json.dump({"modules": modules}, modules_file, indent=2, ensure_ascii=False)

    @commands.command(name="modulos")
    async def modulos(self, ctx):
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
    async def recargar(self, ctx, module_name: str):
        if module_name not in MODULE_EXTENSIONS:
            await ctx.send(f"No existe el módulo `{module_name}`.")
            return

        extension_path = MODULE_EXTENSIONS[module_name]
        try:
            await self.bot.reload_extension(extension_path)
            await ctx.send(f"Módulo `{module_name}` recargado correctamente.")
        except Exception as error:
            await ctx.send(f"Error recargando `{module_name}`: {error}")

    def _get_config_channel(self):
        from config import CHANNEL_CONFIG_LOGS, CHANNEL_MOD_LOGS

        return self.bot.get_channel(CHANNEL_CONFIG_LOGS) or self.bot.get_channel(CHANNEL_MOD_LOGS)

    def _normalize_module_name(self, module_name: str, modules: dict) -> str | None:
        candidate = module_name.lower()
        for name in modules.keys():
            if name.lower() == candidate:
                return name
        return None

    @commands.command(name="config")
    @commands.has_permissions(administrator=True)
    async def config(self, ctx, module_name: str = None, action: str = None):
        """Muestra el estado de los módulos o cambia el estado de uno específico."""
        modules = self._load_modules()

        if module_name is None:
            embed = discord.Embed(
                title="Configuración de módulos",
                description="Usa `!config <módulo> enable` o `!config <módulo> disable` para cambiar el estado.",
                color=discord.Color.green(),
            )
            for name, data in modules.items():
                enabled = data.get("enabled", False)
                category = data.get("category", "sin categoría")
                embed.add_field(
                    name=name,
                    value=f"{'✅ Activo' if enabled else '❌ Inactivo'} — {category}",
                    inline=False,
                )
            await ctx.send(embed=embed)
            return

        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await ctx.send(f"No se encontró el módulo `{module_name}`. Usa `!config` para ver la lista disponible.")
            return

        if action is None:
            current = modules[normalized].get("enabled", False)
            await ctx.send(
                f"El módulo `{normalized}` está actualmente {'activado' if current else 'desactivado'}."
                " Usa `!config <módulo> enable|disable` para cambiarlo."
            )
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

        config_channel = self._get_config_channel()
        if config_channel is not None:
            await config_channel.send(
                f"El módulo `{normalized}` ha sido {status_text} por {ctx.author.mention}."
            )

    @commands.command(name="togglemodulo")
    @commands.has_permissions(administrator=True)
    async def togglemodulo(self, ctx, module_name: str):
        modules = self._load_modules()
        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await ctx.send(f"No existe el módulo `{module_name}` en modules.json.")
            return

        modules[normalized]["enabled"] = not modules[normalized].get("enabled", False)
        self._write_modules(modules)
        estado = "activado" if modules[normalized]["enabled"] else "desactivado"
        await ctx.send(f"Módulo `{normalized}` {estado}. Reinicia el bot para aplicar el cambio.")


async def setup(bot):
    await bot.add_cog(Admin(bot))
