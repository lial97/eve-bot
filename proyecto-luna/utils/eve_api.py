import aiohttp
import logging
from urllib.parse import quote_plus

from config import BOT_USER_AGENT

logger = logging.getLogger(__name__)

# URL base de la API oficial de EVE Online (ESI = EVE Swagger Interface)
# Documentación completa: https://esi.evetech.net/ui/
# Si CCP cambia la versión de la API, solo hay que actualizar esta constante.
ESI_BASE = "https://esi.evetech.net/latest"

# URL del Websocket de zKillboard para notificaciones en tiempo real.
# NOTA: en la práctica varios clientes de terceros (no solo el nuestro) han reportado
# que Cloudflare bloquea este websocket por "fingerprint" de cliente no-navegador,
# independiente de los headers que se manden. Por eso el cog zkill usa R2Z2 (abajo)
# como mecanismo principal, no este websocket.
ZKILL_WS_URL = "wss://zkillboard.com/websocket/"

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


async def fetch_json(url: str, params: dict | None = None) -> dict | list | None:
    """
    Función genérica para hacer GET a cualquier API y obtener JSON.
    Todas las demás funciones de este archivo la usan internamente.
    Retorna None si la respuesta no es 200 (error, rate limit, etc.).
    timeout=20 evita que el bot se quede colgado esperando una API lenta.
    """
    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params, headers=DEFAULT_HEADERS, timeout=20) as response:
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


async def search_item_type(item_name: str) -> int | None:
    """
    Busca el type_id de un item de EVE por nombre usando el endpoint ESI Search.
    El type_id es el identificador numérico que ESI usa para todo: mercado, naves, módulos.
    datasource="tranquility" especifica el servidor real (no el de pruebas Singularity).
    Retorna el primer resultado o None si no se encuentra el item.
    Lo usa cogs/prices.py para convertir el nombre escrito por el usuario en un type_id.
    """
    url = f"{ESI_BASE}/search/"
    params = {
        "categories": "inventory_type",  # Busca solo entre items del juego
        "datasource": "tranquility",
        "language": "en",
        "search": item_name,
    }
    result = await fetch_json(url, params=params)
    if not result or "inventory_type" not in result:
        return None
    inventory = result["inventory_type"]
    # El endpoint devuelve una lista de IDs ordenada por relevancia; tomamos el primero
    return int(inventory[0]) if inventory else None


async def fetch_market_orders(type_id: int, region_id: int, order_type: str) -> list | None:
    """
    Descarga las órdenes de mercado activas de un item en una región.
    type_id: obtenido con search_item_type()
    region_id: en config.py está EVE_REGION_JITA (10000002 = The Forge)
    order_type: "buy" para órdenes de compra, "sell" para órdenes de venta, "all" para ambas.
    Retorna una lista de órdenes o None si falla la consulta.
    Lo usa cogs/prices.py para mostrar el precio de compra/venta al usuario.
    """
    url = f"{ESI_BASE}/markets/{region_id}/orders/"
    params = {
        "datasource": "tranquility",
        "order_type": order_type,
        "type_id": type_id,
    }
    return await fetch_json(url, params=params)


async def fetch_zkill_recent(corp_id: int, limit: int = 25) -> list | None:
    """
    Obtiene los killmails más recientes de una corporación desde zKillboard.
    corp_id: ID de la corporación en EVE (configurado en config.py como EVE_CORP_ID).
    limit: cuántos killmails traer por consulta (máximo recomendado por zKillboard: 25).
    Ojo: zKillboard tiene rate limit — no llamar más de 1 vez por minuto.
    Lo usa cogs/zkill.py en su tarea de polling programado con APScheduler.
    """
    url = f"https://zkillboard.com/api/kills/corporationID/{corp_id}/limit/{limit}/"
    return await fetch_json(url)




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
