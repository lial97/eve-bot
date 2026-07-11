import discord
from discord import app_commands
from discord.ext import commands
from config import PAYPAL_DONATE_URL
from utils.checks import check_module_enabled

class Donate(commands.Cog):
    """
    Cog simple para el comando /donate.
    No requiere base de datos ni APIs externas: solo responde con un
    embed que contiene el link de donación. La respuesta es efímera
    (ephemeral=True) para que no se llene el canal de mensajes del bot
    si varias personas usan el comando.
    Comando abierto a todos, sin restricción de permisos.
    """

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "donate")

    @app_commands.command(name="donate", description="Muestra el link para apoyar a Luna Bot con una donación")
    async def donate(self, interaction: discord.Interaction):
        """Slash command: /donate — muestra el link de PayPal, solo visible para quien lo usa."""
        embed = discord.Embed(
            title="Apoya a Luna Bot",
            description=(
                "Si te gusta el bot y quieres ayudar a mantenerlo funcionando "
                "(hosting, mantenimiento, nuevas funciones), puedes hacer una "
                "donación aquí:"
            ),
            color=discord.Color.gold(),
        )
        embed.add_field(name="PayPal", value=PAYPAL_DONATE_URL, inline=False)
        embed.set_footer(text="¡Gracias por tu apoyo, sea cual sea la cantidad!")

        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Donate(bot))
