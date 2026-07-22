import asyncio

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.checks import check_module_enabled
from utils.eve_api import (
    EVE_HUBS,
    fetch_market_orders,
    find_item_match,
    market_item_index_size,
    refresh_market_item_index,
    search_item_type,
)
from utils.helpers import format_isk

# Choices del parámetro `sistema`: uno por cada hub de EVE_HUBS (utils/eve_api.py).
# Se arma una sola vez al cargar el módulo porque app_commands.choices necesita
# la lista en tiempo de decoración, no puede depender de datos dinámicos.
SISTEMA_CHOICES = [
    app_commands.Choice(name=hub["label"], value=key) for key, hub in EVE_HUBS.items()
]


class Prices(commands.Cog):
    """
    Cog para consultar precios de mercado en EVE Online usando la API ESI.
    Flujo del comando /precio:
      1. Busca el nombre del item contra el índice local (utils/eve_api.py,
         find_item_match) — coincidencia exacta o, si no hay, el mejor
         candidato por fuzzy match ("¿quisiste decir X?").
      2. Descarga órdenes de compra y venta desde ESI para la región del hub
         elegido (por defecto Jita) y las filtra al sistema exacto del hub.
      3. Calcula mejor precio, media y volumen total, y lo muestra en un embed.
    El índice local se refresca 1 vez al día (refresh_item_index) porque ESI
    no tiene búsqueda flexible: /universe/ids/ exige coincidencia exacta.
    """

    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await check_module_enabled(interaction, "eve_online")

    async def cog_load(self) -> None:
        if not self.refresh_item_index.is_running():
            self.refresh_item_index.start()

    def cog_unload(self) -> None:
        self.refresh_item_index.cancel()

    @tasks.loop(hours=24)
    async def refresh_item_index(self):
        await refresh_market_item_index()

    @refresh_item_index.before_loop
    async def before_refresh_item_index(self):
        # tasks.loop dispara de inmediato al arrancar (no espera antes de la
        # primera vuelta salvo que se retrase acá), así que el índice queda
        # listo poco después de que el bot conecta, sin bloquear la carga.
        await self.bot.wait_until_ready()

    def summarize_orders(self, orders: list[dict], order_type: str) -> dict:
        """
        Calcula el mejor precio, la media y el volumen total a partir de una
        lista de órdenes ESI (ya filtradas al sistema que interesa).
        Para órdenes de compra (buy): el mejor precio es el más ALTO (lo que más te pagan).
        Para órdenes de venta (sell): el mejor precio es el más BAJO (lo más barato disponible).
        Retorna count=0 y precios en 0.0 si no hay órdenes, para no crashear el embed.
        """
        prices = [order["price"] for order in orders if "price" in order]
        if not prices:
            return {"best": 0.0, "average": 0.0, "count": 0, "volume": 0}

        # buy → max porque quieres vender al que más paga
        # sell → min porque quieres comprar al que más barato vende
        best = max(prices) if order_type == "buy" else min(prices)
        average = sum(prices) / len(prices)
        volume = sum(order.get("volume_remain", 0) for order in orders)
        return {"best": best, "average": average, "count": len(prices), "volume": volume}

    @app_commands.command(name="precio", description="Busca el precio de un item en EVE Online")
    @app_commands.describe(
        item_name="Nombre del item a buscar en EVE",
        sistema="Hub de mercado a consultar (por defecto: Jita)",
    )
    @app_commands.choices(sistema=SISTEMA_CHOICES)
    async def precio(
        self,
        interaction: discord.Interaction,
        item_name: str,
        sistema: app_commands.Choice[str] = None,
    ):
        """
        Slash command: /precio <item_name> [sistema]
        Busca el item en EVE (con fuzzy match si no hay coincidencia exacta),
        consulta el mercado del hub elegido y muestra precios en un embed.
        """
        await interaction.response.defer(ephemeral=True)

        hub_key = sistema.value if sistema is not None else "jita"
        hub = EVE_HUBS[hub_key]

        match = find_item_match(item_name)
        if match is None:
            # El índice local puede estar vacío (bot recién arrancado, aún sin
            # el primer refresh) o el item puede ser nuevo. Fallback: intentar
            # una resolución exacta en vivo contra ESI antes de rendirse.
            type_id = await search_item_type(item_name)
            if type_id is None:
                await interaction.followup.send(
                    f"No encontré ningún ítem parecido a **{item_name}**."
                )
                return
            match = {"type_id": type_id, "name": item_name, "exact": True, "score": 100.0}

        # Concurrentes en vez de secuenciales: son dos requests independientes
        # (buy/sell), esperarlas una tras otra duplica la latencia que percibe
        # quien pidió /precio sin ninguna necesidad.
        buy_orders, sell_orders = await asyncio.gather(
            fetch_market_orders(match["type_id"], hub["region_id"], "buy"),
            fetch_market_orders(match["type_id"], hub["region_id"], "sell"),
        )

        if buy_orders is None or sell_orders is None:
            await interaction.followup.send("No pude obtener datos de mercado de EVE en este momento.")
            return

        # ESI da órdenes por REGIÓN; se filtran al sistema exacto del hub
        # elegido (cada orden trae system_id) para no mezclar Jita con el
        # resto de sistemas de The Forge, por ejemplo.
        system_id = hub["system_id"]
        buy_orders = [o for o in buy_orders if o.get("system_id") == system_id]
        sell_orders = [o for o in sell_orders if o.get("system_id") == system_id]

        buy_summary = self.summarize_orders(buy_orders, "buy")
        sell_summary = self.summarize_orders(sell_orders, "sell")

        embed = discord.Embed(
            title=match["name"],
            description=f"Price information for {hub['label']}",
            color=discord.Color.blue(),
        )

        if not match["exact"]:
            embed.add_field(
                name="⚠️ Warning",
                value=(
                    f"\"{item_name}\" no coincidió exactamente con ningún ítem que conozca. "
                    f"¿Quisiste decir **{match['name']}**?"
                ),
                inline=False,
            )

        embed.add_field(
            name=f"Sell ({sell_summary['count']} orders, {sell_summary['volume']:,} items)",
            value=(
                f"• Lowest: {format_isk(sell_summary['best'])}\n"
                f"• Average: {format_isk(sell_summary['average'])}"
            ),
            inline=False,
        )
        embed.add_field(
            name=f"Buy ({buy_summary['count']} orders, {buy_summary['volume']:,} items)",
            value=(
                f"• Highest: {format_isk(buy_summary['best'])}\n"
                f"• Average: {format_isk(buy_summary['average'])}"
            ),
            inline=False,
        )

        indexed = market_item_index_size()
        embed.set_footer(
            text=f"EVE Online Market · ESI · {indexed:,} items indexados" if indexed
            else "EVE Online Market · ESI"
        )

        await interaction.followup.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Prices(bot))
