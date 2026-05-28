import discord
from discord.ext import commands

from config import EVE_REGION_JITA
from utils.eve_api import fetch_market_orders, search_item_type
from utils.helpers import format_isk


class Prices(commands.Cog):
    """Cog para consultar precios de mercado en EVE Online usando ESI."""

    def __init__(self, bot):
        self.bot = bot

    async def find_item_type(self, query: str) -> dict | None:
        """Busca el tipo de item EVE a partir del nombre proporcionado."""
        type_id = await search_item_type(query)
        if type_id is None:
            return None
        return {"type_id": type_id, "name": query}

    def summarize_orders(self, orders: list[dict], order_type: str) -> dict[str, float]:
        """Genera un resumen con el mejor precio y la media de las órdenes."""
        prices = [order["price"] for order in orders if "price" in order]
        if not prices:
            return {"best": 0.0, "average": 0.0, "count": 0}

        best = max(prices) if order_type == "buy" else min(prices)
        average = sum(prices) / len(prices)
        return {"best": best, "average": average, "count": len(prices)}

    @commands.command(name="precio")
    async def precio(self, ctx: commands.Context, *, item_name: str):
        """Consulta el precio de un ítem en el mercado de Jita."""
        await ctx.send(f"Buscando precio para **{item_name}**...")

        item = await self.find_item_type(item_name)
        if item is None:
            await ctx.send("No encontré ese ítem en EVE.")
            return

        buy_orders = await fetch_market_orders(item["type_id"], EVE_REGION_JITA, "buy")
        sell_orders = await fetch_market_orders(item["type_id"], EVE_REGION_JITA, "sell")

        if buy_orders is None or sell_orders is None:
            await ctx.send("No pude obtener datos de mercado de EVE en este momento.")
            return

        buy_summary = self.summarize_orders(buy_orders, "buy")
        sell_summary = self.summarize_orders(sell_orders, "sell")

        embed = discord.Embed(
            title=f"Precio de mercado para {item_name}",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Mejor compra (Jita)", value=format_isk(buy_summary["best"]), inline=True)
        embed.add_field(name="Promedio compra", value=format_isk(buy_summary["average"]), inline=True)
        embed.add_field(name="Mejor venta (Jita)", value=format_isk(sell_summary["best"]), inline=True)
        embed.add_field(name="Promedio venta", value=format_isk(sell_summary["average"]), inline=True)
        embed.set_footer(text=f"Órdenes analizadas: compra {buy_summary['count']}, venta {sell_summary['count']}")

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Prices(bot))
