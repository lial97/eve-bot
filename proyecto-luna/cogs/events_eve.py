import asyncio
from datetime import datetime
import xml.etree.ElementTree as ET

import aiohttp
import discord
from discord.ext import commands, tasks

from database import get_or_create_guild_config

FEED_URLS = [
    "https://www.eveonline.com/news/rss",
    "https://www.eveonline.com/news.rss",
]


class EventsEve(commands.Cog):
    """Cog para notificar noticias y comunicados oficiales de EVE Online."""

    def __init__(self, bot):
        self.bot = bot
        self.seen_links: set[str] = set()

    @commands.Cog.listener()
    async def on_ready(self):
        """Inicia el bucle de eventos cuando el bot está listo."""
        if not self.check_news.is_running():
            self.check_news.start()

    @tasks.loop(hours=6, wait_first=True)
    async def check_news(self):
        """Busca noticias nuevas de EVE Online periódicamente."""
        new_articles = []
        for feed_url in FEED_URLS:
            articles = await self.fetch_feed(feed_url)
            if not articles:
                continue

            for article in articles:
                link = article.get("link")
                if not link or link in self.seen_links:
                    continue
                self.seen_links.add(link)
                new_articles.append(article)

        if not new_articles:
            return

        for guild in self.bot.guilds:
            config = get_or_create_guild_config(guild.id)
            if config.announcements_channel is None:
                continue

            channel = self.bot.get_channel(config.announcements_channel)
            if channel is None:
                continue

            for article in sorted(new_articles, key=lambda item: item.get("published", datetime.utcnow())):
                embed = discord.Embed(
                    title=article.get("title", "Noticia EVE"),
                    description=article.get("description", "No hay descripción disponible."),
                    color=discord.Color.dark_blue(),
                    timestamp=article.get("published", datetime.utcnow()),
                    url=article.get("link"),
                )
                embed.set_footer(text="Noticia oficial de EVE Online")
                await channel.send(embed=embed)

    async def fetch_feed(self, url: str) -> list[dict]:
        """Descarga y parsea un feed RSS/Atom para noticias de EVE Online."""
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, timeout=20) as response:
                    if response.status != 200:
                        return []
                    raw = await response.text()
            except aiohttp.ClientError:
                return []

        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return []

        items = []
        for item in root.findall(".//item"):
            title = item.findtext("title")
            link = item.findtext("link")
            description = item.findtext("description")
            pub_date = item.findtext("pubDate")
            published = None
            if pub_date:
                try:
                    published = datetime.strptime(pub_date, "%a, %d %b %Y %H:%M:%S %z")
                except ValueError:
                    published = datetime.utcnow()

            items.append({
                "title": title or "Noticia EVE",
                "link": link or "",
                "description": description or "",
                "published": published or datetime.utcnow(),
            })

        return items


async def setup(bot):
    await bot.add_cog(EventsEve(bot))
