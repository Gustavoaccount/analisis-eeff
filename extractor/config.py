"""Preferencias guardadas del programa.

Se guardan donde indica cada sistema (en Mac, ~/Library/Preferences; en Windows, el registro),
nunca en la carpeta del programa: el correo del usuario no forma parte del código.
"""
import os

from PySide6.QtCore import QSettings, QStandardPaths


def ajustes() -> QSettings:
    return QSettings("ExtractorEEFF", "ExtractorEEFF")


def correo() -> str:
    """Correo de contacto que exige la SEC; vacío si el usuario no lo escribió."""
    return ajustes().value("correo", "", type=str).strip()


def carpeta_temporal() -> str:
    """Carpeta para copias de datos públicos que se pueden volver a descargar; puede no existir aún."""
    return os.path.join(QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation), "ExtractorEEFF")


def usar_sec() -> bool:
    """¿Se comparan las cifras con los datos oficiales de la SEC?"""
    return ajustes().value("usar_sec", True, type=bool)
