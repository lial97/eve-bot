import random
from datetime import datetime, timedelta

import discord
from discord.ext import commands

from database import Prestige, SessionLocal


class PrestigeCog(commands.Cog):
    REWARD_INTERVAL = timedelta(minutes=1)
    REWARD_AMOUNT = 0.1
    BAN_THRESHOLD = -10.0

    def __init__(self, bot):
        self.bot = bot

    def _get_prestige_record(self, session, guild_id: int, user_id: int) -> Prestige:
        record = (
            session.query(Prestige)
            .filter_by(guild_id=guild_id, user_id=user_id)
            .first()
        )
        if record is None:
            record = Prestige(guild_id=guild_id, user_id=user_id, points=0.0)
            session.add(record)
            session.commit()
            session.refresh(record)
        return record

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        with SessionLocal() as session:
            record = self._get_prestige_record(session, message.guild.id, message.author.id)
            now = datetime.utcnow()
            if record.last_message_at is None or now - record.last_message_at >= self.REWARD_INTERVAL:
                record.points = round(record.points + self.REWARD_AMOUNT, 2)
                record.last_message_at = now
                session.commit()

    @commands.command(name="prestigiodown")
    @commands.has_permissions(administrator=True)
    async def prestigiodown(self, ctx: commands.Context, member: discord.Member, *, reason: str = "Falta de conducta"):
        with SessionLocal() as session:
            record = self._get_prestige_record(session, ctx.guild.id, member.id)
            penalty = round(random.uniform(-3.0, -0.1), 2)
            record.points = round(record.points + penalty, 2)
            session.commit()

            await ctx.send(
                f"{member.mention} ha perdido {penalty} puntos de prestigio. Total: {record.points:.2f}. Razón: {reason}"
            )

            if record.points <= self.BAN_THRESHOLD:
                await ctx.send(
                    f"{member.mention} ha alcanzado {record.points:.2f} puntos y será expulsado según la regla de prestigio."
                )
                try:
                    await ctx.guild.ban(member, reason="Prestigio -10 o menor")
                except discord.Forbidden:
                    await ctx.send("No tengo permisos para banear a ese usuario.")

    @commands.command(name="prestigio")
    async def prestigio(self, ctx: commands.Context, member: discord.Member = None):
        target = member or ctx.author
        with SessionLocal() as session:
            record = self._get_prestige_record(session, ctx.guild.id, target.id)
            await ctx.send(f"{target.mention} tiene {record.points:.2f} puntos de prestigio.")

    @commands.command(name="rankprestigio")
    async def rankprestigio(self, ctx: commands.Context):
        with SessionLocal() as session:
            records = (
                session.query(Prestige)
                .filter_by(guild_id=ctx.guild.id)
                .order_by(Prestige.points.desc())
                .limit(10)
                .all()
            )

        if not records:
            await ctx.send("No hay datos de prestigio todavía.")
            return

        description = []
        for rank, record in enumerate(records, start=1):
            member = ctx.guild.get_member(record.user_id)
            name = member.display_name if member else f"Usuario ID {record.user_id}"
            description.append(f"**{rank}.** {name} — {record.points:.2f}")

        await ctx.send("\n".join(description))


async def setup(bot):
    await bot.add_cog(PrestigeCog(bot))
