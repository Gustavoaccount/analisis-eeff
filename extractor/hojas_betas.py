"""Hoja «Betas Damodaran»: betas por industria, una tabla por cada año que usa el análisis."""
from __future__ import annotations

from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import damodaran, hojas

NOMBRE = "Betas Damodaran"
COLOR = "8E5A00"
CAB = 6                                # fila de los encabezados; encima, la franja con el año de cada tabla
_COLORES_DE_ANIO = (hojas.AZUL, "00838F")
# {columna: (formato, explicación)}
_COLUMNAS = {
    "Number of firms": ("#,##0", "Número de empresas de EE. UU. en la industria."),
    "Beta": ("0.00", "Beta apalancada: promedio de las betas observadas de las empresas de la industria."),
    "D/E Ratio": ("0.00%", "Deuda ÷ Patrimonio a valor de mercado, promedio de la industria."),
    "Effective Tax rate": ("0.00%", "Tasa efectiva de impuesto promedio."),
    "Unlevered beta": ("0.00", "Beta desapalancada: el riesgo del negocio sin el efecto de la deuda."),
    "Cash/Firm value": ("0.00%", "Efectivo ÷ Valor de la empresa."),
    damodaran.CORREGIDA: ("0.00", "Beta desapalancada corregida por efectivo: el riesgo de la operación, sin deuda y "
                                  "sin el efectivo. Es la que usa la hoja WACC."),
    "HiLo Risk": ("0.0000", "Riesgo según la distancia entre el precio máximo y el mínimo del año."),
    "Standard deviation of equity": ("0.00%", "Volatilidad anual del precio de las acciones."),
    "Standard deviation in operating income (last 10 years)": (
        "0.00%", "Variabilidad de la utilidad operativa en los últimos 10 años."),
}


class HojaBetas:
    """Escribe la hoja y da las fórmulas para leerla.  `tablas` es {año: damodaran.Tabla}."""

    def __init__(self, wb, tablas: dict):
        self.anios = sorted(tablas)
        # cada tabla puede tener industrias que las demás no: las filas son la unión, en orden alfabético
        # y con los totales del mercado al final, como en la página
        nombres = {n for t in tablas.values() for n in t.industrias}
        self.industrias = sorted(nombres, key=lambda n: (n.startswith("Total Market"), n.lower()))
        self.ultima = CAB + len(self.industrias)
        ws = self.ws = hojas.nueva_hoja(wb, NOMBRE, color=COLOR)
        hojas.titulo(ws, "Levered and Unlevered Betas by Industry — Damodaran", [
            "Betas con y sin el efecto de la deuda, por industria, en EE. UU. Fuente: Aswath Damodaran (NYU Stern), "
            f"{damodaran.URL_PAGINA}",
            "Cada enero publica la tabla con datos al cierre del año anterior. Cada año fiscal usa la del último año "
            "terminado a su fecha de cierre.",
            "Celda vacía = esa tabla no incluye el dato o la industria."])
        ancho = len(damodaran.COLUMNAS)
        hojas.franja_de_grupos(ws, CAB - 1, [
            (f"Datos al cierre de {a} (publicados el {tablas[a].actualizada:%d/%m/%Y})",
             _COLORES_DE_ANIO[n % 2], 2 + n * ancho, 1 + (n + 1) * ancho) for n, a in enumerate(self.anios)])
        ultima_columna = 1 + ancho * len(self.anios)
        ws.cell(row=CAB, column=1, value=damodaran.INDUSTRIA)
        for i, nombre in enumerate(self.industrias, start=CAB + 1):
            celda = hojas.escribir(ws, i, 1, nombre)
            celda.font = hojas.fuente(bold=nombre.startswith("Total Market"))
            celda.alignment = hojas.IZQUIERDA
        for a in self.anios:
            for titulo in damodaran.COLUMNAS:
                self._columna(tablas[a], titulo)
        hojas.encabezado(ws, CAB, 1, ultima_columna)
        ws.row_dimensions[CAB].height = 62
        hojas.enmarcar(ws, CAB + 1, self.ultima, ultima_columna)
        ws.column_dimensions["A"].width = 40
        ws.freeze_panes = ws.cell(row=CAB + 1, column=2).coordinate
        ws.auto_filter.ref = f"A{CAB}:{get_column_letter(ultima_columna)}{self.ultima}"

    def _posicion(self, anio: int, titulo: str) -> int:
        return 2 + self.anios.index(anio) * len(damodaran.COLUMNAS) + damodaran.COLUMNAS.index(titulo)

    def _columna(self, tabla: damodaran.Tabla, titulo: str):
        j, (formato, explicacion) = self._posicion(tabla.anio, titulo), _COLUMNAS[titulo]
        self.ws.cell(row=CAB, column=j, value=titulo).comment = hojas.comentario(explicacion, 280, 80)
        self.ws.column_dimensions[get_column_letter(j)].width = 15
        for i, nombre in enumerate(self.industrias, start=CAB + 1):
            celda = self.ws.cell(row=i, column=j, value=tabla.industrias.get(nombre, {}).get(titulo))
            celda.number_format, celda.alignment = formato, hojas.DERECHA
            celda.font = hojas.fuente(bold=titulo == damodaran.CORREGIDA or nombre.startswith("Total Market"))

    def _rango(self, columna: int) -> str:
        letra = get_column_letter(columna)
        return f"'{NOMBRE}'!${letra}${CAB + 1}:${letra}${self.ultima}"

    def formula(self, anio: int, celda_industria: str) -> str:
        """Fórmula que busca la beta desapalancada corregida de la industria escrita en esa celda."""
        valor = (f"INDEX({self._rango(self._posicion(anio, damodaran.CORREGIDA))},"
                 f"MATCH({celda_industria},{self._rango(1)},0))")
        return f'=IFERROR(IF({valor}>0,{valor},""),"")'

    def lista_desplegable(self) -> DataValidation:
        lista = DataValidation(type="list", formula1=f"={self._rango(1)}", allow_blank=True)
        lista.errorTitle, lista.error = "Industria", f"Elige una industria de la hoja {NOMBRE}."
        return lista
