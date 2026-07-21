# ----------------------------------------------------------------
#  UTILIDADES GENERALES — helpers.py
#  Funciones de formato reutilizables por cualquier cog.
#  No importar discord ni SQLAlchemy aquí; este archivo debe
#  mantenerse sin dependencias externas para ser fácil de testear.
# ----------------------------------------------------------------


def format_isk(value: float) -> str:
    """
    Convierte un número a formato ISK legible para mostrar en Discord.
    Ejemplo: 1500000.5 → "1,500,000.50 ISK"
    Lo usan cogs/prices.py y cogs/prestige.py para mostrar valores de mercado y multas.
    """
    if value is None:
        return "0 ISK"
    # f"{value:,.2f}" ya da directamente coma como separador de miles y punto decimal
    formatted = f"{value:,.2f}"
    return f"{formatted} ISK"


def safe_role_mention(guild_id: int, role_id: int) -> str:
    """
    Construye una mención de rol evitando el "@@everyone" que muestra Discord.
    El rol @everyone tiene su `name` guardado literalmente como "@everyone" en la
    API de Discord; el cliente renderiza <@&id> como "@" + role.name, así que para
    ese rol en particular el resultado sale doblado. Usar el texto plano "@everyone"
    evita el problema. Cualquier otro rol usa la sintaxis normal <@&id>.
    """
    if role_id == guild_id:
        return "@everyone"
    return f"<@&{role_id}>"


def describe_order_count(count: int) -> str:
    """
    Devuelve un texto legible para la cantidad de órdenes de mercado.
    Maneja el caso singular/plural y el caso sin órdenes.
    Lo usa cogs/prices.py al mostrar cuántas órdenes de compra/venta hay disponibles.
    """
    if count == 0:
        return "sin órdenes"
    if count == 1:
        return "1 orden"
    return f"{count} órdenes"