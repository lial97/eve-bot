from datetime import datetime, timedelta

import discord
from discord.ext import commands, tasks

from config import INACTIVITY_DAYS
from database import MemberActivity, get_or_create_guild_config, SessionLocal


class Roles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.check_inactivity.start()

    def cog_unload(self):
        self.check_inactivity.cancel()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        with SessionLocal() as session:
            activity = (
                session.query(MemberActivity)
                .filter_by(guild_id=message.guild.id, user_id=message.author.id)
                .first()
            )
            if activity is None:
                activity = MemberActivity(
                    guild_id=message.guild.id,
                    user_id=message.author.id,
                    last_active=datetime.utcnow(),
                )
                session.add(activity)
            else:
                activity.last_active = datetime.utcnow()
            session.commit()

    @tasks.loop(hours=24, wait_first=True)
    async def check_inactivity(self):
        threshold = datetime.utcnow() - timedelta(days=INACTIVITY_DAYS)

        for guild in self.bot.guilds:
            config = get_or_create_guild_config(guild.id)
            if config.role_inactive is None:
                continue

            inactive_role = guild.get_role(config.role_inactive)
            if inactive_role is None:
                continue

            with SessionLocal() as session:
                inactive_members = (
                    session.query(MemberActivity)
                    .filter(MemberActivity.guild_id == guild.id)
                    .filter(MemberActivity.last_active < threshold)
                    .all()
                )

                for record in inactive_members:
                    member = guild.get_member(record.user_id)
                    if member is None or member.bot:
                        continue

                    if inactive_role not in member.roles:
                        try:
                            await member.add_roles(inactive_role, reason="Inactividad de 90 días")
                        except discord.Forbidden:
                            pass

            for member in guild.members:
                if member.bot:
                    continue
                if inactive_role not in member.roles:
                    continue

                with SessionLocal() as session:
                    activity = (
                        session.query(MemberActivity)
                        .filter_by(guild_id=guild.id, user_id=member.id)
                        .first()
                    )
                    if activity is not None and activity.last_active >= threshold:
                        try:
                            await member.remove_roles(inactive_role, reason="Usuario activo otra vez")
                        except discord.Forbidden:
                            pass

    @check_inactivity.before_loop
    async def before_inactivity_check(self):
        await self.bot.wait_until_ready()

    @commands.command(name="inactividad")
    @commands.has_permissions(administrator=True)
    async def inactivity(self, ctx: commands.Context):
        await ctx.send("Verificando inactividad en segundo plano. Esto puede tardar unos segundos.")
        await self.check_inactivity()
        await ctx.send("Revisión de inactividad completada.")


async def setup(bot):
    await bot.add_cog(Roles(bot))
