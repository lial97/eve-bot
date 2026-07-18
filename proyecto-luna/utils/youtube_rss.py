"""
YouTube vía RSS (sin API key obligatoria).

Feed: https://www.youtube.com/feeds/videos.xml?channel_id=UC...
Resolución de @handle / URLs scrapeando la página pública del canal.
YOUTUBE_API_KEY es opcional (solo si se quiere resolver por Data API v3).
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from config import BOT_USER_AGENT, YOUTUBE_API_KEY

logger = logging.getLogger(__name__)

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"

_CHANNEL_ID_RE = re.compile(r"^UC[\w-]{22}$")
_CHANNEL_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?youtube\.com/channel/(UC[\w-]{22})",
    re.IGNORECASE,
)
_HANDLE_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?youtube\.com/@([\w.-]+)",
    re.IGNORECASE,
)
_HANDLE_RE = re.compile(r"^@?([\w.-]{3,30})$")
# Preferido: el <link rel="alternate" type="application/rss+xml" … channel_id=UC…>
# que YouTube incluye en la página del canal (mismo que se encuentra a mano con Ctrl+U).
_CHANNEL_ID_RSS_LINK = re.compile(
    r"youtube\.com/feeds/videos\.xml\?channel_id=(UC[\w-]{22})",
    re.IGNORECASE,
)
_CHANNEL_ID_META = re.compile(
    r'<meta[^>]+itemprop=["\']channelId["\'][^>]+content=["\'](UC[\w-]{22})["\']',
    re.IGNORECASE,
)
_CHANNEL_ID_META2 = re.compile(
    r'<meta[^>]+content=["\'](UC[\w-]{22})["\'][^>]+itemprop=["\']channelId["\']',
    re.IGNORECASE,
)
_CHANNEL_ID_IN_HTML = re.compile(
    r'(?:channelId["\']?\s*[:=]\s*["\']|(?:itemprop=["\']channelId["\']\s+content=["\']))(UC[\w-]{22})',
    re.IGNORECASE,
)


class YouTubeAPIError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _headers() -> dict[str, str]:
    return {
        "User-Agent": BOT_USER_AGENT or "LunaBot/1.0",
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    }


def extract_channel_id_literal(raw: str) -> str | None:
    text = (raw or "").strip()
    if _CHANNEL_ID_RE.match(text):
        return text
    m = _CHANNEL_URL_RE.search(text)
    if m:
        return m.group(1)
    # watch?v=... no sirve para canal; /c/ y /user/ requieren scrape
    parsed = urlparse(text if "://" in text else f"https://{text}")
    if "youtube.com" in (parsed.netloc or ""):
        qs = parse_qs(parsed.query)
        if "channel_id" in qs and _CHANNEL_ID_RE.match(qs["channel_id"][0]):
            return qs["channel_id"][0]
    return None


def parse_youtube_handle(raw: str) -> str | None:
    text = (raw or "").strip()
    m = _HANDLE_URL_RE.search(text)
    if m:
        return m.group(1)
    m = _HANDLE_RE.match(text)
    if m and not text.lower().startswith("http") and "youtube.com" not in text.lower():
        # Evitar tratar "UC..." como handle
        if _CHANNEL_ID_RE.match(text):
            return None
        return m.group(1)
    return None


async def _scrape_channel_id(session: aiohttp.ClientSession, url: str) -> str | None:
    """
    Pide la página pública del canal (equivalente a curl) y extrae el channel ID.
    Prioridad: link RSS oficial → meta channelId → atributos channelId en HTML.
    No usa un regex genérico UC… (falsos positivos en páginas de YouTube).
    """
    try:
        async with session.get(
            url,
            headers=_headers(),
            timeout=aiohttp.ClientTimeout(total=20),
            allow_redirects=True,
        ) as resp:
            if resp.status != 200:
                return None
            html = await resp.text()
    except aiohttp.ClientError:
        return None
    for pattern in (
        _CHANNEL_ID_RSS_LINK,
        _CHANNEL_ID_META,
        _CHANNEL_ID_META2,
        _CHANNEL_ID_IN_HTML,
    ):
        m = pattern.search(html)
        if m:
            return m.group(1)
    return None


async def _resolve_via_data_api(session: aiohttp.ClientSession, handle: str) -> str | None:
    if not YOUTUBE_API_KEY:
        return None
    # forHandle requiere el @handle sin @ en v3 reciente
    params = {
        "part": "id",
        "forHandle": handle.lstrip("@"),
        "key": YOUTUBE_API_KEY,
    }
    async with session.get(
        "https://www.googleapis.com/youtube/v3/channels",
        params=params,
        timeout=aiohttp.ClientTimeout(total=15),
    ) as resp:
        if resp.status != 200:
            return None
        data = await resp.json()
    items = data.get("items") or []
    if not items:
        return None
    return items[0].get("id")


async def resolve_channel(session: aiohttp.ClientSession, raw: str) -> dict[str, Any]:
    """
    Acepta channel ID, URL de canal, @handle o URL /@handle /c/ /user/.
    Hace HTTP a la página si hace falta, extrae el ID y verifica el feed RSS.
    Retorna {id, display_name, url, latest_video_ids}.
    """
    text = (raw or "").strip()
    channel_id = extract_channel_id_literal(text)

    if not channel_id:
        handle = parse_youtube_handle(text)
        if handle:
            channel_id = await _resolve_via_data_api(session, handle)
            if not channel_id:
                channel_id = await _scrape_channel_id(
                    session, f"https://www.youtube.com/@{handle}"
                )
        elif "youtube.com" in text.lower() or "youtu.be" in text.lower():
            url = text if text.startswith("http") else f"https://{text}"
            channel_id = await _scrape_channel_id(session, url)

    if not channel_id or not _CHANNEL_ID_RE.match(channel_id):
        raise YouTubeAPIError(
            "No pude resolver ese canal de YouTube. Pega el link completo del canal "
            "(p. ej. https://www.youtube.com/@TuUsuario), el ID (UC…) o un @handle."
        )

    # Verificar que el feed exista de verdad (evita IDs basura / falsos positivos).
    feed_title = await _fetch_feed_title(session, channel_id)
    videos = await fetch_channel_videos(session, channel_id, limit=15)
    if not feed_title and not videos:
        raise YouTubeAPIError(
            "Encontré un posible ID, pero el feed RSS no responde. "
            "Comprueba el link del canal o pega el ID UC… a mano."
        )

    display_name = feed_title or (videos[0].get("channel_title") if videos else None) or channel_id

    return {
        "id": channel_id,
        "display_name": display_name,
        "url": f"https://www.youtube.com/channel/{channel_id}",
        "latest_video_ids": [v["video_id"] for v in videos],
    }


async def _fetch_feed_title(session: aiohttp.ClientSession, channel_id: str) -> str | None:
    url = FEED_URL.format(channel_id=channel_id)
    try:
        async with session.get(url, headers=_headers(), timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status != 200:
                return None
            raw = await resp.text()
    except aiohttp.ClientError:
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    title_el = root.find("atom:title", ATOM_NS)
    return title_el.text.strip() if title_el is not None and title_el.text else None


async def fetch_channel_videos(
    session: aiohttp.ClientSession,
    channel_id: str,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """Lee el RSS del canal. Cada ítem: video_id, title, url, thumbnail, published, channel_title."""
    url = FEED_URL.format(channel_id=channel_id)
    try:
        async with session.get(url, headers=_headers(), timeout=aiohttp.ClientTimeout(total=20)) as resp:
            if resp.status != 200:
                logger.warning("YouTube RSS %s → HTTP %s", channel_id, resp.status)
                return []
            raw = await resp.text()
    except aiohttp.ClientError as exc:
        logger.warning("YouTube RSS error %s: %s", channel_id, exc)
        return []

    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []

    channel_title_el = root.find("atom:title", ATOM_NS)
    channel_title = (
        channel_title_el.text.strip()
        if channel_title_el is not None and channel_title_el.text
        else channel_id
    )

    videos: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        if len(videos) >= limit:
            break
        vid_el = entry.find("yt:videoId", ATOM_NS)
        title_el = entry.find("atom:title", ATOM_NS)
        link_el = entry.find("atom:link", ATOM_NS)
        published_el = entry.find("atom:published", ATOM_NS)
        video_id = vid_el.text.strip() if vid_el is not None and vid_el.text else None
        if not video_id:
            continue
        title = title_el.text.strip() if title_el is not None and title_el.text else "Vídeo"
        link = link_el.get("href") if link_el is not None else f"https://www.youtube.com/watch?v={video_id}"
        published = published_el.text if published_el is not None else None
        videos.append(
            {
                "video_id": video_id,
                "title": title,
                "url": link,
                "thumbnail_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                "published": published,
                "channel_title": channel_title,
                "channel_id": channel_id,
            }
        )
    return videos
