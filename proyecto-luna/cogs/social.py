"""
Módulo social: alertas de Twitch / YouTube / Kick por servidor.

Cada guild configura canal (+ rol opcional) y su watchlist con slash commands.
Las cuentas NO van en el .env — solo las API keys de las apps del bot.

Plantillas por suscripción (`custom_message`):
  {rol} {nombre} {plataforma} {url} {juego}
Si custom_message es NULL, se usa la plantilla por defecto de la plataforma.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from datetime import datetime

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from database import (
    SOCIAL_MAX_PER_PLATFORM,
    add_social_subscription,
    count_social_subscriptions,
    get_or_create_guild_config,
    get_social_subscriptions,
    is_module_enabled,
    is_social_seen,
    mark_social_seen,
    remove_social_subscription,
    update_guild_config,
)
from utils.checks import check_module_enabled
from utils import kick_api, twitch_api, youtube_rss
from utils.kick_api import KickAPIError
from utils.twitch_api import TwitchAPIError
from utils.youtube_rss import YouTubeAPIError

logger = logging.getLogger(__name__)

TWITCH_COLOR = discord.Color.from_rgb(145, 70, 255)
YOUTUBE_COLOR = discord.Color.from_rgb(255, 0, 0)
KICK_COLOR = discord.Color.from_rgb(83, 252, 24)

PLATFORM_LABELS = {
    "twitch": "Twitch",
    "youtube": "YouTube",
    "kick": "Kick",
}

DEFAULT_TEMPLATES = {
    "twitch": "{rol} {nombre} está en vivo — {url}",
    "kick": "{rol} {nombre} está en vivo — {url}",
    "youtube": "{rol} {nombre} subió un video nuevo — {url}",
}

# Sugerencias de autocomplete para el parámetro `mensaje` (value máx. 100 chars en Discord).
MESSAGE_VAR_HINTS = [
    ("{rol}", "Mención del rol de alertas"),
    ("{nombre}", "Nombre del creador"),
    ("{plataforma}", "Twitch, YouTube o Kick"),
    ("{url}", "Link al stream o vídeo"),
    ("{juego}", "Juego (Twitch/Kick; vacío en YouTube)"),
]

_MULTI_SPACE = re.compile(r"[ \t]{2,}")


def render_social_message(
    template: str,
    *,
    rol: str = "",
    nombre: str = "",
    plataforma: str = "",
    url: str = "",
    juego: str = "",
) -> str:
    """
    Sustituye variables de plantilla y limpia espacios huérfanos
    (p. ej. si {rol} está vacío no deja un hueco raro al inicio).
    """
    # Si el usuario escribió @{rol} pero rol ya tiene @ (como @everyone)
    # o es una mención <@&ID>, evitamos el doble @ reemplazando @{rol} primero.
    # Si rol está vacío, también eliminamos @{rol} para no dejar un @ suelto.
    template = template.replace("@{rol}", rol or "")

    text = (
        template.replace("{rol}", rol or "")
        .replace("{nombre}", nombre or "")
        .replace("{plataforma}", plataforma or "")
        .replace("{url}", url or "")
        .replace("{juego}", juego or "")
    )
    # Limpieza final de posibles dobles @ por si acaso
    text = text.replace("@@everyone", "@everyone").replace("@@here", "@here")
    
    text = _MULTI_SPACE.sub(" ", text)
    return text.strip()


class Social(commands.GroupCog, group_name="social"):
    """Alertas de redes: Twitch (live), YouTube (vídeo nuevo), Kick (live)."""

    media = app_commands.Group(
        name="media",
        description="Añadir, quitar o listar canales a vigilar",
    )
    channel = app_commands.Group(
        name="channel",
        description="Canal (y rol) donde se publican las alertas",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        super().__init__()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "social")

    async def cog_load(self) -> None:
        if not self.poll_streams.is_running():
            self.poll_streams.start()
        if not self.poll_youtube.is_running():
            self.poll_youtube.start()

    def cog_unload(self) -> None:
        self.poll_streams.cancel()
        self.poll_youtube.cancel()

    # ----------------------------------------------------------------
    #  Autocomplete de variables de plantilla
    # ----------------------------------------------------------------

    async def mensaje_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        current = current or ""
        choices: list[app_commands.Choice[str]] = []

        # Plantillas por defecto (útiles al campo vacío)
        defaults = [
            ("Plantilla live (Twitch/Kick)", DEFAULT_TEMPLATES["twitch"]),
            ("Plantilla vídeo (YouTube)", DEFAULT_TEMPLATES["youtube"]),
            (
                "Ejemplo con rol y emoji",
                "{rol} {nombre} acaba de subir un video nuevo",
            ),
        ]
        for name, value in defaults:
            if len(value) > 100:
                continue
            if not current or current.lower() in name.lower() or current.lower() in value.lower():
                choices.append(app_commands.Choice(name=name[:100], value=value))

        for var, desc in MESSAGE_VAR_HINTS:
            if current.endswith("{") or (
                "{" in current and not current.rstrip().endswith("}")
                and current.rsplit("{", 1)[-1].find("}") == -1
            ):
                prefix = current.rsplit("{", 1)[0]
                value = (prefix + var)[:100]
            elif current and var not in current:
                value = f"{current.rstrip()} {var}".strip()[:100]
            else:
                value = var

            label = f"{var} — {desc}"[:100]
            if (
                not current
                or current.lower() in label.lower()
                or var.startswith(current)
                or current.endswith("{")
            ):
                choices.append(app_commands.Choice(name=label, value=value))

        # Deduplicar por value preservando orden
        seen: set[str] = set()
        unique: list[app_commands.Choice[str]] = []
        for c in choices:
            if c.value in seen:
                continue
            seen.add(c.value)
            unique.append(c)
            if len(unique) >= 25:
                break
        return unique

    # ----------------------------------------------------------------
    #  Canal destino + rol para {rol}
    # ----------------------------------------------------------------

    @channel.command(name="set", description="Define el canal de alertas y el rol a mencionar")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        destino="Canal de texto para las alertas",
        rol="Rol que se inserta en {rol} (opcional; omítelo para no mencionar)",
    )
    async def channel_set(
        self,
        interaction: discord.Interaction,
        destino: discord.TextChannel,
        rol: discord.Role | None = None,
    ):
        updates: dict = {"social_channel": destino.id}
        if rol is not None:
            updates["social_role"] = rol.id
        update_guild_config(interaction.guild.id, **updates)

        msg = f"Canal de redes sociales: {destino.mention}"
        if rol is not None:
            msg += f"\nRol para `{{rol}}`: {rol.mention}"
        else:
            config = get_or_create_guild_config(interaction.guild.id)
            if config.social_role:
                msg += f"\nRol actual (sin cambios): <@&{config.social_role}>"
            else:
                msg += "\nSin rol configurado — `{rol}` se omitirá en las plantillas."
        await interaction.response.send_message(msg, ephemeral=True)

    @channel.command(name="view", description="Muestra el canal y el rol de alertas")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def channel_view(self, interaction: discord.Interaction):
        config = get_or_create_guild_config(interaction.guild.id)
        ch = f"<#{config.social_channel}>" if config.social_channel else "No configurado"
        role = f"<@&{config.social_role}>" if config.social_role else "No configurado"
        await interaction.response.send_message(
            f"Canal de alertas: {ch}\nRol `{{rol}}`: {role}",
            ephemeral=True,
        )

    @app_commands.command(name="status", description="Estado del módulo social en este servidor")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def status(self, interaction: discord.Interaction):
        config = get_or_create_guild_config(interaction.guild.id)
        enabled = is_module_enabled(interaction.guild.id, "social")
        ch = f"<#{config.social_channel}>" if config.social_channel else "No configurado"
        role = f"<@&{config.social_role}>" if config.social_role else "No configurado"
        n_tw = count_social_subscriptions(interaction.guild.id, "twitch")
        n_yt = count_social_subscriptions(interaction.guild.id, "youtube")
        n_kk = count_social_subscriptions(interaction.guild.id, "kick")
        embed = discord.Embed(
            title="Módulo social",
            color=discord.Color.blurple(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Activo en este servidor", value="Sí" if enabled else "No", inline=True)
        embed.add_field(name="Canal", value=ch, inline=True)
        embed.add_field(name="Rol `{rol}`", value=role, inline=True)
        embed.add_field(
            name="Suscripciones",
            value=(
                f"Twitch: {n_tw}/{SOCIAL_MAX_PER_PLATFORM}\n"
                f"YouTube: {n_yt}/{SOCIAL_MAX_PER_PLATFORM}\n"
                f"Kick: {n_kk}/{SOCIAL_MAX_PER_PLATFORM}"
            ),
            inline=False,
        )
        apis = [
            f"Twitch API: {'OK' if twitch_api.twitch_configured() else 'sin keys en .env'}",
            f"Kick API: {'OK' if kick_api.kick_configured() else 'sin keys en .env'}",
            "YouTube RSS: OK (sin key; YOUTUBE_API_KEY opcional)",
        ]
        embed.add_field(name="Credenciales del bot", value="\n".join(apis), inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ----------------------------------------------------------------
    #  /social media add | remove | list
    # ----------------------------------------------------------------

    @media.command(name="add", description="Añade un canal de Twitch, YouTube o Kick a vigilar")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        plataforma="Plataforma del canal",
        canal="Pega el link de tu canal (o tu @usuario, o el ID) — el bot lo resuelve solo",
        mensaje="Plantilla del aviso (opcional). Variables: {rol} {nombre} {plataforma} {url} {juego}",
    )
    @app_commands.choices(
        plataforma=[
            app_commands.Choice(name="Twitch", value="twitch"),
            app_commands.Choice(name="YouTube", value="youtube"),
            app_commands.Choice(name="Kick", value="kick"),
        ]
    )
    @app_commands.autocomplete(mensaje=mensaje_autocomplete)
    async def media_add(
        self,
        interaction: discord.Interaction,
        plataforma: app_commands.Choice[str],
        canal: str,
        mensaje: str | None = None,
    ):
        platform = plataforma.value
        await interaction.response.defer(ephemeral=True)

        if platform == "twitch":
            result = await self._resolve_and_seed_twitch(canal)
        elif platform == "youtube":
            result = await self._resolve_and_seed_youtube(canal)
        else:
            result = await self._resolve_and_seed_kick(canal)

        if isinstance(result, str):
            return await interaction.followup.send(result, ephemeral=True)

        external_id, display_name, login_or_slug, seed_event_ids = result

        item, status = add_social_subscription(
            interaction.guild.id,
            platform,
            external_id,
            display_name=display_name,
            login_or_slug=login_or_slug,
            custom_message=mensaje,
        )
        if status == "exists":
            return await interaction.followup.send(
                f"**{display_name}** ya está en la lista de {PLATFORM_LABELS[platform]}.",
                ephemeral=True,
            )
        if status == "limit":
            return await interaction.followup.send(
                f"Límite alcanzado ({SOCIAL_MAX_PER_PLATFORM} {PLATFORM_LABELS[platform]} por servidor).",
                ephemeral=True,
            )

        for event_id in seed_event_ids:
            mark_social_seen(interaction.guild.id, platform, event_id)

        tpl_note = (
            f"Plantilla: `{item.custom_message}`"
            if item.custom_message
            else f"Plantilla por defecto: `{DEFAULT_TEMPLATES[platform]}`"
        )
        await interaction.followup.send(
            f"**{PLATFORM_LABELS[platform]}** · **{display_name}** añadido.\n{tpl_note}",
            ephemeral=True,
        )

    @media.command(name="remove", description="Quita un canal de la lista de vigilancia")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        plataforma="Plataforma del canal",
        canal="Nick, @handle, ID o URL (el mismo que usaste al añadir, o el nombre)",
    )
    @app_commands.choices(
        plataforma=[
            app_commands.Choice(name="Twitch", value="twitch"),
            app_commands.Choice(name="YouTube", value="youtube"),
            app_commands.Choice(name="Kick", value="kick"),
        ]
    )
    async def media_remove(
        self,
        interaction: discord.Interaction,
        plataforma: app_commands.Choice[str],
        canal: str,
    ):
        platform = plataforma.value
        await interaction.response.defer(ephemeral=True)

        lookup = canal.strip()
        # Intentar resolver a ID estable si hay API
        if platform == "twitch" and twitch_api.twitch_configured():
            login = twitch_api.parse_twitch_login(canal)
            if login:
                try:
                    async with aiohttp.ClientSession() as session:
                        user = await twitch_api.resolve_user(session, login)
                        lookup = user["id"]
                except TwitchAPIError:
                    lookup = login
        elif platform == "kick" and kick_api.kick_configured():
            slug = kick_api.parse_kick_slug(canal)
            if slug:
                try:
                    async with aiohttp.ClientSession() as session:
                        ch = await kick_api.resolve_channel(session, slug)
                        lookup = ch["id"]
                except KickAPIError:
                    lookup = slug
        elif platform == "youtube":
            cid = youtube_rss.extract_channel_id_literal(canal)
            if cid:
                lookup = cid

        ok = remove_social_subscription(interaction.guild.id, platform, lookup)
        if ok:
            await interaction.followup.send(
                f"Suscripción de {PLATFORM_LABELS[platform]} eliminada.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                f"No encontré ese canal en la lista de {PLATFORM_LABELS[platform]}.",
                ephemeral=True,
            )

    @media.command(name="list", description="Lista canales vigilados (todas o una plataforma)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(plataforma="Filtrar por plataforma (opcional)")
    @app_commands.choices(
        plataforma=[
            app_commands.Choice(name="Twitch", value="twitch"),
            app_commands.Choice(name="YouTube", value="youtube"),
            app_commands.Choice(name="Kick", value="kick"),
            app_commands.Choice(name="Todas", value="all"),
        ]
    )
    async def media_list(
        self,
        interaction: discord.Interaction,
        plataforma: app_commands.Choice[str] | None = None,
    ):
        plat_filter = None if plataforma is None or plataforma.value == "all" else plataforma.value
        items = get_social_subscriptions(interaction.guild.id, plat_filter)
        if not items:
            return await interaction.response.send_message(
                "No hay canales vigilados. Usa `/social media add`.",
                ephemeral=True,
            )

        by_plat: dict[str, list] = defaultdict(list)
        for item in items:
            by_plat[item.platform].append(item)

        lines: list[str] = []
        for plat in ("twitch", "youtube", "kick"):
            group = by_plat.get(plat)
            if not group:
                continue
            lines.append(f"**{PLATFORM_LABELS[plat]}** ({len(group)}/{SOCIAL_MAX_PER_PLATFORM})")
            for i in group:
                name = i.display_name or i.login_or_slug or i.external_id
                slug = i.login_or_slug or i.external_id
                tpl = i.custom_message or "(plantilla por defecto)"
                if len(tpl) > 60:
                    tpl = tpl[:57] + "…"
                lines.append(f"• **{name}** (`{slug}`) — `{tpl}`")

        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    # ----------------------------------------------------------------
    #  Resolución + seed por plataforma
    # ----------------------------------------------------------------

    async def _resolve_and_seed_twitch(
        self, canal: str
    ) -> tuple[str, str, str, list[str]] | str:
        if not twitch_api.twitch_configured():
            return "El bot no tiene TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET en el `.env`."
        login = twitch_api.parse_twitch_login(canal)
        if not login:
            return "Formato inválido. Usa un nick (`shroud`) o un enlace `https://twitch.tv/shroud`."
        try:
            async with aiohttp.ClientSession() as session:
                user = await twitch_api.resolve_user(session, login)
                streams = await twitch_api.get_streams_by_user_ids(session, [user["id"]])
        except TwitchAPIError as exc:
            return str(exc)
        seeds = [f"stream:{s['stream_id']}" for s in streams]
        return user["id"], user["display_name"], user["login"], seeds

    async def _resolve_and_seed_youtube(
        self, canal: str
    ) -> tuple[str, str, str, list[str]] | str:
        try:
            async with aiohttp.ClientSession() as session:
                ch = await youtube_rss.resolve_channel(session, canal)
        except YouTubeAPIError as exc:
            return str(exc)
        seeds = [f"video:{vid}" for vid in (ch.get("latest_video_ids") or [])]
        return ch["id"], ch["display_name"], ch["id"], seeds

    async def _resolve_and_seed_kick(
        self, canal: str
    ) -> tuple[str, str, str, list[str]] | str:
        if not kick_api.kick_configured():
            return "El bot no tiene KICK_CLIENT_ID / KICK_CLIENT_SECRET en el `.env`."
        slug = kick_api.parse_kick_slug(canal)
        if not slug:
            return "Formato inválido. Usa un slug (`xqc`) o `https://kick.com/xqc`."
        try:
            async with aiohttp.ClientSession() as session:
                ch = await kick_api.resolve_channel(session, slug)
        except KickAPIError as exc:
            return str(exc)
        seeds: list[str] = []
        if ch.get("is_live") and ch.get("stream_start"):
            seeds.append(f"kick_stream:{ch['id']}:{ch['stream_start']}")
            seeds.append(f"kick_stream:{ch['id']}")
        return ch["id"], ch["display_name"], ch["slug"], seeds

    # ----------------------------------------------------------------
    #  Polling global
    # ----------------------------------------------------------------

    @tasks.loop(minutes=2.5)
    async def poll_streams(self):
        await self._poll_twitch()
        await self._poll_kick()

    @poll_streams.before_loop
    async def before_poll_streams(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(15)

    @tasks.loop(minutes=8)
    async def poll_youtube(self):
        await self._poll_youtube()

    @poll_youtube.before_loop
    async def before_poll_youtube(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(30)

    async def _poll_twitch(self):
        if not twitch_api.twitch_configured():
            return
        subs = get_social_subscriptions(platform="twitch")
        if not subs:
            return

        by_user: dict[str, list] = defaultdict(list)
        meta: dict[str, tuple[str | None, str | None]] = {}
        for s in subs:
            by_user[s.external_id].append(s)
            meta[s.external_id] = (s.login_or_slug, s.display_name)

        try:
            async with aiohttp.ClientSession() as session:
                streams = await twitch_api.get_streams_by_user_ids(session, list(by_user.keys()))
        except TwitchAPIError as exc:
            logger.warning("Poll Twitch: %s", exc)
            return

        for stream in streams:
            uid = stream["user_id"]
            event_id = f"stream:{stream['stream_id']}"
            login = stream.get("user_login") or (meta.get(uid) or (None, None))[0] or uid
            url = f"https://twitch.tv/{login}"
            nombre = stream.get("user_name") or (meta.get(uid) or (None, None))[1] or login
            juego = stream.get("game_name") or ""
            for sub in by_user.get(uid, []):
                await self._announce_if_new(
                    sub=sub,
                    event_id=event_id,
                    embed=self._twitch_embed(stream, login),
                    nombre=nombre,
                    url=url,
                    juego=juego,
                )

    async def _poll_kick(self):
        if not kick_api.kick_configured():
            return
        subs = get_social_subscriptions(platform="kick")
        if not subs:
            return

        by_user: dict[str, list] = defaultdict(list)
        for s in subs:
            by_user[s.external_id].append(s)

        try:
            async with aiohttp.ClientSession() as session:
                streams = await kick_api.get_livestreams_by_user_ids(session, list(by_user.keys()))
        except KickAPIError as exc:
            logger.warning("Poll Kick: %s", exc)
            return

        for stream in streams:
            uid = stream["user_id"]
            event_id = f"kick_stream:{stream['stream_id']}"
            slug = stream.get("slug") or ""
            url = f"https://kick.com/{slug}" if slug else "https://kick.com"
            nombre = stream.get("display_name") or slug
            juego = stream.get("category") or ""
            for sub in by_user.get(uid, []):
                await self._announce_if_new(
                    sub=sub,
                    event_id=event_id,
                    embed=self._kick_embed(stream),
                    nombre=nombre,
                    url=url,
                    juego=juego,
                )

    async def _poll_youtube(self):
        subs = get_social_subscriptions(platform="youtube")
        if not subs:
            return

        by_channel: dict[str, list] = defaultdict(list)
        for s in subs:
            by_channel[s.external_id].append(s)

        async with aiohttp.ClientSession() as session:
            for channel_id, sub_list in by_channel.items():
                videos = await youtube_rss.fetch_channel_videos(session, channel_id, limit=5)
                for video in reversed(videos):
                    event_id = f"video:{video['video_id']}"
                    nombre = video.get("channel_title") or channel_id
                    url = video.get("url") or f"https://www.youtube.com/watch?v={video['video_id']}"
                    for sub in sub_list:
                        await self._announce_if_new(
                            sub=sub,
                            event_id=event_id,
                            embed=self._youtube_embed(video),
                            nombre=nombre,
                            url=url,
                            juego="",
                        )
                await asyncio.sleep(0.4)

    async def _announce_if_new(
        self,
        *,
        sub,
        event_id: str,
        embed: discord.Embed,
        nombre: str,
        url: str,
        juego: str = "",
    ) -> None:
        guild_id = sub.guild_id
        platform = sub.platform
        if not is_module_enabled(guild_id, "social"):
            return
        if is_social_seen(guild_id, platform, event_id):
            return
        config = get_or_create_guild_config(guild_id)
        if not config.social_channel:
            return
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return
        channel = guild.get_channel(config.social_channel)
        if channel is None:
            return

        rol_mention = ""
        if config.social_role:
            role = guild.get_role(config.social_role)
            if role is not None:
                rol_mention = role.mention

        template = sub.custom_message or DEFAULT_TEMPLATES.get(platform, "{nombre} — {url}")
        content = render_social_message(
            template,
            rol=rol_mention,
            nombre=nombre,
            plataforma=PLATFORM_LABELS.get(platform, platform),
            url=url,
            juego=juego,
        )

        try:
            kwargs: dict = {"embed": embed}
            if content:
                kwargs["content"] = content
            # Si hay mención de rol, no silenciar notificaciones
            await channel.send(**kwargs)
            mark_social_seen(guild_id, platform, event_id)
        except discord.Forbidden:
            logger.warning(
                "Sin permiso para enviar alertas social en guild=%s channel=%s",
                guild_id,
                config.social_channel,
            )
        except discord.HTTPException as exc:
            logger.warning("Error enviando alerta social: %s", exc)

    @staticmethod
    def _twitch_embed(stream: dict, login: str) -> discord.Embed:
        url = f"https://twitch.tv/{login}"
        embed = discord.Embed(
            title=stream.get("title") or "En vivo",
            url=url,
            color=TWITCH_COLOR,
            timestamp=datetime.utcnow(),
            description=f"**{stream.get('user_name') or login}** está en directo",
        )
        embed.add_field(name="Juego", value=stream.get("game_name") or "—", inline=True)
        if stream.get("viewer_count") is not None:
            embed.add_field(name="Espectadores", value=str(stream["viewer_count"]), inline=True)
        if stream.get("thumbnail_url"):
            embed.set_image(url=stream["thumbnail_url"])
        embed.set_footer(text="Twitch · En vivo")
        return embed

    @staticmethod
    def _kick_embed(stream: dict) -> discord.Embed:
        slug = stream.get("slug") or ""
        url = f"https://kick.com/{slug}" if slug else "https://kick.com"
        embed = discord.Embed(
            title=stream.get("title") or "En vivo",
            url=url,
            color=KICK_COLOR,
            timestamp=datetime.utcnow(),
            description=f"**{stream.get('display_name') or slug}** está en directo",
        )
        if stream.get("category"):
            embed.add_field(name="Categoría", value=stream["category"], inline=True)
        if stream.get("viewer_count") is not None:
            embed.add_field(name="Espectadores", value=str(stream["viewer_count"]), inline=True)
        if stream.get("thumbnail_url"):
            embed.set_image(url=stream["thumbnail_url"])
        embed.set_footer(text="Kick · En vivo")
        return embed

    @staticmethod
    def _youtube_embed(video: dict) -> discord.Embed:
        embed = discord.Embed(
            title=video.get("title") or "Vídeo nuevo",
            url=video.get("url"),
            color=YOUTUBE_COLOR,
            timestamp=datetime.utcnow(),
            description=f"Nuevo vídeo de **{video.get('channel_title') or 'YouTube'}**",
        )
        if video.get("thumbnail_url"):
            embed.set_image(url=video["thumbnail_url"])
        embed.set_footer(text="YouTube · Vídeo nuevo")
        return embed


async def setup(bot: commands.Bot):
    await bot.add_cog(Social(bot))
