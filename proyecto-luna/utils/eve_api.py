import asyncio
import aiohttp
import logging
import time
from urllib.parse import quote_plus

from rapidfuzz import fuzz, process

from config import BOT_USER_AGENT

logger = logging.getLogger(__name__)

# URL base de la API oficial de EVE Online (ESI = EVE Swagger Interface)
# Documentación completa: https://esi.evetech.net/ui/
# Si CCP cambia la versión de la API, solo hay que actualizar esta constante.
ESI_BASE = "https://esi.evetech.net/latest"

# API clásica de zKillboard (distinta de R2Z2 de arriba): R2Z2 solo sirve para
# iterar el stream global en vivo (killmail por killmail, sin filtros). Esta
# API clásica sí permite filtrar por sistema/corporación/alianza/etc. — es la
# que usa /zkill sistema para traer el historial reciente de un sistema puntual.
# Doc: https://github.com/zKillboard/zKillboard/wiki/API-(Killmails)
ZKB_API_BASE = "https://zkillboard.com/api"

# R2Z2: mecanismo ACTUAL de zKillboard para iterar killmails casi en tiempo real.
# Reemplaza tanto al websocket como a RedisQ, que zKillboard dio de baja (el repo oficial
# github.com/zKillboard/RedisQ está archivado, y zkillredisq.stream ya no resuelve).
# Documentación: https://github.com/zKillboard/zKillboard/wiki/API-(R2Z2)
# Funciona por secuencia numérica global (no por queueID): se pide sequence.json para
# saber en qué número va la última killmail, y luego se piden los archivos {N}.json
# uno por uno, incrementando. No requiere estado/sesión del lado del servidor.
ZKILL_R2Z2_BASE = "https://r2z2.zkillboard.com/ephemeral"

# Header requerido por zKillboard (y recomendado por ESI) en cada request.
# Sin User-Agent identificable, zKillboard puede responder 403 (bloqueo de Cloudflare).
DEFAULT_HEADERS = {
    "User-Agent": BOT_USER_AGENT,
    "Accept-Encoding": "gzip",
}

# Caché en memoria para evitar consultas repetitivas a ESI
# Estructura: { (entity_id, type): "Name" }
_esi_cache = {}

# Sesión aiohttp compartida y reutilizada entre llamadas (fetch_json, post_json,
# fetch_market_orders) en vez de abrir una nueva por request. Antes cada llamada
# hacía su propio handshake TLS/DNS desde cero — con overhead real en los casos
# de más volumen de este módulo: resolve_type_names itera miles de type_ids en
# chunks de 1000, y send_kill_embed (zkill.py) hace hasta 5 llamadas por killmail.
# Se crea perezosamente (lazy) porque aiohttp.ClientSession necesita un event
# loop corriendo, y este módulo se importa antes de que el bot conecte.
_shared_session: aiohttp.ClientSession | None = None


async def get_shared_session() -> aiohttp.ClientSession:
    global _shared_session
    if _shared_session is None or _shared_session.closed:
        _shared_session = aiohttp.ClientSession()
    return _shared_session

# Estado global del error-limit de ESI (compartido por todas las llamadas de
# este módulo, no por request). ESI manda X-Esi-Error-Limit-Remain/-Reset en
# cada respuesta; si el cupo llega a 0 responde 420 y puede escalar a un
# bloqueo temporal de la IP si se sigue insistiendo. zKillboard no manda estos
# headers — ahí quedan en sus valores por defecto y no afectan nada.
_esi_error_limit_remain = 100
_esi_error_limit_reset_at = 0.0


def _update_esi_error_limit(headers) -> None:
    global _esi_error_limit_remain, _esi_error_limit_reset_at
    remain = headers.get("X-Esi-Error-Limit-Remain")
    reset = headers.get("X-Esi-Error-Limit-Reset")
    if remain is None or reset is None:
        return
    try:
        _esi_error_limit_remain = int(remain)
        _esi_error_limit_reset_at = time.monotonic() + int(reset)
    except ValueError:
        pass


async def _wait_for_esi_error_budget() -> None:
    """Si ESI avisó que el cupo de errores está casi agotado, esperamos a que
    se resetee la ventana antes de mandar más requests — evita escalar hasta
    el 420 (bloqueo temporal de IP). No afecta a zKillboard ni otras APIs."""
    if _esi_error_limit_remain <= 3:
        wait = _esi_error_limit_reset_at - time.monotonic()
        if wait > 0:
            logger.warning(
                "ESI error-limit casi agotado (%d restantes); esperando %.1fs antes de seguir.",
                _esi_error_limit_remain, wait,
            )
            await asyncio.sleep(wait)


async def fetch_json(url: str, params: dict | None = None) -> dict | list | None:
    """
    Función genérica para hacer GET a cualquier API y obtener JSON.
    Todas las demás funciones de este archivo la usan internamente.
    Retorna None si la respuesta no es 200 (error, rate limit, etc.).
    timeout=20 evita que el bot se quede colgado esperando una API lenta.
    """
    if url.startswith(ESI_BASE):
        await _wait_for_esi_error_budget()

    session = await get_shared_session()
    async with session.get(url, params=params, headers=DEFAULT_HEADERS, timeout=20) as response:
        _update_esi_error_limit(response.headers)
        if response.status == 420:
            body = await response.text()
            logger.warning(
                "ESI error-limited (420) — cupo de errores agotado: %s %s response=%s",
                url, params, body[:200],
            )
            return None
        if response.status != 200:
            body = await response.text()
            logger.warning(
                "EVE API request failed: %s %s status=%s response=%s",
                url,
                params,
                response.status,
                body[:200],
            )
            return None
        return await response.json()


async def post_json(url: str, json_body) -> dict | list | None:
    """
    Igual que fetch_json pero para endpoints que requieren POST con body JSON
    (ej. /universe/ids/, que reemplazó al extinto /search/ público de ESI).
    json_body puede ser una lista o un dict según lo que pida el endpoint.
    """
    if url.startswith(ESI_BASE):
        await _wait_for_esi_error_budget()

    session = await get_shared_session()
    async with session.post(url, json=json_body, headers=DEFAULT_HEADERS, timeout=20) as response:
        _update_esi_error_limit(response.headers)
        if response.status == 420:
            body = await response.text()
            logger.warning(
                "ESI error-limited (420) — cupo de errores agotado: %s body=%s response=%s",
                url, json_body, body[:200],
            )
            return None
        if response.status != 200:
            body = await response.text()
            logger.warning(
                "EVE API POST request failed: %s body=%s status=%s response=%s",
                url, json_body, response.status, body[:200],
            )
            return None
        return await response.json()


async def search_item_type(item_name: str) -> int | None:
    """
    Busca el type_id de un item de EVE por nombre.
    El endpoint público /search/ de ESI fue ELIMINADO (ya no existe, 404). El reemplazo
    oficial es /universe/ids/, un POST que resuelve nombres a IDs para varias categorías
    a la vez (personajes, corporaciones, items, sistemas, etc).
    IMPORTANTE: a diferencia del viejo /search/, /universe/ids/ requiere coincidencia
    EXACTA del nombre (sensible a mayúsculas/minúsculas), no busca por substring/parcial.
    "hawk" o "hawk mk2" no van a encontrar "Hawk"; hay que escribir el nombre tal cual
    aparece en el juego.
    El type_id es el identificador numérico que ESI usa para todo: mercado, naves, módulos.
    Lo usa cogs/prices.py para convertir el nombre escrito por el usuario en un type_id.
    """
    url = f"{ESI_BASE}/universe/ids/"
    # IMPORTANTE: ESI exige el body como un ARRAY JSON crudo (ej. ["Hawk"]), NO como
    # {"names": ["Hawk"]} pese a que la documentación/swagger sugiere lo segundo.
    # Es un quirk conocido de ESI, documentado en esi-issues #245 y #268 para el
    # endpoint hermano /universe/names/ (mismo comportamiento).
    result = await post_json(url, [item_name])
    inventory_types = (result or {}).get("inventory_types") or []

    if not inventory_types and item_name != item_name.title():
        # Reintento con Title Case: cubre el caso típico de "hawk" -> "Hawk",
        # ya que /universe/ids/ exige coincidencia exacta (no hace fuzzy match).
        result = await post_json(url, [item_name.title()])
        inventory_types = (result or {}).get("inventory_types") or []

    if not inventory_types:
        return None
    # /universe/ids/ devuelve {"id": ..., "name": ...} por cada match
    return int(inventory_types[0]["id"])


# ----------------------------------------------------------------
#  Reporte de actividad por sistema (para /zkill sistema)
# ----------------------------------------------------------------

async def resolve_system_id(name: str) -> dict | None:
    """
    Resuelve el nombre de un sistema solar de EVE (ej. "Jita", "Uedama",
    un wormhole "J115405") a su system_id vía ESI /universe/ids/.
    Igual que search_item_type: coincidencia exacta únicamente, con
    reintento en Title Case para el caso típico de un usuario escribiendo
    en minúsculas.
    Retorna {"system_id": int, "name": str} o None si no hay match.
    """
    url = f"{ESI_BASE}/universe/ids/"
    result = await post_json(url, [name])
    systems = (result or {}).get("systems") or []

    if not systems and name != name.title():
        result = await post_json(url, [name.title()])
        systems = (result or {}).get("systems") or []

    if not systems:
        return None
    return {"system_id": int(systems[0]["id"]), "name": systems[0]["name"]}


async def fetch_system_kills(system_id: int, limit: int = 10) -> list[dict] | None:
    """
    Trae las killmails más recientes de un sistema desde la API clásica de
    zKillboard. Cada entrada solo trae killmail_id + zkb (valor, hash, si es
    NPC/solo/awox) — SIN datos de víctima/atacantes/hora, que hay que resolver
    aparte vía ESI con fetch_killmail_esi. Retorna como mucho `limit` items,
    o None si la consulta falló (para distinguir de "sin actividad").
    """
    url = f"{ZKB_API_BASE}/kills/systemID/{system_id}/"
    result = await fetch_json(url)
    if result is None:
        return None
    return result[:limit]


async def fetch_killmail_esi(killmail_id: int, kill_hash: str) -> dict | None:
    """
    Trae el detalle completo (víctima, atacantes, nave, hora) de una killmail
    puntual vía ESI, a partir del killmail_id + hash que entrega zKillboard
    (zKillboard no expone esos datos directamente, solo el resumen zkb).
    """
    url = f"{ESI_BASE}/killmails/{killmail_id}/{kill_hash}/"
    return await fetch_json(url)


# ----------------------------------------------------------------
#  Hubs de mercado (para el parámetro `sistema` de /precio)
# ----------------------------------------------------------------
# IDs estables de EVE Online (no cambian): los 5 hubs comerciales grandes.
# ESI solo permite consultar órdenes por REGIÓN, no por sistema — por eso
# cada hub trae su region_id (para pedir las órdenes) y su system_id (para
# filtrar del lado del bot, ya que cada orden de ESI trae system_id).
EVE_HUBS: dict[str, dict] = {
    "jita":    {"label": "Jita",    "system_id": 30000142, "region_id": 10000002},  # The Forge
    "amarr":   {"label": "Amarr",   "system_id": 30002187, "region_id": 10000043},  # Domain
    "dodixie": {"label": "Dodixie", "system_id": 30002659, "region_id": 10000032},  # Sinq Laison
    "rens":    {"label": "Rens",    "system_id": 30002510, "region_id": 10000030},  # Heimatar
    "hek":     {"label": "Hek",     "system_id": 30002053, "region_id": 10000042},  # Metropolis
}


# ----------------------------------------------------------------
#  Índice local de items comerciables (para fuzzy match tipo "¿quisiste decir?")
# ----------------------------------------------------------------
# ESI no tiene búsqueda flexible: /universe/ids/ exige coincidencia exacta.
# Por eso mantenemos nuestro propio índice {type_id: nombre}, refrescado
# periódicamente (ver cogs/eve_online/prices.py, tarea @tasks.loop(hours=24)),
# y hacemos el fuzzy match nosotros mismos con rapidfuzz sobre ese índice.
_market_item_index: dict[int, str] = {}


def market_item_index_size() -> int:
    """Cuántos items hay cargados en el índice — 0 si aún no se refrescó nunca."""
    return len(_market_item_index)


async def fetch_market_type_ids() -> list[int] | None:
    """
    Trae todos los type_id que tienen mercado activo en EVE (unos pocos miles,
    no todo el juego). Es la fuente del índice local de items: solo nos interesan
    los que realmente se pueden comprar/vender, no blueprints, skins, etc.
    """
    result = await fetch_json(f"{ESI_BASE}/markets/prices/")
    if not result:
        return None
    return [entry["type_id"] for entry in result if "type_id" in entry]


async def resolve_type_names(type_ids: list[int]) -> dict[int, str]:
    """
    Resuelve una lista de type_id a sus nombres vía /universe/names/, en lotes
    de 1000 (límite de ESI por request). Una pequeña pausa entre lotes evita
    saturar la API cuando el índice completo son varios miles de IDs.
    """
    names: dict[int, str] = {}
    chunk_size = 1000
    for i in range(0, len(type_ids), chunk_size):
        chunk = type_ids[i:i + chunk_size]
        result = await post_json(f"{ESI_BASE}/universe/names/", chunk)
        for entry in result or []:
            if entry.get("category") == "inventory_type":
                names[entry["id"]] = entry["name"]
        if i + chunk_size < len(type_ids):
            await asyncio.sleep(0.2)
    return names


async def refresh_market_item_index() -> int:
    """
    Reconstruye el índice local de items comerciables desde cero.
    Retorna cuántos items quedaron indexados (0 si falló la descarga de IDs;
    el índice anterior se conserva en ese caso, para no dejar /precio sin
    fuzzy match por una falla temporal de ESI).
    Se llama 1 vez al día desde cogs/eve_online/prices.py.
    """
    type_ids = await fetch_market_type_ids()
    if not type_ids:
        logger.warning("No se pudo refrescar el índice de items de mercado (ESI sin datos).")
        return 0

    names = await resolve_type_names(type_ids)
    if not names:
        logger.warning("No se pudieron resolver nombres para el índice de items de mercado.")
        return 0

    _market_item_index.clear()
    _market_item_index.update(names)
    logger.info("Índice de items de mercado actualizado: %d items.", len(_market_item_index))
    return len(_market_item_index)


def find_item_match(query: str) -> dict | None:
    """
    Busca `query` en el índice local de items comerciables.
    Retorna {"type_id": int, "name": str, "exact": bool, "score": float} o None
    si no hay ningún candidato razonable (o si el índice todavía está vacío).

    Flujo:
      1. Coincidencia exacta (insensible a mayúsculas) — no hace falta fuzzy.
      2. Si no hay exacta, fuzzy match contra todos los nombres del índice.
         score >= 70 se considera un candidato válido para el "¿quisiste
         decir?"; por debajo de eso se descarta como demasiado incierto.
    Nota: no es async porque no hace ninguna llamada de red — todo corre
    contra el índice ya cargado en memoria.
    """
    if not _market_item_index:
        return None

    query_norm = query.strip()
    if not query_norm:
        return None

    for type_id, name in _market_item_index.items():
        if name.lower() == query_norm.lower():
            return {"type_id": type_id, "name": name, "exact": True, "score": 100.0}

    # fuzz.ratio (similitud de cadena completa) en vez de WRatio: WRatio pondera
    # coincidencias parciales/substring, lo que con nombres cortos de items da
    # falsos positivos raros — probado en vivo: "pionner" matcheaba mejor con
    # "Executioner" que con "Pioneer" por WRatio, porque "pionner" es substring
    # parcial de "Executioner" según su heurística. fuzz.ratio compara la
    # palabra completa y no tiene ese problema.
    match = process.extractOne(query_norm, _market_item_index, scorer=fuzz.ratio)
    if match is None:
        return None

    name, score, type_id = match
    if score < 70:
        return None
    return {"type_id": type_id, "name": name, "exact": False, "score": float(score)}


async def fetch_market_orders(type_id: int, region_id: int, order_type: str) -> list | None:
    """
    Descarga las órdenes de mercado activas de un item en una región.
    type_id: obtenido con find_item_match() o search_item_type()
    region_id: el de alguno de los hubs en EVE_HUBS (10000002 = The Forge/Jita, por defecto)
    order_type: "buy" para órdenes de compra, "sell" para órdenes de venta, "all" para ambas.
    Retorna una lista de órdenes o None si falla la consulta.
    Lo usa cogs/prices.py para mostrar el precio de compra/venta al usuario.

    ESI pagina esta respuesta a 1000 órdenes por página (header X-Pages en la
    página 1). Un item líquido en Jita puede tener varios miles de órdenes
    activas — sin paginar, solo se ve una fracción y el "mejor precio"
    mostrado puede ser incorrecto sin que haya ningún error visible. Se pide
    la página 1, se lee X-Pages, y si hay más se piden todas en paralelo.
    """
    url = f"{ESI_BASE}/markets/{region_id}/orders/"
    base_params = {
        "datasource": "tranquility",
        "order_type": order_type,
        "type_id": type_id,
    }

    session = await get_shared_session()

    async def get_page(page: int) -> tuple[list | None, int]:
        await _wait_for_esi_error_budget()
        params = {**base_params, "page": page}
        async with session.get(url, params=params, headers=DEFAULT_HEADERS, timeout=20) as response:
            _update_esi_error_limit(response.headers)
            if response.status != 200:
                body = await response.text()
                logger.warning(
                    "EVE API request failed: %s %s status=%s response=%s",
                    url, params, response.status, body[:200],
                )
                return None, 1
            data = await response.json()
            total_pages = int(response.headers.get("X-Pages", "1"))
            return data, total_pages

    first_page, total_pages = await get_page(1)
    if first_page is None:
        return None
    if total_pages <= 1:
        return first_page

    orders = list(first_page)
    rest = await asyncio.gather(*(get_page(page) for page in range(2, total_pages + 1)))
    for page_data, _ in rest:
        if page_data:
            orders.extend(page_data)
    return orders


async def get_esi_name(entity_id: int, entity_type: str) -> str:
    """
    Obtiene el nombre de un personaje, corporación, alianza, sistema o tipo desde ESI.
    entity_type puede ser: 'characters', 'corporations', 'alliances', 'systems', 'types'.
    Utiliza caché en memoria para optimizar.
    """
    cache_key = (entity_id, entity_type)
    if cache_key in _esi_cache:
        return _esi_cache[cache_key]

    # Mapeo de tipos a endpoints de ESI
    endpoints = {
        "character": f"characters/{entity_id}",
        "corporation": f"corporations/{entity_id}",
        "alliance": f"alliances/{entity_id}",
        "system": f"universe/systems/{entity_id}",
        "type": f"universe/types/{entity_id}",
    }

    endpoint = endpoints.get(entity_type)
    if not endpoint:
        return "Desconocido"

    url = f"{ESI_BASE}/{endpoint}/"
    data = await fetch_json(url)

    if data:
        name = data.get("name") or data.get("character_name") or "Desconocido"
        _esi_cache[cache_key] = name
        return name

    return "Desconocido"


def build_item_search_query(item_name: str) -> str:
    """
    Escapa el nombre del item para usarlo de forma segura en una URL.
    Ejemplo: "Caldari Navy Raven" → "Caldari+Navy+Raven"
    Usar siempre que se construya una URL con input del usuario para evitar errores.
    """
    return quote_plus(item_name)