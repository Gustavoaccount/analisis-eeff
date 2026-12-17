"""Copia hojas de un archivo .xls antiguo a un libro de openpyxl, con su formato y sus fórmulas.

xlrd lee los valores y el formato, pero no las fórmulas.  Aquí se leen del
propio archivo (formato BIFF8, documentado por Microsoft en [MS-XLS]), donde
cada una está guardada en notación polaca inversa.  Así la copia funciona en
cualquier equipo, sin necesitar Excel.

Si una fórmula usa algo que no se sabe traducir, se conserva su valor.
"""
from __future__ import annotations

import struct

import xlrd
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from xlrd import compdoc
from xlrd.formula import func_defs, get_externsheet_local_range

from . import hojas

# registros del archivo
_BOF, _EOF, _FORMULA, _COMPARTIDA, _CONTINUA = 0x0809, 0x000A, 0x0006, 0x04BC, 0x003C
_OPERADORES = {0x03: "+", 0x04: "-", 0x05: "*", 0x06: "/", 0x07: "^", 0x08: "&", 0x09: "<", 0x0A: "<=", 0x0B: "=",
               0x0C: ">=", 0x0D: ">", 0x0E: "<>"}
_HORIZONTAL = {1: "left", 2: "center", 3: "right", 4: "fill", 5: "justify", 6: "centerContinuous", 7: "distributed"}
_VERTICAL = {0: "top", 1: "center", 2: "bottom", 3: "justify", 4: "distributed"}
_LINEAS = (None, "thin", "medium", "dashed", "dotted", "thick", "double", "hair", "mediumDashed", "dashDot",
           "mediumDashDot", "dashDotDot", "mediumDashDotDot", "slantDashDot")
_TRAMAS = (None, "solid", "mediumGray", "darkGray", "lightGray", "darkHorizontal", "darkVertical", "darkDown", "darkUp",
           "darkGrid", "darkTrellis", "lightHorizontal", "lightVertical", "lightDown", "lightUp", "lightGrid",
           "lightTrellis", "gray125", "gray0625")


class _NoTraducible(Exception):
    """La fórmula usa algo que este módulo no interpreta."""


# --------------------------------------------------------------------------- fórmulas

def _direccion(fila: int, columna: int, origen: tuple | None) -> str:
    """Dirección de una celda.  En una fórmula compartida lo relativo se cuenta desde `origen`."""
    fila_relativa, columna_relativa = columna & 0x8000, columna & 0x4000
    columna &= 0xFF
    if origen and fila_relativa:
        fila = (origen[0] + fila) % 65536
    if origen and columna_relativa:
        columna = (origen[1] + columna) % 256
    return (f"{'' if columna_relativa else '$'}{get_column_letter(columna + 1)}"
            f"{'' if fila_relativa else '$'}{fila + 1}")


def _traducir(libro, codigo: bytes, hoja: int, origen: tuple | None) -> str:
    """Pasa una fórmula de notación polaca inversa a texto, en inglés y sin el «=»."""
    pila, i = [], 0

    def leer(formato):
        nonlocal i
        valores = struct.unpack_from("<" + formato, codigo, i)
        i += struct.calcsize("<" + formato)
        return valores

    def sacar(n):
        if n > len(pila):
            raise _NoTraducible("faltan operandos")
        ultimos = pila[len(pila) - n:]
        del pila[len(pila) - n:]
        return ultimos

    while i < len(codigo):
        ficha = codigo[i]
        i += 1
        clase = ficha if ficha < 0x20 else (ficha & 0x1F) | 0x20          # las tres variantes se escriben igual
        if ficha in _OPERADORES:
            a, b = sacar(2)
            pila.append(f"{a}{_OPERADORES[ficha]}{b}")
        elif ficha in (0x12, 0x13):
            pila.append("+-"[ficha - 0x12] + sacar(1)[0])
        elif ficha == 0x14:
            pila.append(sacar(1)[0] + "%")
        elif ficha == 0x15:
            pila.append(f"({sacar(1)[0]})")
        elif ficha == 0x16:
            pila.append("")
        elif ficha == 0x17:
            largo, ancho = leer("BB")
            n = largo * (2 if ancho & 1 else 1)
            texto = codigo[i:i + n].decode("utf-16-le" if ancho & 1 else "latin-1")
            i += n
            pila.append('"' + texto.replace('"', '""') + '"')
        elif ficha == 0x19:
            tipo, dato = leer("BH")
            if tipo & 0x04:                # tabla de saltos de CHOOSE
                i += 2 * (dato + 1)
            elif tipo & 0x10:
                pila.append(f"SUM({sacar(1)[0]})")
        elif ficha == 0x1D:
            pila.append("TRUE" if leer("B")[0] else "FALSE")
        elif ficha == 0x1E:
            pila.append(str(leer("H")[0]))
        elif ficha == 0x1F:
            pila.append(repr(leer("d")[0]).removesuffix(".0"))
        elif clase in (0x24, 0x2C):
            pila.append(_direccion(*leer("HH"), origen if clase == 0x2C else None))
        elif clase in (0x25, 0x2D, 0x3B):
            if clase == 0x3B:
                _misma_hoja(libro, leer("H")[0], hoja)
            f0, f1, c0, c1 = leer("HHHH")
            base = origen if clase == 0x2D else None
            pila.append(f"{_direccion(f0, c0, base)}:{_direccion(f1, c1, base)}")
        elif clase == 0x3A:
            _misma_hoja(libro, leer("H")[0], hoja)
            pila.append(_direccion(*leer("HH"), None))
        elif clase in (0x21, 0x22):
            cantidad = leer("B")[0] & 0x7F if clase == 0x22 else None
            numero = leer("H")[0] & 0x7FFF
            if numero not in func_defs or numero == 255:
                raise _NoTraducible(f"función {numero}")
            nombre, minimo = func_defs[numero][:2]
            pila.append(f"{nombre}({','.join(sacar(minimo if cantidad is None else cantidad))})")
        else:
            raise _NoTraducible(f"símbolo {ficha:#x}")
    if len(pila) != 1:
        raise _NoTraducible("fórmula incompleta")
    return pila[0]


def _misma_hoja(libro, referencia: int, hoja: int):
    """Comprueba que una referencia con nombre de hoja sea a la propia: así se puede escribir sin él."""
    if tuple(get_externsheet_local_range(libro, referencia)) != (hoja, hoja):
        raise _NoTraducible("se refiere a otra hoja")


def leer_formulas(contenido: bytes, libro) -> dict:
    """{(índice de hoja, fila, columna): fórmula} de un .xls, contando desde cero."""
    documento = compdoc.CompDoc(contenido)
    datos = documento.get_named_stream("Workbook") or b""
    propias, compartidas = {}, {}
    posicion, hoja, nivel, ultima = 0, -1, 0, None
    while posicion + 4 <= len(datos):
        registro, largo = struct.unpack_from("<HH", datos, posicion)
        x = datos[posicion + 4:posicion + 4 + largo]
        posicion += 4 + largo
        if registro == _BOF:
            nivel += 1                     # los gráficos incrustados van dentro de su hoja
            if nivel == 1 and struct.unpack_from("<H", x, 2)[0] != 0x0005:          # 5: datos generales del libro
                hoja += 1
        elif registro == _EOF:
            nivel -= 1
        elif nivel == 1 and registro == _FORMULA:
            fila, columna = struct.unpack_from("<HH", x)
            ultima = (hoja, fila, columna)
            propias[ultima] = x[22:22 + struct.unpack_from("<H", x, 20)[0]]
        elif nivel == 1 and registro == _COMPARTIDA and ultima:
            compartidas[ultima] = x[10:10 + struct.unpack_from("<H", x, 8)[0]]
    resultado = {}
    for (n, fila, columna), codigo in propias.items():
        origen = None
        if codigo[:1] == b"\x01":          # «la misma fórmula que esa otra celda»
            codigo, origen = compartidas.get((n, *struct.unpack_from("<HH", codigo, 1)), b""), (fila, columna)
        try:
            resultado[n, fila, columna] = "=" + _traducir(libro, codigo, n, origen)
        except (_NoTraducible, struct.error, xlrd.XLRDError):
            continue                       # queda el valor
    return resultado


# --------------------------------------------------------------------------- formato

class _Formatos:
    """Convierte los formatos de xlrd en los de openpyxl, una sola vez cada uno."""

    def __init__(self, libro):
        self.libro, self.hechos = libro, {}

    def _color(self, indice: int) -> str | None:
        rgb = self.libro.colour_map.get(indice)
        return None if rgb is None else "{:02X}{:02X}{:02X}".format(*rgb)

    def fuente(self, indice: int) -> dict:
        f = self.libro.font_list[indice]
        return {"nombre": f.name, "tamano": f.height / 20, "negrita": bool(f.bold), "cursiva": bool(f.italic),
                "subrayado": "single" if f.underline_type else None, "color": self._color(f.colour_index)}

    def _linea(self, borde, lado: str) -> Side:
        estilo = _LINEAS[getattr(borde, f"{lado}_line_style")]
        return Side(style=estilo, color=self._color(getattr(borde, f"{lado}_colour_index")) if estilo else None)

    def aplicar(self, celda, indice: int):
        if indice not in self.hechos:
            xf = self.libro.xf_list[indice]
            f, a, fondo = self.fuente(xf.font_index), xf.alignment, xf.background
            color = self._color(fondo.pattern_colour_index)
            trama = _TRAMAS[fondo.fill_pattern] if fondo.fill_pattern < len(_TRAMAS) else None
            self.hechos[indice] = {
                "font": Font(name=f["nombre"], size=f["tamano"], bold=f["negrita"], italic=f["cursiva"],
                             underline=f["subrayado"], color=f["color"]),
                "fill": PatternFill(trama, start_color=color, end_color=self._color(fondo.background_colour_index)
                                    or color) if trama and color else PatternFill(),
                "alignment": Alignment(horizontal=_HORIZONTAL.get(a.hor_align), vertical=_VERTICAL.get(a.vert_align),
                                       wrap_text=bool(a.text_wrapped), indent=a.indent_level),
                "border": Border(**{lado: self._linea(xf.border, lado) for lado in ("left", "right", "top", "bottom")}),
                "number_format": self.libro.format_map[xf.format_key].format_str or "General"}
        for atributo, valor in self.hechos[indice].items():
            setattr(celda, atributo, valor)

    def texto_con_formatos(self, texto: str, tramos: list) -> CellRichText:
        """Texto con palabras en distinto formato.  `tramos` = [(posición, fuente desde ahí)]."""
        partes = [texto[:tramos[0][0]]] if tramos[0][0] else []
        for (inicio, indice), (fin, _) in zip(tramos, [*tramos[1:], (len(texto), None)], strict=True):
            if texto[inicio:fin]:
                f = self.fuente(indice)
                partes.append(TextBlock(InlineFont(rFont=f["nombre"], sz=f["tamano"], b=f["negrita"], i=f["cursiva"],
                                                   u=f["subrayado"], color=f["color"]), texto[inicio:fin]))
        return CellRichText(*partes)


# --------------------------------------------------------------------------- copia

def copiar_hoja(libro, indice: int, ws, formulas: dict):
    """Copia la hoja `indice` de un libro de xlrd (abierto con formatting_info=True) en `ws`."""
    origen, formatos = libro.sheet_by_index(indice), _Formatos(libro)
    for i in range(origen.nrows):
        for j in range(origen.row_len(i)):
            tipo, valor = origen.cell_type(i, j), origen.cell_value(i, j)
            tramos = origen.rich_text_runlist_map.get((i, j))
            if tipo == xlrd.XL_CELL_BOOLEAN:
                valor = bool(valor)
            elif tipo == xlrd.XL_CELL_ERROR:
                valor = xlrd.error_text_from_code.get(valor)
            elif tipo in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                valor = None
            celda = hojas.escribir(ws, i + 1, j + 1, valor)
            if (indice, i, j) in formulas:
                celda.value = formulas[indice, i, j]
            elif tramos and tipo == xlrd.XL_CELL_TEXT:
                celda.value = formatos.texto_con_formatos(valor, tramos)
            if tipo != xlrd.XL_CELL_EMPTY:
                formatos.aplicar(celda, origen.cell_xf_index(i, j))
    for f0, f1, c0, c1 in origen.merged_cells:
        ws.merge_cells(start_row=f0 + 1, end_row=f1, start_column=c0 + 1, end_column=c1)
    for enlace in origen.hyperlink_list:
        if str(enlace.url_or_path or "").startswith(("http://", "https://", "mailto:")):
            ws.cell(row=enlace.frowx + 1, column=enlace.fcolx + 1).hyperlink = enlace.url_or_path
    for j, columna in origen.colinfo_map.items():
        medida = ws.column_dimensions[get_column_letter(j + 1)]
        medida.width, medida.hidden = columna.width / 256, bool(columna.hidden)
    for i, fila in origen.rowinfo_map.items():
        if fila.height and not fila.has_default_height:
            ws.row_dimensions[i + 1].height = fila.height / 20
        ws.row_dimensions[i + 1].hidden = bool(fila.hidden)
    ws.sheet_view.showGridLines = bool(origen.show_grid_lines)
    if origen.panes_are_frozen and (origen.horz_split_pos or origen.vert_split_pos):
        ws.freeze_panes = ws.cell(row=origen.horz_split_pos + 1, column=origen.vert_split_pos + 1)
