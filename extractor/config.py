"""Preferencias guardadas del programa.

Se guardan donde indica cada sistema (en Mac, ~/Library/Preferences; en Windows, el registro),
nunca en la carpeta del programa: el correo del usuario no forma parte del código.
"""
from PySide6.QtCore import QSettings


def ajustes() -> QSettings:
    return QSettings("ExtractorEEFF", "ExtractorEEFF")


def correo() -> str:
    """Correo de contacto que exige la SEC; vacío si el usuario no lo escribió."""
    return ajustes().value("correo", "", type=str).strip()


def usar_sec() -> bool:
    """¿Se comparan las cifras con los datos oficiales de la SEC?"""
    return ajustes().value("usar_sec", True, type=bool)
