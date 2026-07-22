import asyncio
from datetime import datetime, timezone
import xml.etree.ElementTree as ET

import aiohttp
import discord
from discord.ext import commands, tasks

from database import get_or_create_guild_config, is_module_enabled
from utils.eve_api import get_shared_session

# Dos URLs alternativas del RSS oficial de EVE Online.
# Si la primera falla (HTTP != 200 o error de red), fetch_feed retorna [] y se intenta la siguiente.
# Verificar cuál está activa si las noticias dejan de llegar: https://www.eveonline.com/news
FEED_URLS = [
    "https://www.eveonline.com/news/rss",
    "https://www.eveonline.com/news.rss",
]


class EventsEve(commands.Cog):
    """
    Cog para notificar noticias y comunicados oficiales de EVE Online.
    Descarga los feeds RSS de EVE cada 6 horas y publica artículos nuevos
    en el canal configurado como announcements_channel en GuildConfig (DB).
    self.seen_links evita publicar el mismo artículo dos veces en el mismo ciclo de vida del bot.
    NOTA: seen_links se resetea al reiniciar — los artículos de las últimas 6 horas
    pueden publicarse de nuevo tras un reinicio del bot.
    """

    def __init__(self, bot):
        self.bot = bot
        # Set en memoria con los links ya publicados. No persiste entre reinicios.
        self.seen_links: set[str] = set()

    @commands.Cog.listener()
    async def on_ready(self):
        """
        Inicia el loop de noticias cuando el bot termina de conectarse.
        La verificación is_running() evita que on_ready inicie el loop dos veces
        si el bot se reconecta tras una desconexión temporal.
        """
        if not self.check_news.is_running():
            self.check_news.start()

    @tasks.loop(hours=6)
    async def check_news(self):
        """
        Tarea que corre cada 6 horas para buscar y publicar noticias nuevas.
        La primera ejecución dispara de inmediato al llamar check_news.start() (comportamiento
        normal de discord.py); si se necesita retrasar el primer disparo, hay que hacerlo con
        un @check_news.before_loop que duerma antes de continuar, no con un kwarg del decorador
        (tasks.loop no acepta "wait_first", eso no existe en discord.py y rompía la carga de
        todo el paquete eve_online, incluido zkill).
        Flujo: descarga ambos feeds → filtra por seen_links → publica en todos los servidores.
        Los artículos se ordenan por fecha de publicación (más antiguos primero) para
        que el feed del canal quede en orden cronológico.
        """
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
            if not await asyncio.to_thread(is_module_enabled, guild.id, "eve_online"):
                continue

            config = await asyncio.to_thread(get_or_create_guild_config, guild.id)
            # El canal de anuncios se configura por servidor en GuildConfig.announcements_channel
            if config.announcements_channel is None:
                continue

            channel = self.bot.get_channel(config.announcements_channel)
            if channel is None:
                continue

            # Ordenamos por fecha para publicar en orden cronológico, no en el orden del RSS
            for article in sorted(new_articles, key=lambda item: item.get("published", datetime.now(timezone.utc))):
                embed = discord.Embed(
                    title=article.get("title", "Noticia EVE"),
                    description=article.get("description", "No hay descripción disponible."),
                    color=discord.Color.dark_blue(),
                    timestamp=article.get("published", datetime.now(timezone.utc)),
                    url=article.get("link"),
                )
                embed.set_footer(text="Noticia oficial de EVE Online")
                await channel.send(embed=embed)

    async def fetch_feed(self, url: str) -> list[dict]:
        """
        Descarga y parsea un feed RSS de EVE Online. Retorna lista vacía en cualquier error.
        Usa xml.etree.ElementTree (stdlib) para parsear XML, sin dependencias extra.
        Formato de fecha esperado: "Mon, 01 Jan 2026 12:00:00 +0000" (RFC 2822).
        Si el pubDate tiene un formato distinto, se usa datetime.now(timezone.utc) como
        fallback para no descartar el artículo. Tiene que ser tz-aware igual que el
        resultado real de strptime con %z — mezclar aware y naive en el mismo sorted()
        de arriba lanza TypeError ("can't compare offset-naive and offset-aware
        datetimes") si algún artículo cae en este fallback y otros no.
        timeout=20 segundos evita que el bot se quede colgado si el servidor RSS no responde.
        """
        # Sesión compartida con utils/eve_api.py en vez de abrir una nueva por
        # request — este método corre cada vez que se revisan noticias, no
        # tiene sentido pagar el handshake TLS/DNS de nuevo cada vez.
        session = await get_shared_session()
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
                    # Formato estándar de RSS: "Mon, 01 Jan 2026 12:00:00 +0000"
                    # %z lo hace tz-aware (trae el offset) — el fallback de abajo
                    # tiene que serlo también, ver el docstring de este método.
                    published = datetime.strptime(pub_date, "%a, %d %b %Y %H:%M:%S %z")
                except ValueError:
                    # Si EVE cambia el formato de fecha en el RSS, usamos datetime.now(timezone.utc)
                    # como fallback (tz-aware, igual que el resultado normal de strptime con %z).
                    published = datetime.now(timezone.utc)

            items.append({
                "title": title or "Noticia EVE",
                "link": link or "",
                "description": description or "",
                "published": published or datetime.now(timezone.utc),
            })

        return items


async def setup(bot):
    await bot.add_cog(EventsEve(bot))
