import discord
from discord.ext import commands

from config import EVE_REGION_JITA
from utils.eve_api import fetch_market_orders, search_item_type
from utils.helpers import format_isk


class Prices(commands.Cog):
    """
    Cog para consultar precios de mercado en EVE Online usando la API ESI.
    Flujo del comando !precio:
      1. Convierte el nombre del item a un type_id con search_item_type()
      2. Descarga órdenes de compra y venta desde ESI para la región Jita
      3. Calcula el mejor precio y la media, y lo muestra en un embed
    La región se configura con EVE_REGION_JITA en config.py (por defecto: The Forge).
    """

    def __init__(self, bot):
        self.bot = bot

    async def find_item_type(self, query: str) -> dict | None:
        """
        Convierte el nombre de texto que escribe el usuario en un type_id de EVE.
        Retorna un dict con type_id y name, o None si el item no existe en ESI.
        El type_id es necesario para todas las consultas de mercado a la API.
        """
        type_id = await search_item_type(query)
        if type_id is None:
            return None
        return {"type_id": type_id, "name": query}

    def summarize_orders(self, orders: list[dict], order_type: str) -> dict[str, float]:
        """
        Calcula el mejor precio y la media a partir de una lista de órdenes ESI.
        Para órdenes de compra (buy): el mejor precio es el más ALTO (lo que más te pagan).
        Para órdenes de venta (sell): el mejor precio es el más BAJO (lo más barato disponible).
        Retorna count=0 y precios en 0.0 si no hay órdenes, para no crashear el embed.
        """
        prices = [order["price"] for order in orders if "price" in order]
        if not prices:
            return {"best": 0.0, "average": 0.0, "count": 0}

        # buy → max porque quieres vender al que más paga
        # sell → min porque quieres comprar al que más barato vende
        best = max(prices) if order_type == "buy" else min(prices)
        average = sum(prices) / len(prices)
        return {"best": best, "average": average, "count": len(prices)}

    @commands.command(name="precio")
    async def precio(self, ctx: commands.Context, *, item_name: str):
        """
        Comando de prefijo: !precio [nombre del item]
        Ejemplos:
          !precio Tritanium
          !precio Caldari Navy Raven
          !precio Large Shield Extender II
        El nombre se pasa completo gracias a `*` en el parámetro (captura todo el texto).
        Si el nombre no coincide exactamente con ESI, el bot avisa que no encontró el item.
        """
        await ctx.send(f"Buscando precio para **{item_name}**...")

        item = await self.find_item_type(item_name)
        if item is None:
            await ctx.send("No encontré ese ítem en EVE.")
            return

        # Consultamos compra y venta en paralelo conceptualmente, pero ESI no
        # soporta batching, así que son dos requests secuenciales.
        buy_orders = await fetch_market_orders(item["type_id"], EVE_REGION_JITA, "buy")
        sell_orders = await fetch_market_orders(item["type_id"], EVE_REGION_JITA, "sell")

        # Si cualquiera de las dos consultas falla (rate limit, ESI caído), abortamos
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
        # El footer muestra cuántas órdenes se analizaron como referencia de confiabilidad
        embed.set_footer(text=f"Órdenes analizadas: compra {buy_summary['count']}, venta {sell_summary['count']}")

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Prices(bot))
