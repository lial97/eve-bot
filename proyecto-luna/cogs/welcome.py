import discord
from discord.ext import commands

from database import get_or_create_guild_config


class Welcome(commands.Cog):
    """
    Cog de bienvenida — envía un mensaje al canal configurado
    cada vez que un nuevo miembro entra al servidor.
    El canal se configura por servidor en la DB (GuildConfig.welcome_channel),
    no en el .env, para soportar múltiples servidores con el mismo bot.
    """

    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """
        Se dispara automáticamente cada vez que alguien entra al servidor.
        Requiere el intent 'members' activado en main.py y en el Developer Portal.
        """
        config = get_or_create_guild_config(member.guild.id)

        # Si el servidor no tiene canal de bienvenida configurado, no hacemos nada.
        # Para configurarlo: usar el comando de admin que actualiza GuildConfig.welcome_channel.
        if config.welcome_channel is None:
            print(f"ERROR: No hay canal de bienvenida configurado para el servidor {member.guild.id}")
            return

        canal = self.bot.get_channel(config.welcome_channel)
        # get_channel() retorna None si el bot no tiene acceso al canal o el ID es incorrecto
        if canal is None:
            print(f"ERROR: No se encontró el canal con ID {config.welcome_channel}")
            return

        # Texto de bienvenida definido en el plan de desarrollo (sección 1, punto 3).
        # Para modificar el mensaje: editar solo este bloque, el resto del cog no cambia.
        mensaje = (
            f"Hola {member.mention} ¡Bienvenido!\n\n"
            f"Para continuar debes:\n"
            f"1. Leer y aceptar las reglas.\n"
            f"2. Presentarte indicando:\n"
            f"   - Nombre de tu personaje en EVE\n"
            f"   - Tu rol en el juego\n"
            f"   - De qué país eres\n"
            f"   - Adjuntar captura de tu PJ donde se vean los skill points"
        )

        await canal.send(mensaje)


async def setup(bot):
    await bot.add_cog(Welcome(bot))
