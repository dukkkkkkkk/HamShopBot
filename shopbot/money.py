"""Price helpers. Prices are stored as integer cents to avoid float rounding."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_PRICE_CENTS = 100_000_000  # 1,000,000.00


def parse_price(text: str) -> int:
    """Turn user input like "1.49", "$1.49" or "1,000" into cents.

    Raises ValueError with a user-friendly message on bad input.
    """
    cleaned = text.strip()
    for symbol in ("$", "€", "£", "¥", ","):
        cleaned = cleaned.replace(symbol, "")
    cleaned = cleaned.strip()
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"`{text}` is not a valid price. Use something like `1.49`.") from None
    if not value.is_finite() or value < 0:
        raise ValueError("Price must be zero or more.")
    cents = int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents > MAX_PRICE_CENTS:
        raise ValueError("That price is too large.")
    return cents


def format_price(cents: int, symbol: str = "$") -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{symbol}{cents // 100:,}.{cents % 100:02d}"
