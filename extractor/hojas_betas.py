"""Hojas «Betas 2021», «Betas 2022»…: las tablas de Damodaran tal como las publica, una por año.

Son copias de sus archivos, con su formato y sus fórmulas.  La hoja WACC lee de
ellas la beta de cada industria: si se cambia una cifra, o la tasa de impuesto
con la que Damodaran desapalanca, el WACC y el EVA se recalculan.
"""
from __future__ import annotations

from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import damodaran, hojas
from .copia_xls import copiar_hoja, leer_formulas

COLOR = "8E5A00"
EXPLICACIONES = "Explanations & FAQ"
TASAS = ("Marginal", "Effective")      # con qué tasa desapalanca Damodaran


def nombre_de_hoja(anio: int) -> str:
    return f"Betas {anio}"


class HojasBetas:
    """Escribe las hojas y da las fórmulas para leerlas.  `tablas` es {año: damodaran.Tabla}."""

    def __init__(self, wb, tablas: dict):
        self.tablas = tablas
        explicaciones = None
        for anio in sorted(tablas):
            tabla = tablas[anio]
            formulas = leer_formulas(tabla.contenido, tabla.libro)
            ws = hojas.nueva_hoja(wb, nombre_de_hoja(anio), color=COLOR)
            copiar_hoja(tabla.libro, tabla.hoja, ws, formulas)
            self._elegir_tasa(ws, tabla)
            if EXPLICACIONES in tabla.libro.sheet_names():
                explicaciones = tabla.libro, tabla.libro.sheet_names().index(EXPLICACIONES), formulas
        if explicaciones:                  # una sola vez, la del año más reciente
            libro, indice, formulas = explicaciones
            copiar_hoja(libro, indice, hojas.nueva_hoja(wb, EXPLICACIONES, color=COLOR), formulas)

    @staticmethod
    def _elegir_tasa(ws, tabla: damodaran.Tabla):
        """Lista desplegable donde Damodaran pregunta si usar la tasa marginal o la efectiva."""
        for fila in ws.iter_rows(max_row=tabla.cabecera):
            for celda in fila[1:]:
                if celda.value in TASAS and str(fila[0].value).startswith("Do you want to use"):
                    lista = DataValidation(type="list", formula1=f'"{",".join(TASAS)}"')
                    ws.add_data_validation(lista)
                    lista.add(celda.coordinate)

    def _rango(self, anio: int, columna: int) -> str:
        tabla, letra = self.tablas[anio], get_column_letter(columna + 1)
        return f"'{nombre_de_hoja(anio)}'!${letra}${tabla.cabecera + 2}:${letra}${tabla.ultima + 1}"

    def formula(self, anio: int, celda_industria: str) -> str:
        """Fórmula que busca la beta desapalancada corregida de la industria escrita en esa celda."""
        valor = (f"INDEX({self._rango(anio, self.tablas[anio].columna)},"
                 f"MATCH({celda_industria},{self._rango(anio, 0)},0))")
        return f'=IFERROR(IF({valor}>0,{valor},""),"")'

    def lista_desplegable(self, anio: int) -> DataValidation:
        lista = DataValidation(type="list", formula1=f"={self._rango(anio, 0)}", allow_blank=True)
        lista.errorTitle, lista.error = "Industria", f"Elige una industria de la hoja {nombre_de_hoja(anio)}."
        return lista
