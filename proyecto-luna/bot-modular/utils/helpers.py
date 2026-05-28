def format_isk(value: float) -> str:
    """Formatea un número como ISK con separadores y sufijo."""
    if value is None:
        return "0 ISK"
    formatted = f"{value:,.2f}".replace(",", "_").replace("._", ".")
    return f"{formatted} ISK"


def describe_order_count(count: int) -> str:
    """Devuelve una cadena amigable para la cantidad de órdenes de mercado."""
    if count == 0:
        return "sin órdenes"
    if count == 1:
        return "1 orden"
    return f"{count} órdenes"
