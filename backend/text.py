"""Small helpers that turn values into words an operator can read."""

_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}


def money(amount_minor: int, currency: str) -> str:
    amount = f"{amount_minor / 100:,.2f}".removesuffix(".00")
    return f"{_SYMBOLS[currency]}{amount}" if currency in _SYMBOLS else f"{amount} {currency}"


def totals(amounts_minor: dict[str, int]) -> str:
    return " and ".join(money(amount, currency) for currency, amount in sorted(amounts_minor.items())) or "no known amount"


_SPELLED_OUT = {"db": "database", "ack": "acknowledgement", "id": "ID"}


def words(code: str) -> str:
    """DB_POOL_EXHAUSTION becomes "database pool exhaustion"."""
    return " ".join(_SPELLED_OUT.get(word, word) for word in code.lower().split("_"))


def action_words(actions: list[str]) -> str:
    """["DO_NOT_RETRY", "RECONCILE"] becomes "do not retry, reconcile"."""
    return ", ".join(words(action) for action in actions)


def plural(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"
