"""
Cliente mínimo de Twitch Helix (App Access Token).

Solo guarda en .env: TWITCH_CLIENT_ID + TWITCH_CLIENT_SECRET.
Las cuentas a vigilar viven en SQLite (social_subscriptions), no en el .env.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import aiohttp

from config import TWITCH_CLIENT_ID, TWITCH_CLIENT_SECRET

logger = logging.getLogger(__name__)

HELIX = "https://api.twitch.tv/helix"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"

_token: str | None = None
_token_expires_at: float = 0.0

# Login: letras, números, guión bajo (Twitch)
_LOGIN_RE = re.compile(r"^[a-zA-Z0-9_]{1,25}$")
_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?twitch\.tv/([a-zA-Z0-9_]{1,25})",
    re.IGNORECASE,
)


class TwitchAPIError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def twitch_configured() -> bool:
    return bool(TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET)


def parse_twitch_login(raw: str) -> str | None:
    """Extrae el login desde URL o nick. None si el formato no es válido."""
    text = (raw or "").strip()
    if not text:
        return None
    m = _URL_RE.search(text)
    if m:
        return m.group(1).lower()
    text = text.lstrip("@").strip()
    if _LOGIN_RE.match(text):
        return text.lower()
    return None


async def _ensure_token(session: aiohttp.ClientSession) -> str:
    global _token, _token_expires_at
    if _token and time.time() < _token_expires_at - 60:
        return _token
    if not twitch_configured():
        raise TwitchAPIError(
            "Faltan TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET en el .env. "
            "Créalos en https://dev.twitch.tv/console"
        )
    try:
        async with session.post(
            TOKEN_URL,
            data={
                "client_id": TWITCH_CLIENT_ID,
                "client_secret": TWITCH_CLIENT_SECRET,
                "grant_type": "client_credentials",
            },
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                body = await resp.text()
                raise TwitchAPIError(
                    f"No se pudo obtener token de Twitch (HTTP {resp.status}). {body[:200]}",
                    resp.status,
                )
            data = await resp.json()
    except TwitchAPIError:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        logger.warning("Twitch token: error de red: %s", exc)
        raise TwitchAPIError(f"Error de red al obtener token de Twitch: {exc}") from exc
    _token = data["access_token"]
    _token_expires_at = time.time() + int(data.get("expires_in", 3600))
    return _token


def _headers(token: str) -> dict[str, str]:
    return {
        "Client-ID": TWITCH_CLIENT_ID or "",
        "Authorization": f"Bearer {token}",
    }


async def resolve_user(session: aiohttp.ClientSession, login: str) -> dict[str, Any]:
    """Devuelve {id, login, display_name, profile_image_url} o lanza TwitchAPIError."""
    token = await _ensure_token(session)
    params = [("login", login.lower())]
    try:
        async with session.get(
            f"{HELIX}/users",
            headers=_headers(token),
            params=params,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status == 401:
                global _token
                _token = None
                raise TwitchAPIError("Token de Twitch inválido; se reintentará en el próximo ciclo.", 401)
            if resp.status != 200:
                raise TwitchAPIError(f"Twitch /users respondió {resp.status}.", resp.status)
            payload = await resp.json()
    except TwitchAPIError:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        logger.warning("Twitch /users: error de red: %s", exc)
        raise TwitchAPIError(f"Error de red al resolver usuario de Twitch: {exc}") from exc
    users = payload.get("data") or []
    if not users:
        raise TwitchAPIError(f"No se encontró el usuario de Twitch `{login}`.", 404)
    u = users[0]
    return {
        "id": str(u["id"]),
        "login": u.get("login") or login.lower(),
        "display_name": u.get("display_name") or login,
        "profile_image_url": u.get("profile_image_url"),
    }


async def get_streams_by_user_ids(
    session: aiohttp.ClientSession,
    user_ids: list[str],
) -> list[dict[str, Any]]:
    """
    Consulta streams en vivo en batch (máx. 100 ids por request Helix).
    Cada ítem: user_id, stream_id, title, game_name, thumbnail_url, user_login, user_name.
    """
    if not user_ids:
        return []
    token = await _ensure_token(session)
    results: list[dict[str, Any]] = []
    # Helix permite hasta 100 user_id por petición
    for i in range(0, len(user_ids), 100):
        chunk = user_ids[i : i + 100]
        params = [("user_id", uid) for uid in chunk]
        try:
            async with session.get(
                f"{HELIX}/streams",
                headers=_headers(token),
                params=params,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status == 401:
                    global _token
                    _token = None
                    raise TwitchAPIError("Token de Twitch inválido.", 401)
                if resp.status == 429:
                    raise TwitchAPIError("Rate limit de Twitch (429). Espera al siguiente ciclo.", 429)
                if resp.status != 200:
                    raise TwitchAPIError(f"Twitch /streams respondió {resp.status}.", resp.status)
                payload = await resp.json()
        except TwitchAPIError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logger.warning("Twitch /streams: error de red: %s", exc)
            raise TwitchAPIError(f"Error de red al consultar streams de Twitch: {exc}") from exc
        for s in payload.get("data") or []:
            thumb = (s.get("thumbnail_url") or "").replace("{width}", "640").replace("{height}", "360")
            results.append(
                {
                    "user_id": str(s.get("user_id")),
                    "stream_id": str(s.get("id")),
                    "title": s.get("title") or "Sin título",
                    "game_name": s.get("game_name") or "Desconocido",
                    "thumbnail_url": thumb,
                    "user_login": s.get("user_login") or "",
                    "user_name": s.get("user_name") or "",
                    "viewer_count": s.get("viewer_count") or 0,
                }
            )
    return results
