"""Colores, textos y apariencia comunes a todas las ventanas."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QLabel

AZUL = "#283E84"
COLORES = {"ok": "#2E7D32", "revisar": "#B26A00", "error": "#C62828", "proceso": "#8A8A8A"}
NOMBRES_CORTOS = {"ER": "Resultados", "ERI": "Resultados integrales", "ESF": "Situación financiera",
                  "EFE": "Flujos de efectivo"}
TEXTO_SEMAFORO = {"ok": "Correcto", "revisar": "Revisar", "error": "Con errores", "proceso": "Procesando…"}

ESTILO = f"""
QMainWindow, QDialog {{ background: #F5F6FA; }}
QToolBar {{ background: #FFFFFF; border: none; border-bottom: 1px solid #DADDE6; padding: 6px; spacing: 6px; }}
QToolButton {{ padding: 7px 12px; border-radius: 6px; color: #1F2430; font-size: 13px; }}
QToolButton:hover {{ background: #EEF1F8; }}
QToolButton#principal {{ background: {AZUL}; color: white; font-weight: 600; }}
QToolButton#principal:hover {{ background: #1F3170; }}
QToolButton:disabled {{ color: #A0A4AE; background: transparent; }}
QToolButton#principal:disabled {{ background: #B9C0D6; color: white; }}
QListWidget {{ background: #FFFFFF; border: 1px solid #DADDE6; border-radius: 8px; outline: 0; }}
QListWidget::item {{ padding: 9px 8px; border-bottom: 1px solid #EEF0F4; color: #1F2430; }}
QListWidget::item:selected {{ background: #EEF1F8; color: #1F2430; }}
QTabWidget::pane {{ border: 1px solid #DADDE6; border-radius: 8px; background: #FFFFFF; top: -1px; }}
QTabBar::tab {{ padding: 8px 14px; color: #4A4F5C; border: none; border-bottom: 3px solid transparent; }}
QTabBar::tab:selected {{ color: {AZUL}; border-bottom: 3px solid {AZUL}; font-weight: 600; }}
QTableWidget {{ background: #FFFFFF; gridline-color: #E3E6EC; border: none; font-size: 12px;
               selection-background-color: #DCE3F5; selection-color: #1F2430; }}
QHeaderView::section {{ background: {AZUL}; color: white; padding: 6px; border: none;
                        border-right: 1px solid #3D529A; font-weight: 600; }}
QLabel#titulo {{ font-size: 17px; font-weight: 700; color: #1F2430; }}
QLabel#sub {{ color: #5B6070; font-size: 12px; }}
QLabel#vacio {{ color: #6B7080; font-size: 15px; border: 2px dashed #B9C0D6; border-radius: 14px;
               background: #FFFFFF; padding: 40px; }}
QFrame#tarjeta {{ background: #FFFFFF; border: 1px solid #DADDE6; border-radius: 8px; }}
QScrollArea {{ border: 1px solid #DADDE6; border-radius: 8px; background: #E9EBF0; }}
QPushButton {{ padding: 7px 14px; border-radius: 6px; border: 1px solid #C5CAD6; background: #FFFFFF; color: #1F2430; }}
QPushButton:hover {{ background: #EEF1F8; }}
QPushButton:default {{ background: {AZUL}; color: white; border: 1px solid {AZUL}; font-weight: 600; }}
QLineEdit {{ padding: 6px; border: 1px solid #C5CAD6; border-radius: 6px; background: white; color: #1F2430; }}
QCheckBox, QRadioButton, QLabel {{ color: #1F2430; }}
QStatusBar {{ color: #5B6070; }}
"""


def etiqueta(texto: str, estilo: str = "") -> QLabel:
    """Texto; `estilo` es "titulo", "sub" (nota en gris) o vacío."""
    e = QLabel(texto)
    e.setObjectName(estilo)
    e.setWordWrap(estilo == "sub")
    return e


def negrita(si: bool = True) -> QFont:
    f = QFont()
    f.setBold(si)
    return f


def punto_de_color(color: str) -> QIcon:
    """Círculo del semáforo que acompaña a cada documento."""
    pm = QPixmap(18, 18)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(2, 2, 14, 14)
    p.end()
    return QIcon(pm)


def icono_app() -> QIcon:
    """Icono de la ventana: un gráfico de barras sobre fondo azul."""
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(AZUL))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(8, 8, 240, 240, 48, 48)
    p.setPen(QPen(QColor("white"), 14, Qt.SolidLine, Qt.RoundCap))
    for i, alto in enumerate((70, 120, 95, 150)):
        x = 62 + i * 44
        p.drawLine(x, 196, x, 196 - alto)
    p.end()
    return QIcon(pm)


def aplicar_tema(app: QApplication):
    """Tema claro, igual en Mac y en Windows."""
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#F5F6FA"))
    pal.setColor(QPalette.WindowText, QColor("#1F2430"))
    pal.setColor(QPalette.Base, QColor("#FFFFFF"))
    pal.setColor(QPalette.AlternateBase, QColor("#F5F6FA"))
    pal.setColor(QPalette.Text, QColor("#1F2430"))
    pal.setColor(QPalette.Button, QColor("#FFFFFF"))
    pal.setColor(QPalette.ButtonText, QColor("#1F2430"))
    pal.setColor(QPalette.Highlight, QColor(AZUL))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipBase, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipText, QColor("#1F2430"))
    pal.setColor(QPalette.PlaceholderText, QColor("#9AA0AE"))
    app.setPalette(pal)
    app.setStyleSheet(ESTILO)
