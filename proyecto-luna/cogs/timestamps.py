from datetime import datetime, timezone

import discord
from discord.ext import commands


class Timestamps(commands.Cog):
    """
    Cog para generar timestamps de Discord a partir de una fecha o Unix timestamp.
    Discord renderiza los timestamps automáticamente en la zona horaria de cada usuario,
    lo que los hace ideales para anunciar eventos del servidor o fleets de EVE.
    Uso: !timestamp / !ts [fecha]
    """

    def __init__(self, bot):
        self.bot = bot

    def _format_timestamp(self, dt: datetime) -> str:
        """
        Convierte un datetime a las cinco variantes de timestamp que soporta Discord.
        Discord usa el formato <t:UNIX:ESTILO> donde UNIX es segundos desde epoch UTC.
        Cada estilo se renderiza diferente en el cliente de Discord:
          :R → "hace 3 minutos" / "en 2 horas"  (relativo, se actualiza solo)
          :F → "28 de mayo de 2026 20:00"        (fecha y hora completa)
          :d → "28/05/2026"                       (fecha corta)
          :T → "20:00:00"                         (hora con segundos)
          :D → "28 de mayo de 2026"               (fecha larga sin hora)
        """
        timestamp = int(dt.replace(tzinfo=timezone.utc).timestamp())
        return (
            f"<t:{timestamp}:R> — relativo\n"
            f"<t:{timestamp}:F> — fecha completa\n"
            f"<t:{timestamp}:d> — fecha corta\n"
            f"<t:{timestamp}:T> — hora precisa\n"
            f"<t:{timestamp}:D> — fecha larga"
        )

    def _parse_text(self, text: str) -> datetime | None:
        """
        Convierte texto ingresado por el usuario a un objeto datetime UTC.
        Acepta tres formatos:
          1. Unix timestamp numérico:  "1748390400"
          2. ISO 8601 con espacio:     "2026-05-28 20:00"  (se convierte a "2026-05-28T20:00")
          3. ISO 8601 estándar:        "2026-05-28T20:00" o "2026-05-28T20:00+02:00"
        Las fechas sin zona horaria se asumen UTC.
        Retorna None si ningún formato coincide, para que el comando muestre error al usuario.
        """
        text = text.strip().replace("/", "-")  # Normaliza separadores de fecha (/ → -)

        # Si el texto es solo números, se trata como Unix timestamp
        if text.isdigit():
            return datetime.fromtimestamp(int(text), timezone.utc)

        try:
            # Reemplaza el espacio por T para que fromisoformat lo acepte
            if " " in text and "T" not in text:
                text = text.replace(" ", "T")
            dt = datetime.fromisoformat(text)
            # Si no tiene zona horaria explícita, asumimos que es UTC
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return None

    @commands.command(name="timestamp", aliases=["ts"])
    async def timestamp(self, ctx: commands.Context, *, date_text: str = None):
        """
        Comando de prefijo: !timestamp [fecha] / !ts [fecha]
        Sin argumento: genera los timestamps para el momento actual.
        Con argumento: genera los timestamps para la fecha indicada.
        Ejemplos:
          !ts                        → ahora mismo
          !ts 2026-05-28 20:00       → fecha en formato ISO
          !ts 1748390400             → Unix timestamp directo
        """
        # Sin argumento usamos la hora actual en UTC
        if date_text is None:
            dt = datetime.now(timezone.utc)
        else:
            dt = self._parse_text(date_text)
            if dt is None:
                await ctx.send(
                    "No pude interpretar la fecha. Usa un formato ISO como `2026-05-28 20:00` o un timestamp Unix."
                )
                return

        content = self._format_timestamp(dt)
        embed = discord.Embed(
            title="Timestamp de Discord",
            description=content,
            color=discord.Color.green(),
        )
        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Timestamps(bot))
