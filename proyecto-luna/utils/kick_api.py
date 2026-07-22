"""
Cliente mínimo de Kick Public API (App Access Token).

Solo guarda en .env: KICK_CLIENT_ID + KICK_CLIENT_SECRET
(https://kick.com/settings/developer). Las cuentas a vigilar van en SQLite.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import aiohttp

from config import KICK_CLIENT_ID, KICK_CLIENT_SECRET
from utils.api_common import ClientCredentialsToken

logger = logging.getLogger(__name__)

API = "https://api.kick.com/public/v1"
TOKEN_URL = "https://id.kick.com/oauth/token"

_SLUG_RE = re.compile(r"^[a-zA-Z0-9_-]{1,25}$")
_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?kick\.com/([a-zA-Z0-9_-]{1,25})",
    re.IGNORECASE,
)


class KickAPIError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


# Manejo de token OAuth client-credentials compartido con twitch_api.py (ver
# utils/api_common.py) — antes cada archivo reimplementaba el mismo patrón
# (pedir, cachear, renovar) casi línea por línea.
_token_manager = ClientCredentialsToken(
    service_name="Kick",
    token_url=TOKEN_URL,
    client_id=KICK_CLIENT_ID,
    client_secret=KICK_CLIENT_SECRET,
    error_cls=KickAPIError,
    extra_headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    not_configured_hint="Créalos en https://kick.com/settings/developer",
)


def kick_configured() -> bool:
    return _token_manager.is_configured()


def parse_kick_slug(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    m = _URL_RE.search(text)
    if m:
        return m.group(1).lower()
    text = text.lstrip("@").strip()
    if _SLUG_RE.match(text):
        return text.lower()
    return None


async def _ensure_token(session: aiohttp.ClientSession) -> str:
    return await _token_manager.ensure_token(session)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


async def resolve_channel(session: aiohttp.ClientSession, slug: str) -> dict[str, Any]:
    """
    Resuelve slug → broadcaster_user_id.
    Retorna {id, slug, display_name, is_live, stream_start, thumbnail, title}.
    """
    token = await _ensure_token(session)
    try:
        async with session.get(
            f"{API}/channels",
            headers=_headers(token),
            params=[("slug", slug.lower())],
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status == 401:
                _token_manager.invalidate()
                raise KickAPIError("Token de Kick inválido.", 401)
            if resp.status != 200:
                raise KickAPIError(f"Kick /channels respondió {resp.status}.", resp.status)
            payload = await resp.json()
    except KickAPIError:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        logger.warning("Kick /channels: error de red: %s", exc)
        raise KickAPIError(f"Error de red al resolver canal de Kick: {exc}") from exc
    channels = payload.get("data") or []
    if not channels:
        raise KickAPIError(f"No se encontró el canal de Kick `{slug}`.", 404)
    ch = channels[0]
    stream = ch.get("stream") or {}
    return {
        "id": str(ch.get("broadcaster_user_id")),
        "slug": ch.get("slug") or slug.lower(),
        "display_name": ch.get("slug") or slug,
        "is_live": bool(stream.get("is_live")),
        "stream_start": stream.get("start_time"),
        "thumbnail": stream.get("thumbnail"),
        "title": ch.get("stream_title") or "En vivo",
        "viewer_count": stream.get("viewer_count") or 0,
        "category": (ch.get("category") or {}).get("name"),
    }


async def get_livestreams_by_user_ids(
    session: aiohttp.ClientSession,
    user_ids: list[str],
) -> list[dict[str, Any]]:
    """
    Streams en vivo para una lista de broadcaster_user_id.
    Usa /users/livestreams (hasta 100 ids). Fallback: /channels?broadcaster_user_id=.
    """
    if not user_ids:
        return []
    token = await _ensure_token(session)
    results: list[dict[str, Any]] = []

    for i in range(0, len(user_ids), 100):
        chunk = user_ids[i : i + 100]
        params = [("user_id", int(uid)) for uid in chunk]
        try:
            async with session.get(
                f"{API}/users/livestreams",
                headers=_headers(token),
                params=params,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status == 401:
                    _token_manager.invalidate()
                    raise KickAPIError("Token de Kick inválido.", 401)
                if resp.status == 404:
                    # Endpoint no disponible en algunas apps: fallback abajo
                    raise KickAPIError("users/livestreams no disponible", 404)
                if resp.status != 200:
                    text = await resp.text()
                    logger.warning("Kick users/livestreams %s: %s", resp.status, text[:200])
                    raise KickAPIError(f"Kick livestreams {resp.status}", resp.status)
                payload = await resp.json()
            for item in payload.get("data") or []:
                bu = item.get("broadcaster_user") or {}
                ch = item.get("channel") or {}
                cat = item.get("category") or {}
                stream_id = str(item.get("id") or "")
                uid = str(bu.get("id") or "")
                slug = ch.get("slug") or bu.get("username") or ""
                if not uid or not stream_id:
                    continue
                results.append(
                    {
                        "user_id": uid,
                        "stream_id": stream_id,
                        "slug": slug,
                        "display_name": bu.get("username") or slug,
                        "title": item.get("title") or "En vivo",
                        "category": cat.get("name"),
                        "thumbnail_url": item.get("thumbnail"),
                        "viewer_count": item.get("viewer_count") or 0,
                    }
                )
            continue
        except KickAPIError as exc:
            if exc.status not in (404, None):
                # Si falla el batch moderno, intentar channels
                pass
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logger.warning("Kick users/livestreams: error de red: %s", exc)
            # Seguir con fallback /channels

        # Fallback: /channels con broadcaster_user_id (incluye stream.is_live)
        for j in range(0, len(chunk), 50):
            sub = chunk[j : j + 50]
            params_ch = [("broadcaster_user_id", int(uid)) for uid in sub]
            try:
                async with session.get(
                    f"{API}/channels",
                    headers=_headers(token),
                    params=params_ch,
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as resp:
                    if resp.status != 200:
                        logger.warning("Kick /channels batch falló: %s", resp.status)
                        continue
                    payload = await resp.json()
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.warning("Kick /channels batch: error de red: %s", exc)
                continue
            for ch in payload.get("data") or []:
                stream = ch.get("stream") or {}
                if not stream.get("is_live"):
                    continue
                uid = str(ch.get("broadcaster_user_id"))
                start = stream.get("start_time") or ""
                stream_id = f"{uid}:{start}" if start else uid
                results.append(
                    {
                        "user_id": uid,
                        "stream_id": stream_id,
                        "slug": ch.get("slug") or "",
                        "display_name": ch.get("slug") or uid,
                        "title": ch.get("stream_title") or "En vivo",
                        "category": (ch.get("category") or {}).get("name"),
                        "thumbnail_url": stream.get("thumbnail"),
                        "viewer_count": stream.get("viewer_count") or 0,
                    }
                )
    return results
