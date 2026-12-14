"""Detección del celular para la consola de asesores (los asesores responden muchas veces desde el teléfono)."""

MARCAS_MOVIL = ("android", "iphone", "ipod", "mobile", "opera mini", "iemobile")


def es_movil_por_agente(agente: str) -> bool:
    """True si el navegador es de celular, según su User-Agent. El iPad usa la vista completa."""
    agente = (agente or "").lower()
    return any(m in agente for m in MARCAS_MOVIL) and "ipad" not in agente
