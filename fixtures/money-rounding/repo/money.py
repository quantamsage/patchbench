"""Money rounding for invoices."""


def round_money(amount: str, places: int = 2) -> str:
    return f"{round(float(amount), places):.{places}f}"
