"""
Piezas compartidas entre los clientes de API externas de este proyecto
(utils/kick_api.py, twitch_api.py, riot_api.py, pubg_api.py).

Antes, Kick y Twitch reimplementaban cada uno su propio manejo de token
OAuth2 client-credentials (pedirlo, cachearlo, renovarlo) casi línea por
línea igual; y Riot/PUBG reimplementaban cada uno su propio helper de GET
con traducción de status HTTP a una excepción con mensaje. Este módulo
centraliza esos dos patrones sin perder los mensajes de error específicos
de cada servicio (siguen definidos en cada archivo, no acá).
"""

from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

logger = logging.getLogger(__name__)


class ClientCredentialsToken:
    """
    Maneja un App Access Token OAuth2 client-credentials: lo pide, lo cachea
    en memoria hasta ~60s antes de expirar, y lo renueva solo cuando hace
    falta. Cada servicio (Kick, Twitch) crea su propia instancia — no es un
    singleton global, así que no comparten el token entre sí.
    """

    def __init__(
        self,
        *,
        service_name: str,
        token_url: str,
        client_id: str | None,
        client_secret: str | None,
        error_cls: type[Exception],
        extra_headers: dict[str, str] | None = None,
        not_configured_hint: str = "",
    ):
        self.service_name = service_name
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.error_cls = error_cls
        self.extra_headers = extra_headers or {}
        self.not_configured_hint = not_configured_hint
        self._token: str | None = None
        self._expires_at: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def invalidate(self) -> None:
        """Llamar cuando un request responde 401 — fuerza pedir un token nuevo la próxima vez."""
        self._token = None

    async def ensure_token(self, session: aiohttp.ClientSession) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        if not self.is_configured():
            raise self.error_cls(
                f"Faltan las credenciales de {self.service_name} en el .env. {self.not_configured_hint}".strip()
            )
        try:
            async with session.post(
                self.token_url,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "grant_type": "client_credentials",
                },
                headers=self.extra_headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    raise self.error_cls(
                        f"No se pudo obtener token de {self.service_name} (HTTP {resp.status}). {body[:200]}",
                        resp.status,
                    )
                data = await resp.json()
        except self.error_cls:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logger.warning("%s token: error de red: %s", self.service_name, exc)
            raise self.error_cls(f"Error de red al obtener token de {self.service_name}: {exc}") from exc

        self._token = data["access_token"]
        self._expires_at = time.time() + int(data.get("expires_in", 3600))
        return self._token


async def get_json(
    session: aiohttp.ClientSession,
    url: str,
    *,
    headers: dict[str, str],
    error_cls: type[Exception],
    error_messages: dict[int, str] | None = None,
    default_message_fmt: str = "La API respondió con error {status}.",
    timeout: int = 10,
):
    """
    GET genérico para APIs simples de bearer-token (Riot, PUBG): hace el
    request y, si el status no es 200, lo traduce a error_cls con el mensaje
    específico de error_messages[status] si existe, o uno genérico si no.
    Cada servicio sigue definiendo sus propios mensajes (más útiles y
    específicos que un texto genérico) al llamar esta función.
    """
    async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
        if resp.status != 200:
            message = (error_messages or {}).get(resp.status)
            if message is None:
                message = default_message_fmt.format(status=resp.status)
            raise error_cls(message, resp.status)
        return await resp.json()
