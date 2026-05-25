import discord
from discord.ext import commands
from config import CHANNEL_BIENVENIDA

class Welcome(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member):
        canal = self.bot.get_channel(CHANNEL_BIENVENIDA)

        if canal is None:
            print(f"ERROR: No se encontró el canal con ID {CHANNEL_BIENVENIDA}")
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
