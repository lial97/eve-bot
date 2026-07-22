"""
Helper para la API oficial de PUBG (developer.pubg.com).
La API key es gratuita y no expira (a diferencia de la de Riot).

Flujo:
  1. Buscar jugador por nombre -> account_id
  2. Buscar la temporada actual (current season)
  3. Pedir las stats "ranked" del jugador para esa temporada
  4. Sumar KDA / winrate del modo squad (el más jugado normalmente)
"""

import logging

import aiohttp

from config import PUBG_API_KEY
from utils.api_common import get_json

logger = logging.getLogger(__name__)

BASE_URL = "https://api.pubg.com"

# Shards (regiones) más comunes que expone la API de PUBG
SHARD_CHOICES = {
    "steam": "steam",
    "na": "steam",  # PUBG en PC usa el shard "steam" para todas las regiones
    "kakao": "kakao",
    "psn": "psn",
    "xbox": "xbox",
}


class PUBGAPIError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _headers():
    if not PUBG_API_KEY:
        raise PUBGAPIError("No hay PUBG_API_KEY configurada en el .env.")
    return {
        "Authorization": f"Bearer {PUBG_API_KEY}",
        "Accept": "application/vnd.api+json",
    }


# Mensajes por status HTTP — el helper genérico de traducción status->excepción
# vive en utils/api_common.py (compartido con riot_api.py), pero cada servicio
# mantiene sus propios mensajes (más específicos y útiles que un texto genérico).
_ERROR_MESSAGES = {
    404: "No se encontró ese jugador. Revisa el nombre exacto (sensible a mayúsculas).",
    401: "La API key de PUBG es inválida. Revisa PUBG_API_KEY en el .env.",
    403: "La API key de PUBG es inválida. Revisa PUBG_API_KEY en el .env.",
    429: "Se alcanzó el límite de peticiones a la API de PUBG. Intenta más tarde.",
}


async def _get(session: aiohttp.ClientSession, url: str):
    return await get_json(
        session, url,
        headers=_headers(),
        error_cls=PUBGAPIError,
        error_messages=_ERROR_MESSAGES,
        default_message_fmt="PUBG API respondió con error {status}.",
    )


async def get_pubg_profile(player_name: str, shard: str = "steam") -> dict:
    async with aiohttp.ClientSession() as session:
        # 1. Buscar jugador por nombre exacto
        player_url = f"{BASE_URL}/shards/{shard}/players?filter[playerNames]={player_name}"
        player_data = await _get(session, player_url)
        if not player_data.get("data"):
            raise PUBGAPIError("No se encontró ese jugador. Revisa el nombre exacto (sensible a mayúsculas).", 404)
        account_id = player_data["data"][0]["id"]

        # 2. Temporada actual
        seasons_url = f"{BASE_URL}/shards/{shard}/seasons"
        seasons_data = await _get(session, seasons_url)
        current_season = next(
            (s["id"] for s in seasons_data["data"] if s["attributes"].get("isCurrentSeason")), None
        )
        if current_season is None:
            raise PUBGAPIError("No se pudo determinar la temporada actual de PUBG.")

        # 3. Stats de la temporada (incluye ranked por modo: solo/duo/squad, FPP y TPP)
        stats_url = f"{BASE_URL}/shards/{shard}/players/{account_id}/seasons/{current_season}/ranked"
        stats_data = await _get(session, stats_url)

        game_modes = stats_data["data"]["attributes"]["rankedGameModeStats"]

        # Priorizamos squad (el modo más jugado normalmente), si no hay, tomamos el primero con partidas
        preferred_order = ["squad", "squad-fpp", "duo", "duo-fpp", "solo", "solo-fpp"]
        mode_key = next(
            (m for m in preferred_order if game_modes.get(m, {}).get("roundsPlayed", 0) > 0),
            None,
        )

        if mode_key is None:
            return {
                "player_name": player_name,
                "mode": None,
                "rank": "Sin partidas clasificatorias esta temporada",
                "kda": None,
                "winrate": None,
                "rounds_played": 0,
            }

        mode_stats = game_modes[mode_key]
        rounds_played = mode_stats.get("roundsPlayed", 0)
        wins = mode_stats.get("wins", 0)
        kills = mode_stats.get("kills", 0)
        deaths = rounds_played - wins  # PUBG no da "deaths" directo; aproximamos con rondas no ganadas
        assists = mode_stats.get("assists", 0)

        winrate = round((wins / rounds_played) * 100, 1) if rounds_played else None
        kda = round((kills + assists) / deaths, 2) if deaths else float(kills + assists)

        tier = mode_stats.get("currentTier", {})

        return {
            "player_name": player_name,
            "mode": mode_key,
            "rank": f"{tier.get('tier', 'Sin rango')} {tier.get('subTier', '')}".strip(),
            "kda": kda,
            "winrate": winrate,
            "rounds_played": rounds_played,
            "kills": kills,
            "wins": wins,
        }
