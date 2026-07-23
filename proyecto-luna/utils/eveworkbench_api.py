"""
Helper para la API pública de EVE Workbench (https://api.eveworkbench.com),
usada por /fit para buscar fits publicados por nave.

Reemplaza al viejo asesor de fits basado en IA (Claude/Anthropic): sin
presupuesto de tokens de IA para esto, y esto da fits REALES publicados por
jugadores en vez de una sugerencia generada.

La doc "oficial" en devblog.eveworkbench.com está desactualizada (2022) y ya
no coincide con la API real — el spec vigente se confirmó en vivo contra
https://api.eveworkbench.com/swagger/v1/swagger.json. Hallazgos relevantes:

  - GET /v1/fits/public?page=N  : lista paginada (100/página) de TODOS los
    fits publicados, sin autenticación. NO admite filtrar por nave — solo
    pagina. No hay endpoint de búsqueda por nave en la API.
  - GET /v1/fits/{fitId}        : detalle completo de un fit publicado, sin
    autenticación.
  - GET /v1/fits/{fitId}/eft    : el fit en formato EFT (texto plano estándar,
    el que reconoce pyfa/el cliente de EVE), sin autenticación.

La API key de EVE Workbench (Basic clientid:apikey según la doc vieja, o
X-API-KEY según el spec real) solo hace falta para leer fits PRIVADOS de un
personaje autenticado — nada de lo que usa este módulo la necesita.

Como no hay búsqueda por nave, se mantiene un índice local en memoria
(ship_id -> lista de fits), armado paginando la lista pública completa
(~37 mil fits / ~380 páginas al momento de escribir esto) y refrescado
periódicamente en background (ver cogs/eve_online/fit.py, @tasks.loop).
Los ship_id de EVE Workbench son los mismos type_id de ESI (confirmado en
vivo: "Malediction" resuelve a 11186 en ambos lados), así que la resolución
de nombre de nave reutiliza utils.eve_api.search_item_type — no hace falta
un resolver nuevo.
"""

import asyncio
import logging

from utils.eve_api import get_shared_session, DEFAULT_HEADERS

logger = logging.getLogger(__name__)

EWB_API_BASE = "https://api.eveworkbench.com"
EWB_FIT_PAGE_URL = "https://eveworkbench.com/fitting"  # + /{id o slug}, para el link visible al usuario

# Índice en memoria: {ship_id: [ {id, name, slug, character_name, date_added, total_dps}, ... ]}
# Se preserva el orden de más reciente a más antiguo, igual que los entrega la API.
_fit_index: dict[int, list[dict]] = {}
_fit_index_total = 0


def fit_index_size() -> int:
    """Cuántos fits hay indexados en total — 0 si el índice aún no se construyó nunca."""
    return _fit_index_total


async def _fetch_page(session, page: int) -> dict | None:
    url = f"{EWB_API_BASE}/v1/fits/public"
    async with session.get(url, params={"page": page}, headers=DEFAULT_HEADERS, timeout=20) as response:
        if response.status != 200:
            body = await response.text()
            logger.warning(
                "EVE Workbench /fits/public falló: page=%s status=%s body=%s",
                page, response.status, body[:200],
            )
            return None
        return await response.json()


async def refresh_fit_index() -> int:
    """
    Reconstruye el índice completo paginando /v1/fits/public de punta a punta.
    Con ~380 páginas y una pausa de 0.25s entre cada una, tarda 1-2 minutos —
    se llama 1 vez al día desde cogs/eve_online/fit.py, nunca en el camino
    caliente de un comando.

    Si falla a mitad de camino, se aborta y se CONSERVA el índice anterior
    completo en vez de reemplazarlo por uno parcial (mismo criterio que
    refresh_market_item_index en eve_api.py): un índice viejo pero completo
    es más útil para /fit que uno nuevo pero con solo la mitad de las naves.
    """
    global _fit_index, _fit_index_total

    session = await get_shared_session()

    first_page = await _fetch_page(session, 1)
    if not first_page:
        logger.warning("No se pudo refrescar el índice de fits (falló la página 1 de /v1/fits/public).")
        return 0

    total_pages = first_page.get("NumberOfPages", 1)
    new_index: dict[int, list[dict]] = {}
    seen_ids: set[str] = set()

    def add_entries(entries: list[dict]) -> None:
        for entry in entries:
            fit_id = entry.get("Id")
            ship_id = entry.get("ShipId")
            if not fit_id or ship_id is None or fit_id in seen_ids:
                continue
            seen_ids.add(fit_id)
            new_index.setdefault(ship_id, []).append({
                "id": fit_id,
                "name": entry.get("Name") or "(sin nombre)",
                "slug": entry.get("Slug"),
                "character_name": entry.get("CharacterName") or "Anónimo",
                "date_added": entry.get("DateAdded"),
                "total_dps": entry.get("TotalDps") or 0.0,
            })

    add_entries(first_page.get("Fits") or [])

    for page in range(2, total_pages + 1):
        data = await _fetch_page(session, page)
        if data is None:
            logger.warning(
                "Índice de fits: falló la página %s/%s — se aborta el refresh y se conserva el índice anterior.",
                page, total_pages,
            )
            return 0
        add_entries(data.get("Fits") or [])
        # La API cachea esta lista 600s de su lado; no hace falta pedirla más
        # rápido que eso, y una pausa entre páginas es más respetuoso con un
        # crawl de ~380 requests seguidos.
        await asyncio.sleep(0.25)

    _fit_index = new_index
    _fit_index_total = len(seen_ids)
    logger.info(
        "Índice de fits de EVE Workbench actualizado: %d fits en %d naves distintas.",
        _fit_index_total, len(new_index),
    )
    return _fit_index_total


def find_fits_for_ship(ship_id: int, limit: int = 25) -> list[dict]:
    """
    Devuelve hasta `limit` fits indexados para esa nave, más recientes primero.
    limit=25 por defecto porque ese es el máximo de opciones que admite un
    discord.ui.Select (ver FitSelect en cogs/eve_online/fit.py).
    """
    return _fit_index.get(ship_id, [])[:limit]


async def fetch_fit_eft(fit_id: str) -> str | None:
    """Trae el EFT (texto plano) de un fit publicado, por su UUID."""
    session = await get_shared_session()
    url = f"{EWB_API_BASE}/v1/fits/{fit_id}/eft"
    async with session.get(url, headers=DEFAULT_HEADERS, timeout=20) as response:
        if response.status != 200:
            return None
        data = await response.json()
        if data.get("Error"):
            return None
        return data.get("Eft")
