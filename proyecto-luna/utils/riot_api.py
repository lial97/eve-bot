"""
Helper para la API oficial de Riot Games (developer.riotgames.com).
Cubre League of Legends y Teamfight Tactics, que comparten la misma
cuenta de Riot ID (gameName#tagLine) y el mismo flujo de autenticación.

Flujo general para consultar un perfil:
  1. Account-V1  (routing continental: americas/europe/asia)
     riotId "Nombre#TAG" -> puuid
  2. League-V4 / TFT-League-V1  (routing de plataforma: na1/euw1/las1/...)
     puuid -> rango, LP, wins, losses
  3. Match-V5 / TFT-Match-V1  (routing continental)
     puuid -> lista de match ids -> detalle de cada partida -> KDA

No cachea nada: cada consulta pega directo a la API. Si el bot crece mucho,
vale la pena añadir un caché corto (60-120s) para no gastar rate limit.
"""

import logging

import aiohttp

from config import RIOT_API_KEY
from utils.api_common import get_json

logger = logging.getLogger(__name__)

# Plataforma -> routing continental que le corresponde (para Account-V1 y Match-V5)
PLATFORM_TO_CONTINENT = {
    "na1": "americas", "br1": "americas", "la1": "americas", "la2": "americas", "oc1": "americas",
    "euw1": "europe", "eun1": "europe", "tr1": "europe", "ru": "europe",
    "kr": "asia", "jp1": "asia",
}

# Nombres amigables para region -> platform (lo que ve el usuario en el comando)
REGION_CHOICES = {
    "na": "na1",
    "las": "la2",   # LAS = Latinoamérica Sur
    "lan": "la1",   # LAN = Latinoamérica Norte
    "br": "br1",
    "euw": "euw1",
    "eune": "eun1",
    "kr": "kr",
}

TIER_EMOJIS = {
    "IRON": "🔩", "BRONZE": "🟤", "SILVER": "⚪", "GOLD": "🟡",
    "PLATINUM": "🟢", "EMERALD": "💚", "DIAMOND": "🔷",
    "MASTER": "🟣", "GRANDMASTER": "🔴", "CHALLENGER": "🏆",
}


class RiotAPIError(Exception):
    """Error controlado al consultar la API de Riot (404, 401, rate limit, etc.)."""
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _headers():
    if not RIOT_API_KEY:
        raise RiotAPIError("No hay RIOT_API_KEY configurada en el .env.")
    return {"X-Riot-Token": RIOT_API_KEY}


# Mensajes por status HTTP — el helper genérico de traducción status->excepción
# vive en utils/api_common.py (compartido con pubg_api.py), pero cada servicio
# mantiene sus propios mensajes (más específicos y útiles que un texto genérico).
_ERROR_MESSAGES = {
    404: "No se encontró ese jugador. Revisa el nombre y la región.",
    401: (
        "La API key de Riot es inválida o expiró (las keys de desarrollo duran 24h). "
        "Genera una nueva en developer.riotgames.com y actualiza RIOT_API_KEY en el .env."
    ),
    403: (
        "La API key de Riot es inválida o expiró (las keys de desarrollo duran 24h). "
        "Genera una nueva en developer.riotgames.com y actualiza RIOT_API_KEY en el .env."
    ),
    429: "Se alcanzó el límite de peticiones a la API de Riot. Intenta en un minuto.",
}


async def _get(session: aiohttp.ClientSession, url: str):
    return await get_json(
        session, url,
        headers=_headers(),
        error_cls=RiotAPIError,
        error_messages=_ERROR_MESSAGES,
        default_message_fmt="Riot API respondió con error {status}.",
    )


async def get_puuid(riot_id: str, platform: str) -> tuple[str, str, str]:
    """riot_id tipo 'Nombre#TAG'. Devuelve (puuid, gameName, tagLine)."""
    if "#" not in riot_id:
        raise RiotAPIError("El usuario debe tener el formato NombreDeInvocador#TAG (ej: Faker#KR1).")

    game_name, tag_line = riot_id.split("#", 1)
    continent = PLATFORM_TO_CONTINENT.get(platform, "americas")
    url = f"https://{continent}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{game_name}/{tag_line}"

    async with aiohttp.ClientSession() as session:
        data = await _get(session, url)
        return data["puuid"], data["gameName"], data["tagLine"]


async def get_lol_profile(riot_id: str, platform: str) -> dict:
    """
    Devuelve rango, winrate de temporada (SoloQ), KDA/campeón más jugado
    de las últimas partidas de League of Legends.

    El winrate de temporada sale directo de League-V4 (wins/losses ya
    vienen contados por Riot para toda la temporada de esa cola) — no hace
    falta recorrer historial para esto. El campeón más jugado, en cambio,
    solo se puede calcular a partir del detalle de partidas individuales
    (Riot no expone un endpoint de "campeón más jugado" o de temporada por
    campeón), así que se reutilizan las mismas 10 partidas que ya se
    consultaban para el KDA, sin pegarle una vez más a la API.
    """
    puuid, game_name, tag_line = await get_puuid(riot_id, platform)
    continent = PLATFORM_TO_CONTINENT.get(platform, "americas")

    async with aiohttp.ClientSession() as session:
        # Rango (soloqueue/flex) por puuid — incluye wins/losses de la temporada actual
        league_url = f"https://{platform}.api.riotgames.com/lol/league/v4/entries/by-puuid/{puuid}"
        league_data = await _get(session, league_url)

        # Últimas 10 partidas para KDA y campeón más jugado (muestra reciente, no de temporada)
        ids_url = (
            f"https://{continent}.api.riotgames.com/lol/match/v5/matches/by-puuid/"
            f"{puuid}/ids?start=0&count=10"
        )
        match_ids = await _get(session, ids_url)

        kills = deaths = assists = wins = 0
        champion_games: dict[str, int] = {}
        for match_id in match_ids:
            match_url = f"https://{continent}.api.riotgames.com/lol/match/v5/matches/{match_id}"
            match = await _get(session, match_url)
            participant = next(
                (p for p in match["info"]["participants"] if p["puuid"] == puuid), None
            )
            if participant is None:
                continue
            kills += participant["kills"]
            deaths += participant["deaths"]
            assists += participant["assists"]
            if participant["win"]:
                wins += 1
            champion = participant.get("championName")
            if champion:
                champion_games[champion] = champion_games.get(champion, 0) + 1

        games_counted = len(match_ids)
        winrate = round((wins / games_counted) * 100, 1) if games_counted else None
        kda = round((kills + assists) / deaths, 2) if deaths else float(kills + assists)

        top_champion = top_champion_games = None
        if champion_games:
            top_champion, top_champion_games = max(champion_games.items(), key=lambda item: item[1])

        solo_queue = next(
            (e for e in league_data if e.get("queueType") == "RANKED_SOLO_5x5"), None
        )
        season_wins = solo_queue.get("wins", 0) if solo_queue else 0
        season_losses = solo_queue.get("losses", 0) if solo_queue else 0
        season_games = season_wins + season_losses
        season_winrate = round(season_wins / season_games * 100, 1) if season_games else None

        return {
            "riot_id": f"{game_name}#{tag_line}",
            "rank": _format_rank(solo_queue),
            "season_wins": season_wins,
            "season_losses": season_losses,
            "season_winrate": season_winrate,
            "winrate_recent": winrate,
            "kda_recent": kda,
            "kills": kills, "deaths": deaths, "assists": assists,
            "games_counted": games_counted,
            "top_champion": top_champion,
            "top_champion_games": top_champion_games,
        }


async def get_tft_profile(riot_id: str, platform: str) -> dict:
    """Devuelve rango y placements recientes de Teamfight Tactics."""
    puuid, game_name, tag_line = await get_puuid(riot_id, platform)
    continent = PLATFORM_TO_CONTINENT.get(platform, "americas")

    async with aiohttp.ClientSession() as session:
        league_url = f"https://{platform}.api.riotgames.com/tft/league/v1/by-puuid/{puuid}"
        league_data = await _get(session, league_url)

        ids_url = (
            f"https://{continent}.api.riotgames.com/tft/match/v1/matches/by-puuid/"
            f"{puuid}/ids?count=10"
        )
        match_ids = await _get(session, ids_url)

        placements = []
        for match_id in match_ids:
            match_url = f"https://{continent}.api.riotgames.com/tft/match/v1/matches/{match_id}"
            match = await _get(session, match_url)
            participant = next(
                (p for p in match["info"]["participants"] if p["puuid"] == puuid), None
            )
            if participant:
                placements.append(participant["placement"])

        top4_rate = (
            round(sum(1 for p in placements if p <= 4) / len(placements) * 100, 1)
            if placements else None
        )
        avg_placement = round(sum(placements) / len(placements), 2) if placements else None

        ranked = next((e for e in league_data if e.get("queueType") == "RANKED_TFT"), None)

        return {
            "riot_id": f"{game_name}#{tag_line}",
            "rank": _format_rank(ranked),
            "top4_rate": top4_rate,
            "avg_placement": avg_placement,
            "games_counted": len(placements),
        }


def _format_rank(entry: dict | None) -> str:
    if entry is None:
        return "Sin clasificar"
    tier = entry.get("tier", "")
    emoji = TIER_EMOJIS.get(tier, "")
    rank = entry.get("rank", "")
    lp = entry.get("leaguePoints", 0)
    return f"{emoji} {tier.title()} {rank} — {lp} LP".strip()
