import asyncio
import time

import discord
import logging
from datetime import datetime
from database import get_or_create_guild_config

logger = logging.getLogger(__name__)

# Caché para evitar fetch_channel repetitivos de canales que no existen o no son accesibles
INVALID_CHANNELS = {}  # {channel_id: timestamp_de_fallo}


class LoggingService:
    @staticmethod
    def format_user(user: discord.abc.User | None) -> str:
        """Mención legible para embeds de log, sin ID numérico."""
        if user is None:
            return "—"
        return user.mention

    @staticmethod
    def format_link(label: str, url: str | None) -> str:
        if not url or url == "N/A":
            return "—"
        return f"[{label}]({url})"

    @staticmethod
    async def log_action(
        bot,
        guild,
        title=None,
        description=None,
        color=discord.Color.blue(),
        actor=None,
        subject=None,
        member=None,
        fields=None,
        admin=True,
        embed=None,
    ):
        """
        Envía un embed al canal de logs del servidor.

        actor:   quien ejecutó la acción (campo «Por»).
        subject: miembro afectado (campo «Miembro»).
        member:  alias legacy de subject; preferir actor/subject en código nuevo.
        """
        if not guild:
            return

        if subject is None and member is not None:
            subject = member

        config = await asyncio.to_thread(get_or_create_guild_config, guild.id)
        local_embed = embed

        async def get_and_send(channel_id):
            nonlocal local_embed
            if not channel_id:
                return False

            if channel_id in INVALID_CHANNELS:
                if time.time() - INVALID_CHANNELS[channel_id] < 300:
                    return False

            channel = bot.get_channel(channel_id)
            if not channel:
                try:
                    channel = await bot.fetch_channel(channel_id)
                except Exception:
                    INVALID_CHANNELS[channel_id] = time.time()
                    return False

            if not channel:
                return False

            if local_embed is None:
                local_embed = discord.Embed(
                    title=title,
                    description=description,
                    color=color,
                    timestamp=datetime.utcnow(),
                )
                if actor is not None:
                    if getattr(actor, "bot", False):
                        local_embed.add_field(name="Origen", value="Automático", inline=True)
                    else:
                        local_embed.add_field(name="Por", value=LoggingService.format_user(actor), inline=True)
                        if isinstance(actor, discord.Member):
                            local_embed.set_thumbnail(url=actor.display_avatar.url)
                if subject is not None:
                    local_embed.add_field(name="Miembro", value=LoggingService.format_user(subject), inline=True)
                    if actor is None and isinstance(subject, discord.Member):
                        local_embed.set_thumbnail(url=subject.display_avatar.url)
                if fields:
                    for name, value in fields.items():
                        local_embed.add_field(name=name, value=value, inline=True)

            try:
                await channel.send(embed=local_embed)
                return True
            except discord.Forbidden:
                logger.warning("No se pudo enviar log al canal %s en %s: Sin permisos.", channel_id, guild.name)
                return False
            except Exception as e:
                logger.error("Error enviando log al canal %s: %s", channel_id, e)
                return False

        admin_logs_id = config.admin_logs_channel
        sent_to_admin = await get_and_send(admin_logs_id)

        # Enviar también a mod_logs si: no es un log admin-only (not admin), o si
        # sí lo es pero admin_logs falló/no está configurado (fallback). Antes esto
        # eran dos "if" separados que en el caso admin=True + sent_to_admin=False
        # evaluaban AMBOS a verdadero — el mismo log se mandaba dos veces a
        # mod_logs. Con una sola condición que ya cubre los dos casos, no hay
        # forma de que se dispare dos veces.
        mod_logs_id = config.mod_logs_channel
        if mod_logs_id and mod_logs_id != admin_logs_id and (not admin or not sent_to_admin):
            await get_and_send(mod_logs_id)
