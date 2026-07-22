import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from config import MODULE_EXTENSIONS, OWNER_IDS
from utils.checks import is_bot_owner

# Descripciones cortas para que /modulos sea autoexplicativo y para mostrar en el
# autocompletado de /togglemodulo y /recargar (antes module_name era texto libre sin
# ninguna pista de qué módulos existen ni qué hace cada uno).
MODULE_DESCRIPTIONS = {
    "admin": "Comandos de administración del bot (sync, módulos, config)",
    "welcome": "Mensaje de bienvenida automático a nuevos miembros",
    "moderation": "Kick/ban/timeout/warn + AutoMod por puntaje de riesgo",
    "roles": "Rol automático de inactividad tras N días sin escribir",
    "prestige": "Sistema de puntos de prestigio y ranking",
    "timestamps": "Generador de timestamps con formato de Discord",
    "music": "Reproducción de música de YouTube en canales de voz",
    "eve_online": "zKill, precios de mercado, noticias y fit advisor de EVE Online",
    "autorole": "Asignación automática de un rol a nuevos miembros",
    "lunagg": "Perfiles de LoL / TFT / PUBG estilo OP.GG (/lol, /tft, /pubg)",
}

# Tipos de canal configurables por /config channel: columna en GuildConfig + módulo
# del que dependen (None = siempre disponible, no atado a un módulo específico).
# "announcements" queda sin módulo porque lo usan tanto eve_online (noticias) como
# el /broadcast del owner (cogs/owner.py), que no depende de ningún módulo activable.
CHANNEL_TYPE_CONFIG = {
    "welcome": {"label": "Canal de bienvenida", "column": "welcome_channel", "module": "welcome"},
    "mod_logs": {"label": "Canal de moderación", "column": "mod_logs_channel", "module": "moderation"},
    "verification": {"label": "Canal de verificación", "column": "verification_channel", "module": "moderation"},
    "killmails": {"label": "Canal de killmails", "column": "killmails_channel", "module": "eve_online"},
    "announcements": {"label": "Canal de anuncios", "column": "announcements_channel", "module": None},
    "config_logs": {"label": "Canal de logs de configuración", "column": "config_logs_channel", "module": None},
    "admin_logs": {"label": "Canal de logs de administración", "column": "admin_logs_channel", "module": None},
    "social": {"label": "Canal de redes sociales", "column": "social_channel", "module": "social"},
}

# Tipos de rol configurables por /config role: misma idea que CHANNEL_TYPE_CONFIG.
ROLE_TYPE_CONFIG = {
    "verified": {"label": "Rol verificado", "column": "role_verified", "module": "moderation"},
    "not_verified": {"label": "Rol no verificado", "column": "role_not_verified", "module": "moderation"},
    "inactive": {"label": "Rol inactivo", "column": "role_inactive", "module": "roles"},
    "new_account": {"label": "Rol cuenta nueva", "column": "role_new_account", "module": "moderation"},
    "auto_assign": {"label": "Rol auto-asignado", "column": "role_auto_assign", "module": "autorole"},
    "social": {"label": "Rol alertas sociales", "column": "social_role", "module": "social"},
}

MODULES_PATH = Path(__file__).parent.parent / "modules.json"


def load_modules() -> dict[str, Any]:
    """
    Lee modules.json y devuelve el dict de módulos ({} si el archivo no existe).
    Función libre (no método de Admin) para que ModuleToggleSelect la use sin
    depender de una instancia del cog — main.py también la usa para el asistente
    de módulos al entrar a un servidor nuevo (ver on_guild_join).
    """
    try:
        with open(MODULES_PATH, encoding="utf-8") as modules_file:
            return json.load(modules_file).get("modules", {})
    except FileNotFoundError:
        return {}


from database import (
    add_to_automod_list,
    get_automod_list,
    get_or_create_guild_config,
    is_module_enabled,
    remove_from_automod_list,
    toggle_guild_module,
    update_guild_config,
)
from services.logging_service import LoggingService
from utils.helpers import format_isk, safe_role_mention
from utils.command_sync import clear_global_commands, sync_guild_commands


class ChannelTypeSelect(discord.ui.Select):
    """
    Primer paso del flujo de configuración de canal por UI.
    El usuario elige el tipo de canal (welcome, mod_logs, etc.) antes de ver la lista de canales.
    Separado de ChannelSelect para evitar mostrar 25 canales antes de saber para qué sirven.
    """

    def __init__(self, admin_cog: "Admin"):
        options = [
            discord.SelectOption(label="welcome", description="Canal de bienvenida", value="welcome"),
            discord.SelectOption(label="mod_logs", description="Canal de moderación", value="mod_logs"),
            discord.SelectOption(label="verification", description="Canal de verificación", value="verification"),
            discord.SelectOption(label="killmails", description="Canal de killmails", value="killmails"),
            discord.SelectOption(label="announcements", description="Canal de anuncios", value="announcements"),
            discord.SelectOption(label="config_logs", description="Canal de logs de configuración",
                                 value="config_logs"),
            discord.SelectOption(label="admin_logs", description="Canal de logs de administración", value="admin_logs"),
            discord.SelectOption(label="social", description="Canal de redes sociales", value="social"),
        ]
        super().__init__(placeholder="Selecciona el tipo de canal a configurar...", min_values=1, max_values=1,
                         options=options)
        self.admin_cog = admin_cog

    async def callback(self, interaction: discord.Interaction):
        channel_type = self.values[0]
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("Este comando solo puede utilizarse en un servidor.",
                                                    ephemeral=True)
            return

        text_channels = [c for c in guild.channels if isinstance(c, discord.TextChannel)]
        if not text_channels:
            await interaction.response.send_message("No encontré canales de texto en este servidor.", ephemeral=True)
            return

        # Discord limita los menús de selección a 25 opciones máximo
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
            ephemeral=True,  # Visible solo para quien ejecutó el comando
        )


class ChannelSelect(discord.ui.Select):
    """
    Segundo paso del flujo UI: lista los canales de texto del servidor para elegir el destino.
    Recibe channel_type del paso anterior para saber qué columna de GuildConfig actualizar.
    """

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

        # Mapeo de la etiqueta amigable al nombre de columna en GuildConfig (ver database.py)
        key_map = {
            "welcome": "welcome_channel",
            "mod_logs": "mod_logs_channel",
            "verification": "verification_channel",
            "killmails": "killmails_channel",
            "announcements": "announcements_channel",
            "config_logs": "config_logs_channel",
            "admin_logs": "admin_logs_channel",
            "social": "social_channel",
        }
        key_name = key_map.get(self.channel_type)
        if key_name is None:
            await interaction.response.send_message("Tipo de canal inválido.", ephemeral=True)
            return

        await asyncio.to_thread(update_guild_config, interaction.guild.id, **{key_name: channel_id})
        await LoggingService.log_action(
            self.admin_cog.bot, interaction.guild,
            "Configuración · Canal actualizado",
            f"Tipo **{self.channel_type}** → <#{channel_id}>",
            discord.Color.blue(),
            actor=interaction.user,
        )
        await interaction.response.send_message(
            f"Configuración actualizada: **{self.channel_type}** = <#{channel_id}>",
            ephemeral=True,
        )


class ChannelSelectView(discord.ui.View):
    """
    Vista que agrupa el primer Select (tipo de canal) y lo presenta al usuario.
    timeout=180 segundos — la interacción expira si el usuario no responde en 3 minutos.
    """

    def __init__(self, admin_cog: "Admin"):
        super().__init__(timeout=180)
        self.add_item(ChannelTypeSelect(admin_cog))


async def _member_is_admin(bot: commands.Bot, guild_id: int, user_id: int) -> bool:
    """
    Verifica permisos de administrador contra el guild real (guild_id), no
    contra el guild de la interacción — el menú de módulos y su confirmación
    de admin pueden llegar por DM (asistente de bienvenida), donde
    interaction.guild es None y interaction.user no trae guild_permissions.
    """
    guild = bot.get_guild(guild_id)
    if guild is None:
        return False
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.HTTPException:
            return False
    return member.guild_permissions.administrator


def _can_target_guild_sync(interaction: discord.Interaction, target_guild: discord.Guild) -> bool:
    """/sync y /limpiarsync aceptan un guild_id arbitrario — sin este check, un
    administrador de CUALQUIER servidor donde esté el bot podría re-sincronizar
    o forzar el resync de OTRO servidor que no administra, solo adivinando o
    conociendo su ID. has_permissions(administrator=True) únicamente valida
    permisos en el guild donde se invoca el comando, no en el guild objetivo.
    Solo el dueño del bot (OWNER_IDS) puede targetear un guild ajeno; un admin
    normal solo puede apuntar a su propio servidor.
    """
    if interaction.user.id in OWNER_IDS:
        return True
    return interaction.guild is not None and target_guild.id == interaction.guild.id


# Comandos que desaparecen del servidor si se apaga el módulo admin — se listan
# en la advertencia de ConfirmDisableAdminView para que quede claro el costo
# antes de confirmar. Si se agregan/quitan comandos al cog Admin, actualizar aquí.
ADMIN_MODULE_COMMANDS = (
    "/config", "/togglemodulo", "/modulos", "/ayuda", "/estado", "/recargar",
    "/sync", "/limpiarsync",
)


class ConfirmDisableAdminView(discord.ui.View):
    """
    Paso de confirmación obligatorio antes de desactivar el módulo `admin`.
    A diferencia de cualquier otro módulo, admin es el único que controla el
    propio mecanismo para prender/apagar módulos (/config module,
    /togglemodulo) — si se apaga sin querer, el servidor se queda sin ninguna
    forma de revertirlo por slash command. Por eso no se alterna directo desde
    ModuleToggleSelect.callback como el resto: primero se avisa y se pide
    confirmación explícita.
    """

    def __init__(self, bot: commands.Bot, guild_id: int, return_timeout: float | None):
        super().__init__(timeout=120)
        self.bot = bot
        self.guild_id = guild_id
        self.return_timeout = return_timeout

    @discord.ui.button(label="Sí, desactivar admin", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await _member_is_admin(self.bot, self.guild_id, interaction.user.id):
            await interaction.response.send_message(
                "Solo un administrador de ese servidor puede confirmar esto.",
                ephemeral=True,
            )
            return

        await asyncio.to_thread(toggle_guild_module, self.guild_id, "admin", False)
        await interaction.response.defer()  # sync puede tardar (rate limit), ver ModuleToggleSelect.callback

        guild = self.bot.get_guild(self.guild_id)
        if guild is not None:
            await sync_guild_commands(self.bot, guild)

        await interaction.edit_original_response(
            content=(
                "❌ Módulo **admin** desactivado para este servidor.\n"
                f"Se quitaron: {', '.join(f'`{c}`' for c in ADMIN_MODULE_COMMANDS)}.\n"
                "Para volver a activarlo: expulsa e invita de nuevo al bot "
                "(vuelve a salir este asistente), o pídele al dueño del bot "
                "que lo reactive manualmente."
            ),
            view=None,
        )

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await _member_is_admin(self.bot, self.guild_id, interaction.user.id):
            await interaction.response.send_message(
                "Solo un administrador de ese servidor puede confirmar esto.",
                ephemeral=True,
            )
            return

        view = await ModuleToggleView.create(self.bot, self.guild_id, timeout=self.return_timeout)
        await interaction.response.edit_message(
            content="Cancelado — el módulo **admin** sigue activo.",
            view=view,
        )


class ModuleToggleSelect(discord.ui.Select):
    """
    Menú de módulos: lista los habilitados globalmente en modules.json junto con
    su estado actual (✅/❌) para un servidor concreto. Elegir uno invierte su
    estado al instante — evita que el admin tenga que escribir el nombre del
    módulo a mano y se equivoque.

    Toma `bot` + `guild_id` en vez de una instancia del cog Admin para poder
    usarse también desde main.py (asistente al entrar a un servidor nuevo, ver
    `on_guild_join`), incluyendo por DM — ahí `interaction.guild` es None, así
    que todo se resuelve contra `self.guild_id` en vez de la interacción.
    """

    def __init__(self, bot: commands.Bot, guild_id: int, options: list[discord.SelectOption]):
        self.bot = bot
        self.guild_id = guild_id
        super().__init__(
            placeholder="Selecciona un módulo para activar/desactivar...",
            min_values=1,
            max_values=1,
            options=options,
        )

    @staticmethod
    def _build_options(guild_id: int) -> list[discord.SelectOption]:
        """Síncrona a propósito: discord.ui.Select.__init__ no puede hacer await,
        así que quien construye este Select (ModuleToggleView.create) precalcula
        las opciones vía asyncio.to_thread ANTES de instanciar. callback() también
        la llama por to_thread al refrescar tras un toggle."""
        modules = load_modules()
        options = []
        for name, data in modules.items():
            if not data.get("enabled", False):
                continue  # deshabilitado globalmente: no se puede alternar por servidor
            guild_enabled = is_module_enabled(guild_id, name)
            options.append(
                discord.SelectOption(
                    label=name,
                    description=MODULE_DESCRIPTIONS.get(name, "")[:100],
                    value=name,
                    emoji="✅" if guild_enabled else "❌",
                )
            )
        return options[:25]

    async def callback(self, interaction: discord.Interaction):
        if not await _member_is_admin(self.bot, self.guild_id, interaction.user.id):
            await interaction.response.send_message(
                "Solo un administrador de ese servidor puede cambiar los módulos.",
                ephemeral=True,
            )
            return

        module_name = self.values[0]
        new_state = not await asyncio.to_thread(is_module_enabled, self.guild_id, module_name)

        # admin es el único módulo que controla su propio interruptor
        # (/config module, /togglemodulo). Apagarlo por error deja al server
        # sin ningún slash command para prenderlo de nuevo, así que en vez de
        # alternar directo se pide confirmación explícita primero.
        if module_name == "admin" and not new_state:
            comandos = ", ".join(f"`{c}`" for c in ADMIN_MODULE_COMMANDS)
            await interaction.response.edit_message(
                content=(
                    "⚠️ **Vas a desactivar el módulo `admin`.**\n"
                    f"Controla: {comandos}. Si lo apagas, este servidor pierde "
                    "**todos esos comandos** y no queda ninguna forma de "
                    "reactivarlo por slash command — solo expulsando y "
                    "reinvitando al bot, o pidiéndole al dueño del bot que lo "
                    "reactive manualmente.\n\n¿Seguro que quieres desactivarlo?"
                ),
                view=ConfirmDisableAdminView(self.bot, self.guild_id, self.view.timeout),
            )
            return

        await asyncio.to_thread(toggle_guild_module, self.guild_id, module_name, new_state)

        # Reconocer la interacción YA: sync_guild_commands hace un PUT bulk-overwrite
        # de comandos que Discord rate-limita agresivamente (visto en producción:
        # 429 con reintento a ~30s). Si esperamos a que termine antes de responder,
        # se pasan los 3s de margen que da Discord y el token de la interacción
        # queda inválido -> edit_message revienta con 404 "Unknown interaction".
        # defer() en una interacción de componente hace un "deferred_message_update"
        # (sin mostrar "pensando…"); edit_original_response() después usa el token
        # de followup, válido ~15 min, así que sí aguanta la espera del sync.
        await interaction.response.defer()

        guild = self.bot.get_guild(self.guild_id)
        if guild is not None:
            await sync_guild_commands(self.bot, guild)

        self.options = await asyncio.to_thread(self._build_options, self.guild_id)
        icon = "✅" if new_state else "❌"
        estado = "activado" if new_state else "desactivado"
        descripcion = MODULE_DESCRIPTIONS.get(module_name, "")
        linea_desc = f"\n_{descripcion}_" if descripcion else ""
        await interaction.edit_original_response(
            content=(
                f"{icon} Módulo **{module_name}** {estado} para este servidor.{linea_desc}\n"
                f"Sus comandos ya se actualizaron en Discord.\n\n"
                f"Selecciona otro módulo para seguir alternando."
            ),
            view=self.view,
        )


class ModuleToggleView(discord.ui.View):
    """
    Vista reutilizable del menú de módulos. timeout más largo que ChannelSelectView
    (900s por defecto) porque el uso principal —el asistente al entrar a un
    servidor— puede tardar en revisarse; /config module puede pasar otro valor.

    Construir con ModuleToggleView.create(...) (async), no con el constructor
    directo: las opciones del Select requieren leer la DB (is_module_enabled por
    módulo) y discord.ui.View.__init__ no puede hacer await, así que ese cálculo
    se hace antes, en un hilo aparte, y se pasa ya listo al constructor.
    """

    def __init__(self, bot: commands.Bot, guild_id: int, options: list[discord.SelectOption], timeout: float | None = 900):
        super().__init__(timeout=timeout)
        self.add_item(ModuleToggleSelect(bot, guild_id, options))

    @classmethod
    async def create(cls, bot: commands.Bot, guild_id: int, timeout: float | None = 900) -> "ModuleToggleView":
        options = await asyncio.to_thread(ModuleToggleSelect._build_options, guild_id)
        return cls(bot, guild_id, options, timeout=timeout)


class Admin(commands.Cog):
    """
    Cog de administración — gestiona la configuración del bot por servidor y los módulos activos.
    Cada ajuste (canales, roles) se guarda en GuildConfig (DB SQLite via database.py).
    Los módulos se leen y escriben en modules.json (ver config.py → MODULE_EXTENSIONS).

    Comandos de prefijo (legacy, sin slash):
      !modulos, !recargar, !togglemodulo, !config

    Slash commands:
      /ayuda, /estado, /modulos, /recargar, /togglemodulo
      /config show | channel | role | module
    """

    # Grupo de slash commands bajo /config (config show, config channel, etc.)
    config = app_commands.Group(name="config", description="Configuración del servidor")

    def __init__(self, bot):
        self.bot = bot
        self.modules_path = Path(__file__).parent.parent / "modules.json"

    def _load_modules(self) -> dict[str, Any]:
        """Delegación al helper libre load_modules() (ver arriba) para no duplicar la lectura."""
        return load_modules()

    def _write_modules(self, modules: dict[str, Any]) -> None:
        """Sobreescribe modules.json con el estado actualizado. Siempre persiste todo el dict."""
        with open(self.modules_path, "w", encoding="utf-8") as modules_file:
            json.dump({"modules": modules}, modules_file, indent=2, ensure_ascii=False)

    def _normalize_module_name(self, module_name: str, modules: dict[str, Any]) -> str | None:
        """
        Busca el nombre de módulo ignorando mayúsculas/minúsculas.
        Retorna el nombre exacto tal como está en modules.json, o None si no existe.
        Así el usuario puede escribir "Music", "music" o "MUSIC" y funciona igual.
        """
        candidate = module_name.lower()
        for name in modules.keys():
            if name.lower() == candidate:
                return name
        return None

    async def _module_active(self, guild_id: int, module_name: str | None) -> bool:
        """
        True si un módulo está operativo en este servidor (habilitado globalmente
        en modules.json Y activado para este guild). module_name=None significa
        "sin módulo asociado" (config core, ej. config_logs) y siempre es True.
        Usado por config_show y por los autocompletados de /config channel y /config role
        para no ofrecer tipos que pertenecen a un módulo desactivado.
        """
        if module_name is None:
            return True
        modules = self._load_modules()
        if not modules.get(module_name, {}).get("enabled"):
            return False
        return await asyncio.to_thread(is_module_enabled, guild_id, module_name)

    async def _get_config_channel(self, guild_id: int) -> discord.TextChannel | None:
        """
        Devuelve el canal donde registrar cambios de configuración.
        Prioridad: config_logs_channel → mod_logs_channel → None (sin log).
        Centraliza la lógica de fallback para que _set_setting y _set_module no la repitan.
        """
        config = await asyncio.to_thread(get_or_create_guild_config, guild_id)
        if config.config_logs_channel:
            return self.bot.get_channel(config.config_logs_channel)
        if config.mod_logs_channel:
            return self.bot.get_channel(config.mod_logs_channel)
        return None

    # -------------------------------------------------------------------------
    # Slash commands: ayuda y estado
    # -------------------------------------------------------------------------

    # Nombres bonitos para agrupar comandos por cog en /ayuda. Si aparece un cog nuevo
    # que no está aquí, se muestra con su nombre de clase tal cual (no rompe nada).
    COG_LABELS = {
        "Admin": "⚙️ Administración",
        "Welcome": "👋 Bienvenida",
        "Moderation": "⚖️ Moderación & AutoMod",
        "Roles": "🕒 Actividad",
        "PrestigeCog": "💎 Prestigio",
        "Timestamps": "🛠️ Utilidades",
        "Music": "🎵 Música",
        "Zkill": "🛸 EVE Online — zKill",
        "Prices": "🛸 EVE Online — Precios",
        "EventsEve": "🛸 EVE Online — Noticias",
        "FitAdvisor": "🛸 EVE Online — Fit Advisor",
        "AutoRole": "🎭 Auto-rol",
        "LunaGG": "🎮 LunaGG (LoL/TFT/PUBG)",
    }

    def _find_command(self, name: str):
        """Busca un comando (o subcomando) por su nombre completo, ej. 'zkill corporacion'."""
        target = name.strip().lstrip("/").lower()
        for cmd in self.bot.tree.walk_commands():
            if cmd.qualified_name.lower() == target:
                return cmd
        return None

    async def _send_help_embed(self, interaction: discord.Interaction, command_name: str | None = None):
        """
        Muestra un embed de ayuda completo, generado en vivo a partir de los comandos
        realmente registrados en el bot (bot.tree.walk_commands() incluye subcomandos
        de grupos, ej. "zkill corporacion"). Como un módulo desactivado en modules.json
        nunca llega a cargarse ni a registrar sus comandos, esta lista automáticamente
        solo muestra lo que está activo — no hace falta filtrar nada a mano.
        """
        if command_name is not None:
            command = self._find_command(command_name)
            if command is None:
                await interaction.response.send_message(
                    f"No encontré un comando llamado `{command_name}`. Usa `/ayuda` (sin argumentos) "
                    f"para ver la lista completa de comandos disponibles ahora mismo.",
                    ephemeral=True,
                )
                return

            embed = discord.Embed(title=f"Ayuda: /{command.qualified_name}", color=discord.Color.blue())
            params = getattr(command, "parameters", [])
            if params:
                signature = " ".join(
                    f"<{p.name}>" if p.required else f"[{p.name}]" for p in params
                )
            else:
                signature = ""
            embed.add_field(name="Uso", value=f"/{command.qualified_name} {signature}".strip(), inline=False)
            embed.add_field(name="Descripción", value=command.description or "Sin descripción", inline=False)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        # Vista general: agrupamos todos los comandos invocables (no los grupos en sí,
        # ya que un grupo como /zkill no se ejecuta solo) por el cog al que pertenecen.
        groups: dict[str, list] = {}
        for cmd in self.bot.tree.walk_commands():
            if isinstance(cmd, app_commands.Group):
                continue
            cog_name = cmd.binding.__class__.__name__ if cmd.binding else "General"
            groups.setdefault(cog_name, []).append(cmd)

        embed = discord.Embed(
            title="📖 Guía de Comandos — Luna Bot",
            description=(
                "Usa `/ayuda <comando>` para ver el detalle de cualquiera de estos "
                "(ej. `/ayuda zkill corporacion`).\nEsta lista se genera en vivo: solo "
                "aparecen comandos de módulos actualmente activos."
            ),
            color=discord.Color.green(),
        )
        for cog_name in sorted(groups, key=lambda n: self.COG_LABELS.get(n, n)):
            label = self.COG_LABELS.get(cog_name, cog_name)
            cmds = sorted(groups[cog_name], key=lambda c: c.qualified_name)
            value = ", ".join(f"`/{c.qualified_name}`" for c in cmds)
            if len(value) > 1024:  # límite de Discord por campo de embed
                value = value[:1000] + "…"
            embed.add_field(name=label, value=value, inline=False)

        embed.set_footer(text="Algunos comandos requieren permisos de administrador o moderador.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="ayuda")
    @app_commands.describe(comando="Nombre del comando a consultar (ej. 'ban' o 'zkill corporacion')")
    async def ayuda_slash(self, interaction: discord.Interaction, comando: str | None = None):
        """/ayuda [comando] — muestra ayuda general o detalles de un comando específico."""
        await self._send_help_embed(interaction, comando)

    @ayuda_slash.autocomplete("comando")
    async def ayuda_autocomplete(self, interaction: discord.Interaction, current: str):
        current = current.lower()
        choices = []
        for cmd in self.bot.tree.walk_commands():
            if isinstance(cmd, app_commands.Group):
                continue
            if current in cmd.qualified_name.lower():
                choices.append(app_commands.Choice(name=cmd.qualified_name, value=cmd.qualified_name))
        return choices[:25]

    async def _send_status_embed(self, interaction: discord.Interaction):
        """Lógica compartida entre /status y /estado."""
        modules = self._load_modules()
        active_modules = [name for name, info in modules.items() if info.get("enabled")]
        embed = discord.Embed(title="Estado del bot", color=discord.Color.blurple())
        embed.add_field(name="Servidor", value=interaction.guild.name if interaction.guild else "No disponible",
                        inline=False)
        embed.add_field(name="Módulos activos", value=", ".join(active_modules) or "Ninguno", inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="estado")
    async def estado_slash(self, interaction: discord.Interaction):
        """/estado — muestra servidor y módulos activos."""
        await self._send_status_embed(interaction)

    # -------------------------------------------------------------------------
    # Slash commands: gestión de módulos
    # -------------------------------------------------------------------------

    @app_commands.command(name="modulos")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def modulos_slash(self, interaction: discord.Interaction):
        """/modulos — lista todos los módulos y su estado para este servidor."""
        modules = self._load_modules()
        guild_id = interaction.guild.id
        embed = discord.Embed(
            title="Estado de los módulos",
            description="Usa `/togglemodulo` para activar/desactivar módulos para este servidor.",
            color=discord.Color.blurple(),
        )
        for module_name, module_data in modules.items():
            # Un módulo solo es 'Activo' si está habilitado globalmente Y en este servidor
            globally_enabled = module_data.get("enabled", False)
            guild_enabled = await asyncio.to_thread(is_module_enabled, guild_id, module_name)
            
            category = module_data.get("category", "sin categoría")
            help_text = MODULE_DESCRIPTIONS.get(module_name, "Sin descripción disponible")
            
            if not globally_enabled:
                status = "🔘 Deshabilitado Globalmente"
            else:
                status = "✅ Activo" if guild_enabled else "❌ Inactivo"
                
            embed.add_field(
                name=module_name,
                value=f"{status} — *{category}*\n{help_text}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="recargar")
    @app_commands.check(is_bot_owner)
    async def recargar_slash(self, interaction: discord.Interaction, module_name: str):
        """/recargar [módulo] — recarga o carga el cog en caliente.

        Solo el dueño del bot: reload_extension afecta al proceso completo
        (todos los guilds a la vez), no solo al servidor donde se invoca —
        administrator=True local no era suficiente (ver _can_target_guild_sync
        para el mismo problema en /sync y /limpiarsync).
        """
        if module_name not in MODULE_EXTENSIONS:
            await interaction.response.send_message(f"No existe el módulo `{module_name}`.", ephemeral=True)
            return

        extension_path = MODULE_EXTENSIONS[module_name]
        try:
            try:
                await self.bot.reload_extension(extension_path)
                msg = f"✅ Módulo `{module_name}` recargado correctamente."
            except commands.ExtensionNotLoaded:
                await self.bot.load_extension(extension_path)
                msg = f"✅ Módulo `{module_name}` cargado correctamente por primera vez."

            await interaction.response.send_message(msg, ephemeral=True)
        except Exception as error:
            await interaction.response.send_message(f"❌ Error cargando/recargando `{module_name}`: {error}",
                                                    ephemeral=True)

    @recargar_slash.autocomplete("module_name")
    async def recargar_autocomplete(self, interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=f"{name} — {MODULE_DESCRIPTIONS.get(name, '')}"[:100], value=name)
            for name in MODULE_EXTENSIONS.keys()
            if current.lower() in name.lower()
        ][:25]

    @app_commands.command(name="sync")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(guild_id="ID del servidor (vacío = todos los servidores; 'current' = este servidor)")
    async def sync_slash(self, interaction: discord.Interaction, guild_id: str | None = None):
        """/sync — re-sincroniza comandos por servidor según módulos activos.

        Ya no registra comandos globales (eso hacía reaparecer comandos de módulos
        desactivados en todos los servidores). Sin guild_id: limpia globales y
        re-sincroniza todos los servidores del bot.
        """
        await interaction.response.defer(ephemeral=True)
        try:
            if guild_id:
                if guild_id == "current":
                    guild = interaction.guild
                else:
                    guild = self.bot.get_guild(int(guild_id))

                if not guild:
                    await interaction.followup.send("❌ Servidor no encontrado.", ephemeral=True)
                    return

                if not _can_target_guild_sync(interaction, guild):
                    await interaction.followup.send(
                        "❌ Solo puedes sincronizar tu propio servidor. Sincronizar otro "
                        "servidor requiere ser el dueño del bot.",
                        ephemeral=True,
                    )
                    return

                did_sync = await sync_guild_commands(self.bot, guild)
                if not did_sync:
                    await interaction.followup.send(
                        f"⏳ Ya hay un sync en curso para **{guild.name}** (probablemente esperando "
                        "el backoff de un rate-limit anterior de Discord). Volver a intentarlo ahora "
                        "no lo acelera — al contrario, puede sumar otro 429 y alargar la espera. "
                        "Esperá unos minutos y probá de nuevo.",
                        ephemeral=True)
                    return
                await interaction.followup.send(
                    f"✅ Comandos sincronizados localmente en **{guild.name}** (según sus módulos activos). Son instantáneos.",
                    ephemeral=True)
            else:
                if interaction.user.id not in OWNER_IDS:
                    await interaction.followup.send(
                        "❌ Re-sincronizar TODOS los servidores requiere ser el dueño del bot. "
                        "Usa `/sync guild_id:current` para sincronizar solo este servidor.",
                        ephemeral=True,
                    )
                    return

                removed = await clear_global_commands(self.bot)
                for index, guild in enumerate(self.bot.guilds):
                    if index > 0:
                        await asyncio.sleep(1)
                    await sync_guild_commands(self.bot, guild)
                await interaction.followup.send(
                    f"✅ Eliminados {removed} comandos globales. "
                    f"Re-sincronizados {len(self.bot.guilds)} servidores según sus módulos activos.",
                    ephemeral=True)
        except Exception as e:
            # Si el sync tardó demasiado (varios guilds en cola de rate-limit 429),
            # el token del webhook de la interacción puede haber expirado (~15 min)
            # y este followup.send() fallaría también con 401 Invalid Webhook Token,
            # escapándose como CommandInvokeError sin control. Se registra en logs
            # en vez de dejarlo propagar.
            try:
                await interaction.followup.send(f"❌ Error al sincronizar: {e}", ephemeral=True)
            except discord.HTTPException:
                logging.exception("No se pudo notificar el error de /sync (token de interacción probablemente expirado)")

    @app_commands.command(name="limpiarsync")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(guild_id="ID del servidor a limpiar (vacío para el servidor actual)")
    async def limpiarsync_slash(self, interaction: discord.Interaction, guild_id: str | None = None):
        """/limpiarsync — reconstruye la copia LOCAL de comandos de un servidor (fix para comandos duplicados).

        Corrige el bug de comandos duplicados en el selector "/" causado por haber usado
        /sync con un guild_id anteriormente. Reconstruye la copia local desde cero y
        vuelve a aplicar el filtrado por módulo de ESE servidor (no la deja en blanco,
        porque desde que existe el filtrado por módulo, la copia local de cada guild
        es justamente lo que hace que los módulos desactivados no muestren sus comandos).
        """
        await interaction.response.defer(ephemeral=True)
        try:
            if guild_id:
                guild = self.bot.get_guild(int(guild_id))
            else:
                guild = interaction.guild

            if not guild:
                await interaction.followup.send("❌ Servidor no encontrado.", ephemeral=True)
                return

            if not _can_target_guild_sync(interaction, guild):
                await interaction.followup.send(
                    "❌ Solo puedes limpiar el sync de tu propio servidor. Limpiar otro "
                    "servidor requiere ser el dueño del bot.",
                    ephemeral=True,
                )
                return

            did_sync = await sync_guild_commands(self.bot, guild)
            if not did_sync:
                await interaction.followup.send(
                    f"⏳ Ya hay un sync en curso para **{guild.name}** (probablemente esperando "
                    "el backoff de un rate-limit anterior de Discord). Esperá unos minutos y probá de nuevo.",
                    ephemeral=True)
                return

            await interaction.followup.send(
                f"✅ Comandos de **{guild.name}** reconstruidos según sus módulos activos. "
                f"Si siguen apareciendo duplicados en el cliente, cierra y vuelve a abrir Discord.",
                ephemeral=True,
            )
        except Exception as e:
            await interaction.followup.send(f"❌ Error al limpiar: {e}", ephemeral=True)

    @app_commands.command(name="togglemodulo")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def togglemodulo_slash(self, interaction: discord.Interaction, module_name: str):
        """/togglemodulo [módulo] — invierte el estado del módulo para este servidor."""
        modules = self._load_modules()
        normalized = self._normalize_module_name(module_name, modules)
        if normalized is None:
            await interaction.response.send_message(f"No existe el módulo `{module_name}`.",
                                                    ephemeral=True)
            return

        globally_enabled = modules.get(normalized, {}).get("enabled", False)
        if not globally_enabled:
            await interaction.response.send_message(
                f"Este módulo está deshabilitado globalmente en `modules.json`; "
                f"actívalo ahí y reinicia el bot antes de habilitarlo por servidor.",
                ephemeral=True,
            )
            return

        current_state = await asyncio.to_thread(is_module_enabled, interaction.guild.id, normalized)
        new_state = not current_state

        # Mismo resguardo que ModuleToggleSelect: admin controla su propio
        # interruptor (/config module, /togglemodulo). Apagarlo por /togglemodulo
        # a mano es tan fácil de hacer sin querer como desde el menú, así que
        # pasa por la misma confirmación en vez de aplicarse directo.
        if normalized == "admin" and not new_state:
            comandos = ", ".join(f"`{c}`" for c in ADMIN_MODULE_COMMANDS)
            await interaction.response.send_message(
                content=(
                    "⚠️ **Vas a desactivar el módulo `admin`.**\n"
                    f"Controla: {comandos}. Si lo apagas, este servidor pierde "
                    "**todos esos comandos** y no queda ninguna forma de "
                    "reactivarlo por slash command — solo expulsando y "
                    "reinvitando al bot, o pidiéndole al dueño del bot que lo "
                    "reactive manualmente.\n\n¿Seguro que quieres desactivarlo?"
                ),
                view=ConfirmDisableAdminView(self.bot, interaction.guild.id, 180),
                ephemeral=True,
            )
            return

        await asyncio.to_thread(toggle_guild_module, interaction.guild.id, normalized, new_state)

        await interaction.response.defer(ephemeral=True)
        await sync_guild_commands(self.bot, interaction.guild)

        estado = "activado" if new_state else "desactivado"
        descripcion = MODULE_DESCRIPTIONS.get(normalized, "")
        linea_desc = f"\n_{descripcion}_" if descripcion else ""
        await interaction.followup.send(
            f"Módulo `{normalized}` {estado} para este servidor.{linea_desc}\n"
            f"Sus comandos ya se actualizaron en Discord.",
            ephemeral=True,
        )

    @togglemodulo_slash.autocomplete("module_name")
    async def togglemodulo_autocomplete(self, interaction: discord.Interaction, current: str):
        modules = self._load_modules()
        choices = []
        for name, data in modules.items():
            estado = "✅ activo" if data.get("enabled", False) else "❌ inactivo"
            label = f"{name} ({estado}) — {MODULE_DESCRIPTIONS.get(name, '')}"[:100]
            if current.lower() in name.lower():
                choices.append(app_commands.Choice(name=label, value=name))
        return choices[:25]

    # -------------------------------------------------------------------------
    # Slash commands: grupo /config
    # -------------------------------------------------------------------------

    @config.command(name="show")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def config_show(self, interaction: discord.Interaction):
        """/config show — muestra todos los canales y roles configurados para este servidor."""
        guild_id = interaction.guild.id
        config = await asyncio.to_thread(get_or_create_guild_config, guild_id)
        modules = self._load_modules()

        embed = discord.Embed(
            title="Configuración del servidor",
            description="Valores configurados actualmente para este servidor (solo módulos activos).",
            color=discord.Color.green(),
        )

        def fmt_ch(ch_id):
            return f"<#{ch_id}>" if ch_id else "❌ No configurado"

        def fmt_role(r_id):
            return safe_role_mention(guild_id, r_id) if r_id else "❌ No configurado"

        def fmt_bool(val):
            return "✅ Sí" if val else "❌ No"

        # Helper para saber si un módulo está realmente operativo en este guild
        async def is_active(name):
            return await self._module_active(guild_id, name)

        # Canales base (siempre se muestran)
        embed.add_field(name="Canal de logs de config", value=fmt_ch(config.config_logs_channel), inline=True)
        embed.add_field(name="Canal de logs de admin", value=fmt_ch(config.admin_logs_channel), inline=True)

        # Módulo de Bienvenida — "activo" = canal configurado (sin flag welcome_enabled)
        if await is_active("welcome"):
            embed.add_field(name="Canal de bienvenida", value=fmt_ch(config.welcome_channel), inline=True)

        # Módulo de Moderación
        if await is_active("moderation"):
            embed.add_field(name="Canal de moderación", value=fmt_ch(config.mod_logs_channel), inline=True)
            embed.add_field(name="Canal de verificación", value=fmt_ch(config.verification_channel), inline=True)
            embed.add_field(name="AutoMod Activo", value=fmt_bool(config.automod_enabled), inline=True)
            embed.add_field(name="Umbrales (W/D/T)",
                            value=f"{config.automod_threshold_warn}/{config.automod_threshold_delete}/{config.automod_threshold_timeout}",
                            inline=True)
            embed.add_field(name="Timeout AutoMod", value=f"{config.automod_timeout_duration} min", inline=True)

        # Módulo EVE Online
        if await is_active("eve_online"):
            embed.add_field(name="Canal de killmails", value=fmt_ch(config.killmails_channel), inline=True)
            embed.add_field(name="Canal de anuncios", value=fmt_ch(config.announcements_channel), inline=True)
            embed.add_field(name="zKill Valor Mín.", value=format_isk(config.zkill_min_value), inline=True)
            embed.add_field(name="zKill Kills/Losses",
                            value=f"{fmt_bool(config.zkill_show_kills)} / {fmt_bool(config.zkill_show_losses)}",
                            inline=True)

        if await is_active("social"):
            embed.add_field(name="Canal de redes sociales", value=fmt_ch(config.social_channel), inline=True)
            embed.add_field(
                name="Rol alertas sociales",
                value=fmt_role(config.social_role) if hasattr(config, "social_role") else "No configurado",
                inline=True,
            )

        # Roles (se muestran si los módulos correspondientes están activos)
        if await is_active("moderation"):
            embed.add_field(name="Rol verificado", value=fmt_role(config.role_verified), inline=True)
            embed.add_field(name="Rol no verificado", value=fmt_role(config.role_not_verified), inline=True)
            embed.add_field(name="Rol cuenta nueva", value=fmt_role(config.role_new_account), inline=True)

        if await is_active("roles"):
            embed.add_field(name="Rol inactivo", value=fmt_role(config.role_inactive), inline=True)

        if await is_active("autorole"):
            embed.add_field(name="Rol auto-asignado", value=fmt_role(config.role_auto_assign), inline=True)

        # Prestigio: el estado real ya está en "Módulos del Bot" abajo
        # (antes leía prestige_enabled, flag eliminado del flujo).

        # Módulos del Bot (siempre se muestran la lista completa ✅/❌)
        module_list = []
        for name, info in modules.items():
            globally_enabled = info.get("enabled")
            guild_enabled = await asyncio.to_thread(is_module_enabled, guild_id, name)
            
            if not globally_enabled:
                status = "🔘"
            else:
                status = "✅" if guild_enabled else "❌"
            
            module_list.append(f"{status} **{name}**")

        embed.add_field(name="Módulos del Bot", value="\n".join(module_list) or "Ninguno", inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @config.command(name="channel")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(channel_type="Tipo de canal a configurar (solo módulos activos en este servidor)",
                           destination="Canal de texto donde se aplicará la configuración")
    async def config_channel(self, interaction: discord.Interaction, channel_type: str,
                             destination: discord.TextChannel):
        """
        /config channel [tipo] [#canal] — asigna un canal a una función del bot.
        Discord resuelve el canal por nombre (no hay que copiar IDs manualmente).
        El valor se guarda en GuildConfig en la columna correspondiente al tipo elegido.
        channel_type usa autocompletado filtrado por módulo activo (ver config_channel_autocomplete)
        en vez de choices estáticos, porque Discord no permite que un choices= cambie según el guild.
        """
        info = CHANNEL_TYPE_CONFIG.get(channel_type)
        if info is None or not await self._module_active(interaction.guild.id, info["module"]):
            await interaction.response.send_message(
                "Ese tipo de canal no existe o pertenece a un módulo desactivado en este servidor. "
                "Elige una de las sugerencias del autocompletado.",
                ephemeral=True,
            )
            return

        await asyncio.to_thread(update_guild_config, interaction.guild.id, **{info["column"]: destination.id})
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración · Canal actualizado",
            f"**{info['label']}** → {destination.mention}",
            discord.Color.blue(),
            actor=interaction.user,
        )
        await interaction.response.send_message(
            f"Canal de configuración actualizado: **{info['label']}** → {destination.mention}", ephemeral=True)

    @config_channel.autocomplete("channel_type")
    async def config_channel_autocomplete(self, interaction: discord.Interaction, current: str):
        current = current.lower()
        choices = []
        for value, info in CHANNEL_TYPE_CONFIG.items():
            if not await self._module_active(interaction.guild_id, info["module"]):
                continue
            if current in value.lower() or current in info["label"].lower():
                choices.append(app_commands.Choice(name=info["label"], value=value))
        return choices[:25]

    @config.command(name="role")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(role_type="Tipo de rol a configurar (solo módulos activos en este servidor)",
                           target_role="Rol a asignar")
    async def config_role(self, interaction: discord.Interaction, role_type: str,
                          target_role: discord.Role):
        """
        /config role [tipo] [@rol] — asigna un rol de Discord a una función del bot.
        Discord resuelve el rol por nombre. El valor se guarda en GuildConfig.
        role_type usa autocompletado filtrado por módulo activo, igual que config_channel.
        """
        info = ROLE_TYPE_CONFIG.get(role_type)
        if info is None or not await self._module_active(interaction.guild.id, info["module"]):
            await interaction.response.send_message(
                "Ese tipo de rol no existe o pertenece a un módulo desactivado en este servidor. "
                "Elige una de las sugerencias del autocompletado.",
                ephemeral=True,
            )
            return

        await asyncio.to_thread(update_guild_config, interaction.guild.id, **{info["column"]: target_role.id})
        role_display = safe_role_mention(interaction.guild.id, target_role.id)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "Configuración · Rol actualizado",
            f"**{info['label']}** → {role_display}",
            discord.Color.blue(),
            actor=interaction.user,
        )
        await interaction.response.send_message(f"Rol actualizado: **{info['label']}** → {role_display}",
                                                ephemeral=True)

    @config_role.autocomplete("role_type")
    async def config_role_autocomplete(self, interaction: discord.Interaction, current: str):
        current = current.lower()
        choices = []
        for value, info in ROLE_TYPE_CONFIG.items():
            if not await self._module_active(interaction.guild_id, info["module"]):
                continue
            if current in value.lower() or current in info["label"].lower():
                choices.append(app_commands.Choice(name=info["label"], value=value))
        return choices[:25]

    @config.command(name="module")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def config_module(self, interaction: discord.Interaction):
        """
        /config module — abre un menú desplegable para activar/desactivar módulos
        de este servidor, en vez de pedir el nombre por texto (evita errores de tipeo).
        """
        view = await ModuleToggleView.create(self.bot, interaction.guild.id, timeout=180)
        if not view.children[0].options:
            await interaction.response.send_message(
                "No hay módulos habilitados globalmente en `modules.json` para alternar.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "Elige un módulo para activarlo o desactivarlo en este servidor:",
            view=view,
            ephemeral=True,
        )

    @config.command(name="automod_setup")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        enabled="Activar o desactivar AutoMod",
        warn_threshold="Puntaje para advertir (ej: 21)",
        delete_threshold="Puntaje para borrar mensaje (ej: 41)",
        timeout_threshold="Puntaje para aplicar timeout (ej: 61)",
        timeout_duration="Duración del timeout en minutos"
    )
    async def config_automod_setup(
            self,
            interaction: discord.Interaction,
            enabled: bool = None,
            warn_threshold: int = None,
            delete_threshold: int = None,
            timeout_threshold: int = None,
            timeout_duration: int = None
    ):
        """Configura los umbrales y estado del AutoMod."""
        updates = {}
        if enabled is not None: updates["automod_enabled"] = 1 if enabled else 0
        if warn_threshold is not None: updates["automod_threshold_warn"] = warn_threshold
        if delete_threshold is not None: updates["automod_threshold_delete"] = delete_threshold
        if timeout_threshold is not None: updates["automod_threshold_timeout"] = timeout_threshold
        if timeout_duration is not None: updates["automod_timeout_duration"] = timeout_duration

        if not updates:
            await interaction.response.send_message("No has especificado ningún cambio.", ephemeral=True)
            return

        await asyncio.to_thread(update_guild_config, interaction.guild.id, **updates)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "AutoMod · Configuración actualizada",
            "Se modificaron umbrales o el estado del sistema.",
            discord.Color.blue(),
            actor=interaction.user,
            fields={k: str(v) for k, v in updates.items()}
        )
        await interaction.response.send_message(f"Configuración de AutoMod actualizada correctamente.", ephemeral=True)

    @config.command(name="automod_list")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(action="Acción a realizar", list_type="Tipo de lista", item="Dominio o palabra clave")
    @app_commands.choices(action=[
        app_commands.Choice(name="Añadir", value="add"),
        app_commands.Choice(name="Quitar", value="remove"),
        app_commands.Choice(name="Mostrar", value="show"),
    ], list_type=[
        app_commands.Choice(name="Lista Blanca (Dominios seguros)", value="whitelist"),
        app_commands.Choice(name="Lista Negra (Dominios bloqueados)", value="blacklist"),
        app_commands.Choice(name="Palabras de Scam (Fraude)", value="scam_word"),
    ])
    async def config_automod_list(
            self,
            interaction: discord.Interaction,
            action: app_commands.Choice[str],
            list_type: app_commands.Choice[str],
            item: str = None
    ):
        """Gestiona las listas de dominios y palabras prohibidas."""
        guild_id = interaction.guild.id

        if action.value == "show":
            items = await asyncio.to_thread(get_automod_list, guild_id, list_type.value)
            if not items:
                # Mostrar los defaults como referencia si la DB está vacía
                from services.automod_service import DEFAULT_WHITELIST, DEFAULT_BLACKLIST, DEFAULT_SCAM_WORDS
                if list_type.value == "whitelist":
                    items = DEFAULT_WHITELIST
                elif list_type.value == "blacklist":
                    items = DEFAULT_BLACKLIST
                else:
                    items = DEFAULT_SCAM_WORDS
                msg = f"Lista **{list_type.name}** (Valores por defecto):\n"
            else:
                msg = f"Lista **{list_type.name}** personalizada:\n"

            items_str = ", ".join([f"`{i}`" for i in items])
            await interaction.response.send_message(f"{msg}{items_str}", ephemeral=True)
            return

        if not item:
            await interaction.response.send_message(
                "Debes especificar un `item` (dominio o palabra) para añadir o quitar.", ephemeral=True)
            return

        if action.value == "add":
            await asyncio.to_thread(add_to_automod_list, guild_id, list_type.value, item)
            await interaction.response.send_message(f"✅ Añadido `{item}` a la {list_type.name}.", ephemeral=True)
        else:
            success = await asyncio.to_thread(remove_from_automod_list, guild_id, list_type.value, item)
            if success:
                await interaction.response.send_message(f"✅ Eliminado `{item}` de la {list_type.name}.", ephemeral=True)
            else:
                await interaction.response.send_message(f"❌ No se encontró `{item}` en la {list_type.name}.",
                                                        ephemeral=True)

    @config.command(name="automod_scores")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        new_account="Puntos por cuenta < 7 días",
        shortener="Puntos por uso de acortadores",
        unknown_domain="Puntos por dominio desconocido",
        blacklist_domain="Puntos por dominio en lista negra",
        scam_words="Puntos por palabras de scam",
        mass_ping="Puntos por más de 4 menciones",
        multiple_urls="Puntos por múltiples URLs",
        spam_pattern="Puntos por patrón de spam (puntuación excesiva)",
        duplicate="Puntos por el mismo mensaje repetido en varios canales",
        burst="Puntos por ráfaga de mensajes (5+ en 10s)",
        channel_spray="Puntos por escribir en 3+ canales distintos en 30s (cuenta comprometida/self-bot)",
    )
    async def config_automod_scores(
            self,
            interaction: discord.Interaction,
            new_account: int = None,
            shortener: int = None,
            unknown_domain: int = None,
            blacklist_domain: int = None,
            scam_words: int = None,
            mass_ping: int = None,
            multiple_urls: int = None,
            spam_pattern: int = None,
            duplicate: int = None,
            burst: int = None,
            channel_spray: int = None,
    ):
        """Configura los puntos que suma cada regla del AutoMod."""
        updates = {}
        if new_account is not None: updates["automod_score_new_account"] = new_account
        if shortener is not None: updates["automod_score_shortener"] = shortener
        if unknown_domain is not None: updates["automod_score_unknown_domain"] = unknown_domain
        if blacklist_domain is not None: updates["automod_score_blacklist_domain"] = blacklist_domain
        if scam_words is not None: updates["automod_score_scam_words"] = scam_words
        if mass_ping is not None: updates["automod_score_mass_ping"] = mass_ping
        if multiple_urls is not None: updates["automod_score_multiple_urls"] = multiple_urls
        if spam_pattern is not None: updates["automod_score_spam_pattern"] = spam_pattern
        if duplicate is not None: updates["automod_score_duplicate"] = duplicate
        if burst is not None: updates["automod_score_burst"] = burst
        if channel_spray is not None: updates["automod_score_channel_spray"] = channel_spray

        if not updates:
            await interaction.response.send_message("No has especificado ningún cambio.", ephemeral=True)
            return

        await asyncio.to_thread(update_guild_config, interaction.guild.id, **updates)
        await LoggingService.log_action(
            self.bot, interaction.guild,
            "AutoMod · Puntuaciones actualizadas",
            "Se ajustaron los valores de puntuación por regla.",
            discord.Color.blue(),
            actor=interaction.user,
            fields={k: str(v) for k, v in updates.items()}
        )
        await interaction.response.send_message(f"Puntuaciones de AutoMod actualizadas correctamente.", ephemeral=True)

    # -------------------------------------------------------------------------
    # Helpers internos para comandos de prefijo
    # -------------------------------------------------------------------------

    async def _show_config(self, ctx: commands.Context, category: str = None, key: str = None, value: str = None):
        """Muestra la configuración actual del servidor. Versión para comandos de prefijo (!config)."""
        config = await asyncio.to_thread(get_or_create_guild_config, ctx.guild.id)
        embed = discord.Embed(
            title="Configuración del servidor",
            description=(
                "Usa `!config channel <tipo> <id>` o `!config role <tipo> <id>` para actualizar.\n"
                "Usa `!config module <módulo> enable|disable` para cambiar módulos."
            ),
            color=discord.Color.green(),
        )
        embed.add_field(name="Canal de bienvenida", value=str(config.welcome_channel or "No configurado"), inline=False)
        embed.add_field(name="Canal de moderación", value=str(config.mod_logs_channel or "No configurado"),
                        inline=False)
        embed.add_field(name="Canal de verificación", value=str(config.verification_channel or "No configurado"),
                        inline=False)
        embed.add_field(name="Canal de killmails", value=str(config.killmails_channel or "No configurado"),
                        inline=False)
        embed.add_field(name="Canal de anuncios", value=str(config.announcements_channel or "No configurado"),
                        inline=False)
        embed.add_field(name="Canal de logs de config", value=str(config.config_logs_channel or "No configurado"),
                        inline=False)
        embed.add_field(name="Canal de logs de admin", value=str(config.admin_logs_channel or "No configurado"),
                        inline=False)
        embed.add_field(name="Rol verificado", value=str(config.role_verified or "No configurado"), inline=False)
        embed.add_field(name="Rol no verificado", value=str(config.role_not_verified or "No configurado"), inline=False)
        embed.add_field(name="Rol inactivo", value=str(config.role_inactive or "No configurado"), inline=False)
        embed.add_field(name="Rol cuenta nueva", value=str(config.role_new_account or "No configurado"), inline=False)
        embed.add_field(name="Rol auto-asignado", value=str(config.role_auto_assign or "No configurado"), inline=False)
        await ctx.send(embed=embed)

    async def _set_setting(self, ctx: commands.Context, category: str, setting: str, value: str):
        """
        Actualiza un canal o rol en GuildConfig a partir de un ID numérico.
        Llamado por !config channel/role cuando se pasan todos los argumentos directamente.
        Registra el cambio en el canal de logs si está configurado.
        """
        channel_keys = {
            "welcome": "welcome_channel",
            "mod_logs": "mod_logs_channel",
            "verification": "verification_channel",
            "killmails": "killmails_channel",
            "announcements": "announcements_channel",
            "config_logs": "config_logs_channel",
            "admin_logs": "admin_logs_channel",
        }
        role_keys = {
            "verified": "role_verified",
            "not_verified": "role_not_verified",
            "inactive": "role_inactive",
            "new_account": "role_new_account",
            "auto_assign": "role_auto_assign",
        }

        key_name = channel_keys.get(setting.lower()) if category == "channel" else role_keys.get(setting.lower())
        if key_name is None:
            await ctx.send(
                "Tipo inválido. Canales válidos: welcome, mod_logs, verification, killmails, announcements, config_logs, admin_logs. "
                "Roles válidos: verified, not_verified, inactive, new_account, auto_assign."
            )
            return

        if not value.isdigit():
            await ctx.send("El valor debe ser un ID numérico de Discord.")
            return

        await asyncio.to_thread(update_guild_config, ctx.guild.id, **{key_name: int(value)})
        await LoggingService.log_action(
            self.bot, ctx.guild,
            "Configuración · Actualización manual",
            f"Campo `{key_name}` actualizado.",
            discord.Color.blue(),
            actor=ctx.author,
        )
        await ctx.send(f"Configuración actualizada: `{key_name}` = `{value}`.")

        # Auditoría: registra quién cambió qué y cuándo en el canal de logs
        log_channel = await self._get_config_channel(ctx.guild.id)
        if log_channel is not None:
            await log_channel.send(f"{ctx.author.mention} actualizó `{key_name}` a `{value}`.")

    async def _set_module(self, ctx: commands.Context, module_name: str | None, action: str | None):
        """
        Activa o desactiva un módulo en modules.json desde el comando de prefijo.
        Registra el cambio en el canal de logs. El cambio requiere reinicio del bot.
        """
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

        log_channel = await self._get_config_channel(ctx.guild.id)
        if log_channel is not None:
            await log_channel.send(f"{ctx.author.mention} {status_text} el módulo `{normalized}`.")


async def setup(bot):
    await bot.add_cog(Admin(bot))