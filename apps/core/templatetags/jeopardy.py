from django import template

register = template.Library()


@register.filter
def money(value) -> str:
    """1200 -> "$1,200", -400 -> "-$400"."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return ""
    return f"-${abs(value):,}" if value < 0 else f"${value:,}"


@register.filter
def pct(value) -> str:
    """0.6667 -> "67%"."""
    try:
        return f"{round(float(value) * 100)}%"
    except (TypeError, ValueError):
        return ""
