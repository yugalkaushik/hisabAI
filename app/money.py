"""Indian money formatting (rule R4). Money is always whole rupees (rule R1)."""


def group_inr(amount: int) -> str:
    """1200 -> '1,200', 120000 -> '1,20,000'. No currency sign."""
    sign = "-" if amount < 0 else ""
    digits = str(abs(int(amount)))
    if len(digits) <= 3:
        return sign + digits
    head, tail = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return sign + ",".join(parts) + "," + tail


def format_inr(amount: int) -> str:
    """1200 -> '₹1,200', -500 -> '-₹500'."""
    if amount < 0:
        return "-₹" + group_inr(-amount)
    return "₹" + group_inr(amount)


def _trim(value: float) -> str:
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def format_inr_short(amount: int) -> str:
    """For summaries: 250000 -> '₹2.5 lakh', 30000000 -> '₹3 crore', below 1 lakh as format_inr."""
    sign = "-" if amount < 0 else ""
    value = abs(int(amount))
    if value >= 1_00_00_000:
        return f"{sign}₹{_trim(value / 1_00_00_000)} crore"
    if value >= 1_00_000:
        return f"{sign}₹{_trim(value / 1_00_000)} lakh"
    return sign + format_inr(value)


def round_down_to(value: float, step: int) -> int:
    return int(value // step) * step
