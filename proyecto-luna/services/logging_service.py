import discord
import logging
from datetime import datetime
from database import get_or_create_guild_config

logger = logging.getLogger(__name__)

# Caché para evitar fetch_channel repetitivos de canales que no existen o no son accesibles
INVALID_CHANNELS = {} # {channel_id: timestamp_de_fallo}

class LoggingService:
    @staticmethod
    async def log_action(bot, guild, title=None, description=None, color=discord.Color.blue(), member=None, fields=None, admin=True, embed=None):
        """
        Envía un embed al canal de logs.
        Si admin=True, se envía prioritariamente a admin_logs.
        Si admin=False, se envía a admin_logs (monitoreo total) y también a mod_logs.
        """
        if not guild:
            return

        config = get_or_create_guild_config(guild.id)
        local_embed = embed

        async def get_and_send(channel_id):
            nonlocal local_embed
            if not channel_id:
                return False
            
            # Si el canal falló hace menos de 5 minutos, no reintentar fetch
            import time
            if channel_id in INVALID_CHANNELS:
                if time.time() - INVALID_CHANNELS[channel_id] < 300:
                    return False
            
            channel = bot.get_channel(channel_id)
            if not channel:
                try:
                    channel = await bot.fetch_channel(channel_id)
                except:
                    INVALID_CHANNELS[channel_id] = time.time()
                    return False
            
            if not channel:
                return False

            if local_embed is None:
                local_embed = discord.Embed(
                    title=title,
                    description=description,
                    color=color,
                    timestamp=datetime.utcnow()
                )
                if member:
                    local_embed.set_thumbnail(url=member.display_avatar.url)
                    local_embed.add_field(name="Usuario", value=f"{member.mention} ({member.id})", inline=False)
                if fields:
                    for name, value in fields.items():
                        local_embed.add_field(name=name, value=value, inline=True)

            try:
                await channel.send(embed=local_embed)
                return True
            except discord.Forbidden:
                logger.warning(f"No se pudo enviar log al canal {channel_id} en {guild.name}: Sin permisos.")
                return False
            except Exception as e:
                logger.error(f"Error enviando log al canal {channel_id}: {e}")
                return False

        # 1. Siempre intentar enviar al canal de logs de administración (monitoreo total)
        admin_logs_id = config.admin_logs_channel
        sent_to_admin = await get_and_send(admin_logs_id)

        # 2. Si es una acción de moderación (admin=False) o si no hay canal de admin, intentar mod_logs
        mod_logs_id = config.mod_logs_channel
        if mod_logs_id and (not admin or not sent_to_admin) and mod_logs_id != admin_logs_id:
            await get_and_send(mod_logs_id)
        
        # 3. Fallback: si no se envió a ninguno y admin=True, intentar mod_logs de todas formas
        if admin and not sent_to_admin and mod_logs_id and not mod_logs_id == admin_logs_id:
             await get_and_send(mod_logs_id)
