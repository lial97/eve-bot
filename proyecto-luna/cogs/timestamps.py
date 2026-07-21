from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.checks import check_module_enabled


class Timestamps(commands.Cog):
    """
    Cog para generar timestamps de Discord a partir de una fecha con campos específicos.
    Discord renderiza los timestamps automáticamente en la zona horaria de cada usuario.
    """

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "timestamps")

    @app_commands.command(name="timestamp", description="Genera un timestamp legible para Discord")
    @app_commands.describe(
        dia="Día del mes (1-31)",
        mes="Mes del año (1-12)",
        anio="Año (ej. 2026)",
        hora="Hora en formato militar (0-23)",
        minuto="Minuto (0-59)",
        estilo="Tipo de formato del timestamp"
    )
    @app_commands.choices(estilo=[
        app_commands.Choice(name="Relativo (hace un mes)", value="R"),
        app_commands.Choice(name="Fecha completa (jueves, 28 de mayo de 2026, 15:00)", value="F"),
        app_commands.Choice(name="Fecha corta (28/5/26)", value="d"),
        app_commands.Choice(name="Hora precisa (15:00:00)", value="T"),
        app_commands.Choice(name="Fecha larga (28 de mayo de 2026)", value="D"),
    ])
    async def timestamp(
        self, 
        interaction: discord.Interaction, 
        dia: int, 
        mes: int, 
        anio: int, 
        hora: int = 0, 
        minuto: int = 0,
        estilo: str = "F"
    ):
        """
        Slash command: /timestamp - Genera un timestamp de Discord con campos específicos.
        """
        try:
            # Construimos la fecha con los datos proporcionados (asumimos UTC por defecto)
            dt = datetime(anio, mes, dia, hora, minuto, tzinfo=timezone.utc)
        except ValueError as e:
            await interaction.response.send_message(
                f"Fecha inválida: {e}. Por favor verifica los valores ingresados.",
                ephemeral=True
            )
            return

        ts_value = int(dt.timestamp())
        discord_ts = f"<t:{ts_value}:{estilo}>"
        
        # El usuario pidió que sea fácil de copiar e insertar
        embed = discord.Embed(
            title="Timestamp Generado",
            description=f"Aquí tienes tu código para copiar e insertar en Discord:",
            color=discord.Color.green(),
        )
        embed.add_field(name="Vista previa", value=discord_ts, inline=False)
        embed.add_field(name="Código (copiar y pegar)", value=f"`{discord_ts}`", inline=False)
        
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Timestamps(bot))
