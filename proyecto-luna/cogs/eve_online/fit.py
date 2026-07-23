import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.checks import check_module_enabled
from utils.eve_api import search_item_type
from utils.eveworkbench_api import (
    EWB_FIT_PAGE_URL, fetch_fit_eft, find_fits_for_ship, fit_index_size, refresh_fit_index,
)

logger = logging.getLogger(__name__)


class FitSelect(discord.ui.Select):
    """
    Menú para elegir cuál de los fits encontrados para una nave mostrar en
    detalle (EFT). Hasta 25 opciones — límite duro de discord.ui.Select,
    coincide con el limit=25 por defecto de find_fits_for_ship.
    """

    def __init__(self, ship_display_name: str, fits: list[dict]):
        self.ship_display_name = ship_display_name
        options = [
            discord.SelectOption(
                label=fit["name"][:100],
                description=f"por {fit['character_name']}"[:100],
                value=fit["id"],
            )
            for fit in fits
        ]
        super().__init__(
            placeholder=f"Elige un fit de {ship_display_name}...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        fit_id = self.values[0]
        await interaction.response.defer()

        eft = await fetch_fit_eft(fit_id)
        if not eft:
            await interaction.followup.send(
                "❌ No se pudo obtener el EFT de ese fit (puede haber dejado de estar publicado en EVE Workbench).",
                ephemeral=True,
            )
            return

        selected = next((o for o in self.options if o.value == fit_id), None)
        title = selected.label if selected else self.ship_display_name

        embed = discord.Embed(
            title=f"Fit — {title}",
            description=f"```\n{eft[:3900]}\n```",
            color=discord.Color.dark_teal(),
            url=f"{EWB_FIT_PAGE_URL}/{fit_id}",
        )
        embed.set_footer(text="EVE Workbench")
        await interaction.edit_original_response(embed=embed, view=self.view)


class FitSelectView(discord.ui.View):
    def __init__(self, ship_display_name: str, fits: list[dict], timeout: float | None = 180):
        super().__init__(timeout=timeout)
        self.add_item(FitSelect(ship_display_name, fits))


class Fit(commands.Cog):
    """
    Módulo de búsqueda de fits vía la API pública de EVE Workbench
    (eveworkbench.com). Mantiene un índice local en memoria (ship_id -> fits)
    refrescado 1 vez al día, porque la API no ofrece búsqueda por nave —
    solo permite paginar la lista completa de fits publicados (ver docstring
    de utils/eveworkbench_api.py para el detalle).
    """

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "eve_online")

    async def cog_load(self):
        self.refresh_fit_index_loop.start()

    def cog_unload(self):
        self.refresh_fit_index_loop.cancel()

    @tasks.loop(hours=24)
    async def refresh_fit_index_loop(self):
        await refresh_fit_index()

    @refresh_fit_index_loop.before_loop
    async def before_refresh(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="fit", description="Busca fits publicados en EVE Workbench para una nave")
    @app_commands.describe(nave="Nombre exacto de la nave (ej: Raven, Vexor, Malediction)")
    async def fit(self, interaction: discord.Interaction, nave: str):
        await interaction.response.defer(ephemeral=False)

        if fit_index_size() == 0:
            await interaction.followup.send(
                "⏳ El índice de fits todavía se está construyendo (puede tardar unos 30-40 minutos "
                "al arrancar el bot — la API de EVE Workbench es lenta para paginar). Intenta de nuevo más tarde."
            )
            return

        ship_id = await search_item_type(nave)
        if ship_id is None:
            await interaction.followup.send(
                f"❌ No se encontró la nave **{nave}**. Revisa que el nombre esté escrito "
                "exactamente igual que en el juego (ej: Raven, Vexor, Malediction)."
            )
            return

        fits = find_fits_for_ship(ship_id)
        if not fits:
            await interaction.followup.send(
                f"No hay fits publicados en EVE Workbench para **{nave}** en el índice actual."
            )
            return

        embed = discord.Embed(
            title=f"Fits para {nave}",
            description=f"Se encontraron {len(fits)} fit(s) publicados (más recientes primero). "
                        "Elige uno abajo para ver el detalle en formato EFT.",
            color=discord.Color.dark_teal(),
            url="https://eveworkbench.com/fits",
        )
        preview_lines = [f"• **{f['name']}** — por {f['character_name']}" for f in fits[:10]]
        embed.add_field(name="Más recientes", value="\n".join(preview_lines), inline=False)
        embed.set_footer(text="EVE Workbench")

        await interaction.followup.send(embed=embed, view=FitSelectView(nave, fits))


async def setup(bot):
    await bot.add_cog(Fit(bot))
