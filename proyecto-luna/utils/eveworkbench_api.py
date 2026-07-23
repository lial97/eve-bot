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

import aiohttp

from utils.eve_api import get_shared_session, DEFAULT_HEADERS

logger = logging.getLogger(__name__)

EWB_API_BASE = "https://api.eveworkbench.com"
EWB_FIT_PAGE_URL = "https://eveworkbench.com/fitting"  # + /{id o slug}, para el link visible al usuario

# Cota dura de páginas a recorrer en un refresh, aunque NumberOfPages diga más.
# Es un freno de seguridad ante un crecimiento inesperado del catálogo o una
# respuesta corrupta — no debería activarse en condiciones normales (~380
# páginas hoy).
MAX_PAGES = 1000

# Si esta cantidad de páginas SEGUIDAS falla incluso después de reintentar
# cada una, se aborta el crawl entero (algo sistémico está mal — ej. la API
# nos está bloqueando más agresivo de lo habitual — y seguir insistiendo
# página por página solo demora sin ganar nada).
MAX_CONSECUTIVE_PAGE_FAILURES = 5

# Índice en memoria: {ship_id: [ {id, name, slug, character_name, date_added, total_dps}, ... ]}
# Se preserva el orden de más reciente a más antiguo, igual que los entrega la API.
_fit_index: dict[int, list[dict]] = {}
_fit_index_total = 0


def fit_index_size() -> int:
    """Cuántos fits hay indexados en total — 0 si el índice aún no se construyó nunca."""
    return _fit_index_total


async def _fetch_page(session, page: int) -> dict | None:
    """
    Un único intento de traer una página. Devuelve None ante CUALQUIER falla
    (status != 200 o error de red/timeout) — nunca deja escapar una excepción.

    Esto importa especialmente para asyncio.TimeoutError/aiohttp.ClientError:
    probado en vivo contra la API real, pedir páginas seguidas con menos de
    ~2s de separación hace que el servidor directamente NO responda (0 bytes,
    ni siquiera un 429) hasta que el cliente cae en timeout. Sin este
    try/except, esa excepción se propagaba fuera de refresh_fit_index() y
    tumbaba la tarea completa de discord.ext.tasks, que la reintentaba desde
    la página 1 cada ~20-40s indefinidamente — visto en producción: un loop
    de reintentos infinito golpeando la API de EVE Workbench sin parar.
    """
    url = f"{EWB_API_BASE}/v1/fits/public"
    try:
        async with session.get(url, params={"page": page}, headers=DEFAULT_HEADERS, timeout=20) as response:
            if response.status != 200:
                body = await response.text()
                logger.warning(
                    "EVE Workbench /fits/public falló: page=%s status=%s body=%s",
                    page, response.status, body[:200],
                )
                return None
            return await response.json()
    except (asyncio.TimeoutError, aiohttp.ClientError) as e:
        logger.warning(
            "EVE Workbench /fits/public: %s en page=%s (%s)",
            type(e).__name__, page, e,
        )
        return None


async def _fetch_page_with_retry(session, page: int, attempts: int = 3) -> dict | None:
    """
    Reintenta una página con backoff antes de darla por perdida. La API
    real necesita margen entre requests (ver docstring de _fetch_page) —
    2s/5s/10s da ese margen incluso si el request anterior fue rápido
    (ej. la página 1, que suele responder casi al instante — probablemente
    cacheada del lado del servidor — y hace que la 2 se pida casi sin pausa
    si no se espera un mínimo explícito acá).
    """
    backoffs = [2, 5, 10]
    for attempt in range(attempts):
        data = await _fetch_page(session, page)
        if data is not None:
            return data
        if attempt < attempts - 1:
            await asyncio.sleep(backoffs[min(attempt, len(backoffs) - 1)])
    return None


async def refresh_fit_index() -> int:
    """
    Reconstruye el índice completo paginando /v1/fits/public de punta a punta.
    Con ~380 páginas, cada una tardando en la práctica 4-6s en responder más
    ~1.5s de pausa propia, el crawl completo tarda del orden de 30-40 minutos
    en el mejor caso (más si hay páginas que necesitan reintentos) — se llama
    1 vez al día desde cogs/eve_online/fit.py, nunca en el camino caliente de
    un comando, y corre en background sin bloquear nada más (todo es await,
    no hay trabajo síncrono largo).

    Tolerancia a fallos, de más a menos grave:
      - Si falla la página 1 (incluso con reintentos): se aborta y se
        CONSERVA el índice anterior tal cual. Sin la página 1 no sabemos ni
        cuántas páginas hay en total, así que no hay nada que salvar.
      - Si fallan páginas SUELTAS más adelante (incluso con reintentos): se
        las salta y se sigue — se pierden esos ~100 fits puntuales, pero el
        resto del índice sigue siendo útil. Se decidió así tras ver en
        producción que exigir un crawl 100% perfecto de ~380 requests
        seguidos contra esta API en particular casi nunca se cumple.
      - Si fallan MAX_CONSECUTIVE_PAGE_FAILURES páginas SEGUIDAS (incluso
        con reintentos): se aborta el resto del crawl — a esa altura algo
        sistémico está mal (ej. estamos bloqueados más agresivo que de
        costumbre) y seguir insistiendo página por página no vale la pena.
        PERO se guarda como índice lo que ya se logró reunir hasta ese punto
        (si es que se reunió algo) en vez de descartarlo: visto en
        producción que este corte se activa bastante antes de llegar a la
        página 378 (ej. en la página 54), y tirar a la basura las ~50
        páginas que sí funcionaron habría dejado /fit sin ningún resultado
        para siempre en vez de con una cobertura parcial (los fits más
        recientes, que son los más relevantes de todas formas).
    """
    session = await get_shared_session()

    first_page = await _fetch_page_with_retry(session, 1)
    if not first_page:
        logger.warning("No se pudo refrescar el índice de fits (falló la página 1 de /v1/fits/public tras reintentos).")
        return 0

    total_pages = min(first_page.get("NumberOfPages", 1), MAX_PAGES)
    new_index: dict[int, list[dict]] = {}
    seen_ids: set[str] = set()
    skipped_pages = 0
    consecutive_failures = 0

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

    def commit_index(note: str) -> int:
        global _fit_index, _fit_index_total
        _fit_index = new_index
        _fit_index_total = len(seen_ids)
        logger.warning(
            "Índice de fits de EVE Workbench actualizado (%s): %d fits en %d naves distintas.",
            note, _fit_index_total, len(new_index),
        )
        return _fit_index_total

    add_entries(first_page.get("Fits") or [])

    for page in range(2, total_pages + 1):
        # Margen mínimo explícito antes de cada request: la página anterior
        # puede haber respondido casi al instante (ej. si vino de una caché
        # del lado del servidor) y sin este piso, la siguiente saldría casi
        # pegada — justo el patrón que hace que la API deje de responder.
        await asyncio.sleep(1.5)

        data = await _fetch_page_with_retry(session, page)
        if data is None:
            skipped_pages += 1
            consecutive_failures += 1
            logger.warning(
                "Índice de fits: se salta la página %s/%s tras agotar reintentos (%s fallos seguidos).",
                page, total_pages, consecutive_failures,
            )
            if consecutive_failures >= MAX_CONSECUTIVE_PAGE_FAILURES:
                logger.error(
                    "Índice de fits: %s páginas seguidas fallaron en la página %s/%s — se corta acá "
                    "(la API parece estar bloqueándonos más de lo normal).",
                    consecutive_failures, page, total_pages,
                )
                if seen_ids:
                    return commit_index(f"parcial, cortado en la página {page}/{total_pages}")
                logger.warning("No se reunió ningún fit antes del corte — se conserva el índice anterior.")
                return 0
            continue

        consecutive_failures = 0
        add_entries(data.get("Fits") or [])

    note = f"{skipped_pages} página(s) salteada(s)" if skipped_pages else "completo"
    return commit_index(note)


def find_fits_for_ship(ship_id: int, limit: int = 25) -> list[dict]:
    """
    Devuelve hasta `limit` fits indexados para esa nave, más recientes primero.
    limit=25 por defecto porque ese es el máximo de opciones que admite un
    discord.ui.Select (ver FitSelect en cogs/eve_online/fit.py).
    """
    return _fit_index.get(ship_id, [])[:limit]


async def fetch_fit_eft(fit_id: str) -> str | None:
    """
    Trae el EFT (texto plano) de un fit publicado, por su UUID. Al igual que
    _fetch_page, nunca deja escapar una excepción de red/timeout — esto corre
    en el callback del discord.ui.Select (FitSelect en cogs/eve_online/fit.py),
    y una excepción sin capturar ahí deja la interacción de Discord colgada
    en vez de mostrar el mensaje de error controlado que ya maneja el cog.
    """
    session = await get_shared_session()
    url = f"{EWB_API_BASE}/v1/fits/{fit_id}/eft"
    try:
        async with session.get(url, headers=DEFAULT_HEADERS, timeout=20) as response:
            if response.status != 200:
                return None
            data = await response.json()
            if data.get("Error"):
                return None
            return data.get("Eft")
    except (asyncio.TimeoutError, aiohttp.ClientError) as e:
        logger.warning("EVE Workbench /fits/%s/eft: %s (%s)", fit_id, type(e).__name__, e)
        return None
