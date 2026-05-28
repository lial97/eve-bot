import discord
from discord.ext import commands

from config import ANTHROPIC_API_KEY

try:
    from anthropic import Anthropic
except ImportError:
    Anthropic = None


class FitAdvisor(commands.Cog):
    """Cog para sugerir fits de naves usando IA."""

    def __init__(self, bot):
        self.bot = bot
        self.client = None
        if ANTHROPIC_API_KEY and Anthropic is not None:
            self.client = Anthropic(api_key=ANTHROPIC_API_KEY)

    def _build_prompt(self, ship_type: str, activity: str) -> str:
        """Crea el prompt para enviar a la IA de Claude."""
        return (
            "Eres un asesor experto en EVE Online. "
            "El jugador pide un fit para una nave específica y una actividad determinada. "
            "Responde con: nombre de la nave, propósito del fit, módulos activos, módulos pasivos, drones si aplica, y una breve explicación. "
            "Evita listas muy largas. Usa un formato claro y fácilmente legible.\n\n"
            f"Nave: {ship_type}\n"
            f"Actividad: {activity}\n"
        )

    async def _request_fit(self, ship_type: str, activity: str) -> str | None:
        """Llama al API de Anthropic para obtener una recomendación de fit."""
        if self.client is None:
            return None

        prompt = self._build_prompt(ship_type, activity)
        try:
            response = self.client.completions.create(
                model="claude-3.5-mini",
                prompt=prompt,
                max_tokens_to_sample=512,
                temperature=0.7,
            )
            return getattr(response, "completion", None) or response.get("completion")
        except Exception:
            return None

    @commands.command(name="fit")
    async def fit(self, ctx: commands.Context, ship_type: str, *, activity: str):
        """Genera un fit recomendado para una nave y actividad solicitadas."""
        if ANTHROPIC_API_KEY is None:
            await ctx.send("No está configurada la API key de Anthropic para el asesor de fit.")
            return

        if Anthropic is None:
            await ctx.send("Falta la librería de Anthropic en el entorno. Instala el paquete `anthropic`.")
            return

        await ctx.send(f"Consultando fit de {ship_type} para {activity}...")
        fit_text = await self._request_fit(ship_type, activity)
        if not fit_text:
            await ctx.send("No se pudo generar el fit en este momento. Intenta de nuevo más tarde.")
            return

        embed = discord.Embed(
            title=f"Fit recomendado para {ship_type}",
            description=fit_text,
            color=discord.Color.purple(),
        )
        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(FitAdvisor(bot))
