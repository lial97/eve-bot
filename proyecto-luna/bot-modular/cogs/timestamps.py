from datetime import datetime, timezone

import discord
from discord.ext import commands


class Timestamps(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _format_timestamp(self, dt: datetime) -> str:
        timestamp = int(dt.replace(tzinfo=timezone.utc).timestamp())
        return (
            f"<t:{timestamp}:R> — relativo\n"
            f"<t:{timestamp}:F> — fecha completa\n"
            f"<t:{timestamp}:d> — fecha corta\n"
            f"<t:{timestamp}:T> — hora precisa\n"
            f"<t:{timestamp}:D> — fecha larga"
        )

    def _parse_text(self, text: str) -> datetime | None:
        text = text.strip().replace("/", "-")
        if text.isdigit():
            return datetime.fromtimestamp(int(text), timezone.utc)

        try:
            if " " in text and "T" not in text:
                text = text.replace(" ", "T")
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return None

    @commands.command(name="timestamp", aliases=["ts"])
    async def timestamp(self, ctx: commands.Context, *, date_text: str = None):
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
