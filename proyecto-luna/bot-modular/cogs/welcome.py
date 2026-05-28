import discord
from discord.ext import commands

from database import get_or_create_guild_config


class Welcome(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member):
        config = get_or_create_guild_config(member.guild.id)
        if config.welcome_channel is None:
            print(f"ERROR: No hay canal de bienvenida configurado para el servidor {member.guild.id}")
            return

        canal = self.bot.get_channel(config.welcome_channel)
        if canal is None:
            print(f"ERROR: No se encontró el canal con ID {config.welcome_channel}")
            return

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
