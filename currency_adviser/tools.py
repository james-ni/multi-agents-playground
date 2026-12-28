import re
from decimal import Decimal

import httpx


async def convert_currency(base: str, quote: str, amount: str = "1") -> dict:
    """Convert a positive decimal amount between two ISO currency codes at the latest reference rate."""
    base, quote = base.strip().upper(), quote.strip().upper()
    if not all(re.fullmatch("[A-Z]{3}", code) for code in (base, quote)):
        return {"error": "Provide two three-letter currency codes."}
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", amount) or Decimal(amount) <= 0:
        return {"error": "Provide a positive decimal amount."}
    if base == quote:
        return {"error": "Choose two different currencies."}

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"https://api.frankfurter.dev/v2/rate/{base}/{quote}"
            )
        if response.status_code in (404, 422):
            return {"error": "Unsupported currency pair."}
        data = response.raise_for_status().json(parse_float=Decimal)
        rate = Decimal(data["rate"])
        if (
            data["base"] != base
            or data["quote"] != quote
            or not rate.is_finite()
            or rate <= 0
        ):
            raise ValueError("Invalid rate")
        return {
            "base": base,
            "quote": quote,
            "amount": amount,
            "rate": str(rate),
            "converted": format(Decimal(amount) * rate, "f"),
            "date": data["date"],
            "source": "Frankfurter",
        }
    except httpx.HTTPError, ValueError, KeyError, TypeError, ArithmeticError:
        return {"error": "The latest exchange rate is unavailable."}
