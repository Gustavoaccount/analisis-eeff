"""Interpretación de textos en inglés comunes a los PDF y a las páginas de la SEC: números, meses y títulos."""
from __future__ import annotations

import re

MESES = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
NOMBRES_ESCALA = {"thousands": 1_000, "millions": 1_000_000, "billions": 1_000_000_000}

RE_NUMERO = re.compile(r"^\$?\(?-?\$?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?\)?%?$")
RE_GUION = re.compile(r"^\$?[—–\-]+$")
_RE_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def sin_caracteres_de_control(texto: str) -> str:
    """Quita caracteres invisibles que algunos PDF incluyen y que Excel no admite."""
    return _RE_CONTROL.sub("", texto)


def numero_de_texto(texto: str) -> float | None:
    """Convierte el texto de una celda en número.

    «—» vale cero y «(321)» es negativo.  Devuelve None si no es un número.
    """
    if RE_GUION.match(texto):
        return 0.0
    if not RE_NUMERO.match(texto):
        return None
    negativo = "(" in texto or "-" in texto
    v = float(re.sub(r"[()$,%\-]", "", texto))
    return -v if negativo else v


def tipo_de_titulo(texto: str) -> str | None:
    """Devuelve ER, ERI, ESF, EFE, PAT (cambios en el patrimonio) o None."""
    t = texto.lower()
    de = r"statements?\s+of\s+(consolidated\s+)?"
    if re.search(r"cash\s+flows?", t) and "statement" in t:
        return "EFE"
    if re.search(rf"balance\s+sheets?|{de}financial\s+(position|condition)", t):
        return "ESF"
    if "statement" in t and re.search(r"equity|stockholders|shareholders|deficit|capital", t):
        return "PAT"
    if re.search(rf"{de}(operations|income|earnings|loss|profit)|income\s+statements?", t) \
            and not re.search(rf"{de}comprehensive", t):
        return "ER"
    if re.search(rf"{de}comprehensive\s+(income|loss|earnings|\(loss\))", t):
        return "ERI"
    return None
