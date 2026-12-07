"""«Pensar» por mensaje: detectar si el texto pide razonamiento expresamente.

El ajuste general `local_thinking` sigue siendo el valor por defecto; esta detección sólo
activa el razonamiento en el turno en que el usuario lo pide con una frase clara
(«piénsalo bien», «razona paso a paso», «think step by step»…). No cambia el ajuste.
"""
from __future__ import annotations

import re
import unicodedata

# Frases que activan el razonamiento para ese mensaje (sin acentos: se comparan normalizadas)
_POSITIVAS = (
    "piensalo bien",
    "piensa bien",
    "razonalo",
    "razona paso a paso",
    "tomate tu tiempo",
    "think step by step",
    "think carefully",
)
# Frases que NO cuentan como petición («no lo pienses mucho», «sin pensar»…): mandan sobre las positivas
_NEGATIVAS = (
    "no lo pienses mucho",
    "no lo pienses",
    "no pienses mucho",
    "piensa en un nombre",
    "sin pensar",
)


def _norm(texto: str) -> str:
    """Minúsculas y sin acentos, para que «piénsalo» y «piensalo» valgan lo mismo."""
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def wants(texto: str) -> bool:
    """¿Pide el usuario razonar en este mensaje? Sólo frases expresas; una frase negativa lo desactiva."""
    t = _norm(texto)
    if not t:
        return False
    if any(frase in t for frase in _NEGATIVAS):
        return False
    return any(re.search(rf"(?<!\S){re.escape(frase)}", t) for frase in _POSITIVAS)
