import re
from datetime import datetime, timedelta

import discord
from discord.ext import commands

from config import (
    CHANNEL_MOD_LOGS,
    CHANNEL_VERIFICATION,
    NEW_ACCOUNT_DAYS,
    ROLE_NOT_VERIFIED,
    ROLE_NEW_ACCOUNT,
    ROLE_VERIFIED,
)

INVITE_PATTERN = re.compile(r"(discord(?:\.gg|app\.com/invite)|https?://\S+)", re.IGNORECASE)


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _has_verified_role(self, member: discord.Member) -> bool:
        if ROLE_VERIFIED is None:
            return True
        return any(role.id == ROLE_VERIFIED for role in member.roles)

    def _has_pending_role(self, member: discord.Member) -> bool:
        if ROLE_NOT_VERIFIED is None:
            return False
        return any(role.id == ROLE_NOT_VERIFIED for role in member.roles)

    def _is_suspicious_message(self, message: discord.Message) -> bool:
        if message.author.bot:
            return False

        content = message.clean_content.strip()
        if not content:
            return False

        if INVITE_PATTERN.search(content):
            return True

        if len(message.mentions) > 4:
            return True

        if len(content) > 60 and content.count(".") > 8:
            return True

        if message.content.lower().count("http") >= 2:
            return True

        return False

    async def _report(self, message: discord.Message, description: str) -> None:
        channel = self.bot.get_channel(CHANNEL_MOD_LOGS) if CHANNEL_MOD_LOGS else message.channel
        embed = discord.Embed(
            title="Moderación detectada",
            description=description,
            color=discord.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Usuario", value=message.author.mention, inline=True)
        embed.add_field(name="Canal", value=message.channel.mention, inline=True)
        embed.add_field(name="Mensaje", value=message.clean_content[:512] or "(contenido no visible)", inline=False)

        if channel is not None:
            await channel.send(embed=embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if ROLE_NEW_ACCOUNT is None:
            return

        account_age = datetime.utcnow() - member.created_at.replace(tzinfo=None)
        if account_age < timedelta(days=NEW_ACCOUNT_DAYS):
            role = member.guild.get_role(ROLE_NEW_ACCOUNT)
            if role is not None:
                await member.add_roles(role, reason="Cuenta nueva, aplica rol de revisión")

            mod_channel = self.bot.get_channel(CHANNEL_MOD_LOGS)
            if mod_channel is not None:
                await mod_channel.send(
                    f"Cuenta nueva detectada: {member.mention}. Edad de cuenta: {account_age.days} días."
                )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        if ROLE_NOT_VERIFIED is not None and CHANNEL_VERIFICATION is not None:
            if self._has_pending_role(message.author) and not self._has_verified_role(message.author):
                if message.channel.id != CHANNEL_VERIFICATION:
                    try:
                        await message.delete()
                    except discord.Forbidden:
                        pass
                    await message.channel.send(
                        f"{message.author.mention}, espera a ser verificado antes de escribir en otros canales.",
                        delete_after=10,
                    )
                    return

        if self._is_suspicious_message(message):
            try:
                await message.delete()
            except discord.Forbidden:
                pass

            await self._report(message, "Contenido sospechoso o spam detectado")

    @commands.command(name="verify")
    @commands.has_permissions(administrator=True)
    async def verify(self, ctx: commands.Context, member: discord.Member):
        if ROLE_VERIFIED is None:
            await ctx.send("No se ha configurado el rol de verificado.")
            return

        role_verified = ctx.guild.get_role(ROLE_VERIFIED)
        if role_verified is None:
            await ctx.send("El rol de verificado no existe en este servidor.")
            return

        await member.add_roles(role_verified, reason="Usuario verificado por staff")

        if ROLE_NOT_VERIFIED is not None:
            role_pending = ctx.guild.get_role(ROLE_NOT_VERIFIED)
            if role_pending is not None:
                await member.remove_roles(role_pending, reason="Usuario verificado por staff")

        await ctx.send(f"{member.mention} ha sido marcado como verificado.")

    @commands.command(name="unverify")
    @commands.has_permissions(administrator=True)
    async def unverify(self, ctx: commands.Context, member: discord.Member):
        if ROLE_NOT_VERIFIED is None:
            await ctx.send("No se ha configurado el rol de no verificado.")
            return

        role_pending = ctx.guild.get_role(ROLE_NOT_VERIFIED)
        if role_pending is None:
            await ctx.send("El rol de no verificado no existe en este servidor.")
            return

        await member.add_roles(role_pending, reason="Usuario marcado como no verificado")
        if ROLE_VERIFIED is not None:
            role_verified = ctx.guild.get_role(ROLE_VERIFIED)
            if role_verified is not None:
                await member.remove_roles(role_verified, reason="Usuario desverificado")

        await ctx.send(f"{member.mention} ha sido marcado como no verificado.")

    @commands.command(name="warn")
    @commands.has_permissions(kick_members=True)
    async def warn(self, ctx: commands.Context, member: discord.Member, *, reason: str = "Sin razón proporcionada"):
        if CHANNEL_MOD_LOGS is None:
            await ctx.send(f"Advertencia: {member.mention} — {reason}")
            return

        mod_channel = self.bot.get_channel(CHANNEL_MOD_LOGS)
        if mod_channel is None:
            await ctx.send("No se encontró el canal de moderación configurado.")
            return

        embed = discord.Embed(
            title="Advertencia de moderación",
            color=discord.Color.orange(),
            description=reason,
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Usuario", value=member.mention, inline=True)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=True)

        await mod_channel.send(embed=embed)
        await ctx.send(f"Advertencia enviada para {member.mention}.")


async def setup(bot):
    await bot.add_cog(Moderation(bot))
