import discord
from discord import app_commands
from discord.ext import commands

from config import ANTHROPIC_API_KEY

# Importación condicional: si el paquete 'anthropic' no está instalado,
# el cog carga igual pero deshabilita el comando !fit con un mensaje claro.
# Para activar: pip install anthropic  y añadir ANTHROPIC_API_KEY al .env
try:
    from anthropic import Anthropic
except ImportError:
    Anthropic = None


class FitAdvisor(commands.Cog):
    """
    Cog opcional para sugerir fits de naves usando la IA de Claude (Anthropic).
    Requiere: paquete 'anthropic' instalado y ANTHROPIC_API_KEY en el .env.
    Si falta cualquiera de los dos, el cog carga pero !fit responde con un error descriptivo.
    Comando: !fit [nave] [actividad]
      Ejemplo: !fit Raven misiones_nivel4
    """

    def __init__(self, bot):
        self.bot = bot
        # self.client queda en None si falta la key o el paquete.
        # El comando !fit verifica esto antes de hacer cualquier llamada a la API.
        self.client = None
        if ANTHROPIC_API_KEY and Anthropic is not None:
            self.client = Anthropic(api_key=ANTHROPIC_API_KEY)

    def _build_prompt(self, ship_type: str, activity: str) -> str:
        """
        Construye el prompt enviado a Claude.
        Editar aquí para cambiar el formato de respuesta (módulos, drones, explicación).
        El prompt define el tono y estructura de la respuesta sin tocar el resto del cog.
        """
        return (
            "Eres un asesor experto en EVE Online. "
            "El jugador pide un fit para una nave específica y una actividad determinada. "
            "Responde con: nombre de la nave, propósito del fit, módulos activos, módulos pasivos, drones si aplica, y una breve explicación. "
            "Evita listas muy largas. Usa un formato claro y fácilmente legible.\n\n"
            f"Nave: {ship_type}\n"
            f"Actividad: {activity}\n"
        )

    async def _request_fit(self, ship_type: str, activity: str) -> str | None:
        """
        Llama a la API de Anthropic y devuelve el texto de la respuesta, o None si falla.
        AVISO: Este código usa la API legacy de 'completions' (Claude 1/2).
        Para Claude 3+ (incluyendo claude-haiku, claude-sonnet, claude-opus) hay que migrar a:
            client.messages.create(model=..., max_tokens=..., messages=[{"role": "user", "content": prompt}])
        El modelo 'claude-3.5-mini' no existe — usar 'claude-haiku-4-5-20251001' o similar.
        El except genérico silencia errores de API (rate limit, key inválida) — revisar logs si !fit no responde.
        """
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

    @app_commands.command(name="fit", description="Asesora sobre fits para una nave y actividad")
    @app_commands.describe(ship_type="Nombre de la nave", activity="Actividad para el fit")
    async def fit(self, interaction: discord.Interaction, ship_type: str, *, activity: str):
        """
        Slash command: /fit <ship_type> <activity>
        Pide a Anthropic un fit para la nave y la actividad indicada.
        """
        if ANTHROPIC_API_KEY is None:
            await interaction.response.send_message(
                "No está configurada la API key de Anthropic para el asesor de fit.",
                ephemeral=True,
            )
            return

        if Anthropic is None:
            await interaction.response.send_message(
                "Falta la librería de Anthropic en el entorno. Instala el paquete `anthropic`.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        fit_text = await self._request_fit(ship_type, activity)
        if not fit_text:
            await interaction.followup.send("No se pudo generar el fit en este momento. Intenta de nuevo más tarde.")
            return

        embed = discord.Embed(
            title=f"Fit recomendado para {ship_type}",
            description=fit_text,
            color=discord.Color.purple(),
        )
        await interaction.followup.send(embed=embed)


async def setup(bot):
    await bot.add_cog(FitAdvisor(bot))
