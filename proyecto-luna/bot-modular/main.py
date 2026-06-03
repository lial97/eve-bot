import discord
from discord.ext import commands
import asyncio
import logging
from config import DISCORD_TOKEN

logging.basicConfig(level=logging.INFO)

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

async def main():
    async with bot:
        await bot.load_extension("cogs.welcome")
        await bot.start(DISCORD_TOKEN)

asyncio.run(main())
