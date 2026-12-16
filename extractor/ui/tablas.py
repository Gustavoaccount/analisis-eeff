"""Tablas de la ventana principal: la de un estado financiero (editable) y la de las pruebas."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMessageBox, QTableWidget, QTableWidgetItem

from ..modelos import Documento, EstadoFinanciero, Fila
from ..sec import corregir_celda
from .estilo import COLORES, negrita

BLANCO, GRIS_SECCION, AMARILLO_EDITADO, ROJO_DIFERENCIA = "#FFFFFF", "#EEF1F8", "#FFF8E1", "#FFC7CE"
ALTO_FILA = 26


def formato_numero(v: float | None, unidad: str = "monetario") -> str:
    """1234.5 -> «1,234.50» y -5 -> «(5)»."""
    if v is None:
        return ""
    dec = 2 if (unidad == "por_accion" or abs(v - round(v)) > 1e-9) else 0
    t = f"{abs(v):,.{dec}f}"
    return f"({t})" if v < 0 else t


def leer_numero(texto: str) -> float | None:
    """Interpreta lo que escribe el usuario: (1,234) · -1234 · 1,234.50 · — · vacío.

    Lanza ValueError si no es un número.
    """
    t = texto.strip().replace("$", "").replace(" ", "")
    if t == "":
        return None
    if re.fullmatch(r"[—–\-]+", t):
        return 0.0
    negativo = t.startswith(("(", "-"))
    t = re.sub(r"[(),\-]", "", t)
    v = float(t)
    return -v if negativo else v


def _preparar(tabla: QTableWidget, titulos: list):
    tabla.setHorizontalHeaderLabels(titulos)
    tabla.verticalHeader().setVisible(False)
    tabla.verticalHeader().setDefaultSectionSize(ALTO_FILA)
    tabla.setSelectionBehavior(QAbstractItemView.SelectRows)
    tabla.setWordWrap(False)


def _no_editable(item: QTableWidgetItem):
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)


# --------------------------------------------------------------------------- estado financiero

class TablaEstado(QTableWidget):
    """Un estado financiero.  Columnas: cuenta original, cuenta estándar, una por período y la marca de la SEC.

    Emite `corregida` cuando el usuario cambia una cifra o una cuenta estándar.
    """
    corregida = Signal()
    C_CUENTA, C_ESTANDAR, C_VALORES = 0, 1, 2

    def __init__(self, doc: Documento, est: EstadoFinanciero):
        ncol = len(est.periodos)
        super().__init__(len(est.filas), self.C_VALORES + ncol + 1)
        self.doc, self.est = doc, est
        self.c_marca = self.C_VALORES + ncol
        self._pintando = True                  # los cambios que hace el programa no son ediciones
        _preparar(self, ["Cuenta (original)", "Cuenta estándar",
                         *(p.etiqueta.replace(" al ", "\nal ") for p in est.periodos), "SEC"])
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self._ajustar_columnas(ncol)
        for i, fila in enumerate(est.filas):
            self._crear_fila(i, fila)
        self._pintando = False
        self.itemChanged.connect(self._celda_editada)

    def _ajustar_columnas(self, ncol: int):
        self.horizontalHeader().setMinimumSectionSize(36)
        if ncol <= 3:
            self.horizontalHeader().setSectionResizeMode(self.C_CUENTA, QHeaderView.Stretch)
        else:
            self.setColumnWidth(self.C_CUENTA, 250)
        self.setColumnWidth(self.C_ESTANDAR, 190 if ncol <= 3 else 170)
        for c in range(ncol):
            self.setColumnWidth(self.C_VALORES + c, 106)
        self.setColumnWidth(self.c_marca, 40)

    def _crear_fila(self, i: int, fila: Fila):
        cuenta = QTableWidgetItem("  " * fila.nivel + fila.etiqueta)
        _no_editable(cuenta)
        cuenta.setFont(negrita(fila.es_seccion or fila.es_total))
        cuenta.setToolTip("\n".join(filter(None, (
            fila.etiqueta, f"Sección: {fila.seccion}" if fila.seccion else "", fila.nota))))
        estandar = QTableWidgetItem(fila.estandar)
        estandar.setForeground(QBrush(QColor("#4A4F5C")))
        self.setItem(i, self.C_CUENTA, cuenta)
        self.setItem(i, self.C_ESTANDAR, estandar)
        for j in range(self.C_VALORES, self.columnCount()):
            self.setItem(i, j, QTableWidgetItem())
        _no_editable(self.item(i, self.c_marca))
        self.item(i, self.c_marca).setTextAlignment(Qt.AlignCenter)
        if fila.es_seccion:
            for j in range(self.columnCount()):
                self.item(i, j).setBackground(QBrush(QColor(GRIS_SECCION)))
                _no_editable(self.item(i, j))
        else:
            self._pintar_fila(i, fila)

    def _pintar_fila(self, i: int, fila: Fila):
        """Escribe las cifras de una fila y la marca que resume su comparación con la SEC."""
        previo, self._pintando = self._pintando, True
        for c, v in enumerate(fila.valores):
            it = self.item(i, self.C_VALORES + c)
            it.setText(formato_numero(v, fila.unidad))
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            it.setFont(negrita(fila.es_total))
            fondo, ayuda = self._aspecto(fila, c, v)
            it.setBackground(QBrush(QColor(fondo)))
            it.setToolTip(ayuda)
        texto, color = self._marca({s for s, v in zip(fila.sec, fila.valores, strict=False) if v is not None})
        marca = self.item(i, self.c_marca)
        marca.setText(texto)
        marca.setForeground(QBrush(QColor(COLORES[color])))
        self._pintando = previo

    @classmethod
    def _aspecto(cls, fila: Fila, c: int, v: float | None) -> tuple:
        """(color de fondo, texto de ayuda) de una cifra."""
        resultado = fila.sec[c] if c < len(fila.sec) else ""
        if resultado == "diferencia":
            return ROJO_DIFERENCIA, "El valor oficial de la SEC es distinto. Compáralo con el informe."
        editada = c in fila.editadas
        if resultado == "coincide":
            ayuda = f"Confirmado con la SEC ({fila.etiqueta_xbrl[c]})"
        elif editada:
            ayuda = "Editado a mano"
        else:
            ayuda = "Sin dato comparable en la SEC" if resultado else ""
        return AMARILLO_EDITADO if editada else BLANCO, ayuda + cls._nota_ajuste(fila, c, v)

    @staticmethod
    def _nota_ajuste(fila: Fila, c: int, v: float | None) -> str:
        """Aclaración para las cifras que se ajustaron al informe impreso."""
        original = fila.signo_sec.get(c)
        if not original or v is None:
            return ""
        if v == -original:
            return "\nSigno según el informe impreso: los datos de la SEC lo traen con el signo contrario."
        if v == 0:
            return "\nEl estado impreso muestra un guion; los datos de la SEC traen aquí una cifra de una nota."
        return ""

    @staticmethod
    def _marca(resultados: set) -> tuple:
        """(símbolo, color) que resume la comparación con la SEC de toda la fila."""
        if "diferencia" in resultados:
            return "✖", "error"
        if resultados == {"coincide"}:
            return "✔", "ok"
        if "coincide" in resultados:
            return "◐", "revisar"
        return "·" if any(resultados) else "", "proceso"

    def _celda_editada(self, item: QTableWidgetItem):
        if self._pintando:
            return
        i, c = item.row(), item.column() - self.C_VALORES
        fila = self.est.filas[i]
        if item.column() == self.C_ESTANDAR:
            fila.estandar = item.text().strip()
        else:
            try:
                nuevo = leer_numero(item.text())
            except ValueError:
                QMessageBox.warning(self, "Valor no válido",
                                    "Escribe un número, por ejemplo 1,234 o (1,234) para negativos.")
                self._pintar_fila(i, fila)
                return
            if nuevo != fila.valores[c]:
                corregir_celda(self.doc, self.est, fila, c, nuevo)
            self._pintar_fila(i, fila)
        self.corregida.emit()


# --------------------------------------------------------------------------- pruebas

TEXTO_RESULTADO = {"ok": "✔ Correcto", "revisar": "⚠ Revisar", "error": "✖ Error"}
FONDO_RESULTADO = {"ok": "#E8F5E9", "revisar": "#FFF4D6", "error": "#FFD9DC"}


class TablaPruebas(QTableWidget):
    """Detalle de las verificaciones de un documento, con los problemas primero."""
    TITULOS = ("Resultado", "Estado", "Prueba", "Período", "Esperado", "Obtenido", "Diferencia", "Detalle")
    ANCHOS = (92, 140, 270, 124, 78, 78, 70)

    def __init__(self, doc: Documento):
        gravedad = {"error": 0, "revisar": 1, "ok": 2}
        pruebas = sorted(doc.pruebas, key=lambda p: gravedad[p.resultado])
        super().__init__(len(pruebas), len(self.TITULOS))
        _preparar(self, list(self.TITULOS))
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i, p in enumerate(pruebas):
            textos = (TEXTO_RESULTADO[p.resultado], p.estado, p.nombre, p.periodo, formato_numero(p.esperado),
                      formato_numero(p.obtenido), formato_numero(p.diferencia), p.detalle)
            for j, texto in enumerate(textos):
                it = QTableWidgetItem(texto)
                it.setToolTip(texto)
                if self.TITULOS[j] in ("Esperado", "Obtenido", "Diferencia"):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(i, j, it)
            self.item(i, 0).setBackground(QBrush(QColor(FONDO_RESULTADO[p.resultado])))
            self.item(i, 0).setForeground(QBrush(QColor(COLORES[p.resultado])))
        for j, ancho in enumerate(self.ANCHOS):
            self.setColumnWidth(j, ancho)
        self.horizontalHeader().setStretchLastSection(True)
