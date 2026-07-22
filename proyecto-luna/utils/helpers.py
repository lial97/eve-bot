# ----------------------------------------------------------------
#  UTILIDADES GENERALES — helpers.py
#  Funciones de formato reutilizables por cualquier cog.
#  No importar discord ni SQLAlchemy aquí; este archivo debe
#  mantenerse sin dependencias externas para ser fácil de testear.
# ----------------------------------------------------------------


def format_isk(value: float) -> str:
    """
    Convierte un número a formato ISK legible para mostrar en Discord,
    abreviando cantidades grandes (frecuentes en precios de mercado y kills
    de zKill, donde los valores en ISK crudos son difíciles de leer):
      - < 1.000.000            → "1,500.50 ISK" (sin abreviar)
      - >= 1.000.000 (millón)  → "1.50M ISK"
      - >= 1.000.000.000 (mil millones) → "1.50B ISK"
    Cada escalón es de 3 ceros, igual que el propio cliente de EVE Online.
    Lo usan cogs/eve_online/prices.py, cogs/eve_online/zkill.py y cogs/admin.py
    (config show) para mostrar precios de mercado, valores de killmails y el
    umbral mínimo de zKill.
    """
    if value is None:
        return "0 ISK"

    value = float(value)
    abs_value = abs(value)

    if abs_value >= 1_000_000:
        divisor, suffix = (1_000_000_000, "B") if abs_value >= 1_000_000_000 else (1_000_000, "M")
        scaled = value / divisor
        # Ej. 999,999,999 ISK / 1M = 999.999999, que redondeado a 2 decimales
        # da "1000.00" — un número de 4 dígitos enteros con sufijo M, feo y
        # confuso. Si el redondeo llega a 1000 en la escala M, subimos a B.
        if suffix == "M" and round(abs(scaled), 2) >= 1000:
            divisor, suffix = 1_000_000_000, "B"
            scaled = value / divisor
        return f"{scaled:,.2f}{suffix} ISK"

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
    Lo usa cogs/eve_online/prices.py al mostrar cuántas órdenes de compra/venta hay disponibles.
    """
    if count == 0:
        return "sin órdenes"
    if count == 1:
        return "1 orden"
    return f"{count} órdenes"