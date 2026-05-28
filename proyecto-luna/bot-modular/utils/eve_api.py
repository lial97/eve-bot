import aiohttp
from urllib.parse import quote_plus

ESI_BASE = "https://esi.evetech.net/latest"
ZKILL_BASE = "https://zkillboard.com/api"


async def fetch_json(url: str, params: dict | None = None) -> dict | list | None:
    """Realiza una petición HTTP GET y devuelve la respuesta JSON."""
    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params, timeout=20) as response:
            if response.status != 200:
                return None
            return await response.json()


async def search_item_type(item_name: str) -> int | None:
    """Busca un tipo de item por nombre utilizando ESI Search."""
    url = f"{ESI_BASE}/search/"
    params = {
        "categories": "inventory_type",
        "datasource": "tranquility",
        "language": "en",
        "search": item_name,
    }
    result = await fetch_json(url, params=params)
    if not result or "inventory_type" not in result:
        return None
    inventory = result["inventory_type"]
    return int(inventory[0]) if inventory else None


async def fetch_market_orders(type_id: int, region_id: int, order_type: str) -> list | None:
    """Obtiene las órdenes de mercado para un item en una región determinada."""
    url = f"{ESI_BASE}/markets/{region_id}/orders/"
    params = {
        "datasource": "tranquility",
        "order_type": order_type,
        "type_id": type_id,
    }
    return await fetch_json(url, params=params)


async def fetch_zkill_recent(corp_id: int, limit: int = 25) -> list | None:
    """Obtiene los killmails recientes de una corporación desde zKillboard."""
    url = f"{ZKILL_BASE}/kills/corporationID/{corp_id}/limit/{limit}/"
    return await fetch_json(url)


def build_item_search_query(item_name: str) -> str:
    """Escapa un nombre de item a una cadena segura para URLs."""
    return quote_plus(item_name)
