from django import template

register = template.Library()


@register.filter
def compacto(valor):
    """1234 -> 1,2 mil · 1500000 -> 1,5 mi (formato curto em PT-BR)."""
    try:
        n = int(valor or 0)
    except (TypeError, ValueError):
        return valor
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} mi".replace(".", ",").replace(",0 ", " ")
    if n >= 10_000:
        return f"{n // 1000} mil"
    if n >= 1_000:
        return f"{n / 1000:.1f} mil".replace(".", ",").replace(",0 ", " ")
    return str(n)
