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
    El reemplazo de comas por _ y de punto evita conflictos con el separador decimal.
    Lo usan cogs/prices.py y cogs/prestige.py para mostrar valores de mercado y multas.
    """
    if value is None:
        return "0 ISK"
    # f"{value:,.2f}" usa coma como separador de miles y dos decimales
    # Luego intercambiamos: _ para miles, punto para decimales, y borramos el _
    formatted = f"{value:,.2f}".replace(",", "_").replace("._", ".")
    return f"{formatted} ISK"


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
