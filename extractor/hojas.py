"""Estilo y escritura de las hojas de Excel, comunes a todos los libros que genera el programa."""
from __future__ import annotations

import datetime as dt
import os
import re
import tempfile

from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table

from .textos import sin_caracteres_de_control

AUTOR = "Extractor EEFF"

# ---- estilo
AZUL = "283E84"
AZUL_CLARO = "EEF1F8"
GRIS_BORDE = "B7B7B7"
GRIS_TEXTO = "595959"
FUENTE = "Arial"

# ---- formatos de contabilidad.  El «$» va entre comillas, como texto: así no depende del idioma del
# equipo (con un formato de moneda, la vista previa de Mac muestra el símbolo del país del usuario)
FMT_USD = '_("$"* #,##0_);_("$"* \\(#,##0\\);_("$"* "-"??_);_(@_)'
FMT_USD2 = '_("$"* #,##0.00_);_("$"* \\(#,##0.00\\);_("$"* "-"??_);_(@_)'
FMT_NUM = '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'
FMT_NUM2 = '_(* #,##0.00_);_(* \\(#,##0.00\\);_(* "-"??_);_(@_)'
FMT_FECHA = "DD/MM/YYYY"

COLOR_RESULTADO = {"✔": ("C6EFCE", "006100"), "⚠": ("FFEB9C", "9C5700"), "✖": ("FFC7CE", "9C0006")}   # fondo, tinta
ROJO_CLARO = "FFC7CE"
AZUL_ENLACE = "0563C1"
IZQUIERDA = Alignment(horizontal="left", vertical="center")
DERECHA = Alignment(horizontal="right", vertical="center")
CENTRO = Alignment(horizontal="center", vertical="center")


# --------------------------------------------------------------------------- celdas

def fuente(**opciones) -> Font:
    """Fuente de los datos (10 pt), con las variaciones que se pidan."""
    return Font(**{"name": FUENTE, "size": 10, **opciones})


def relleno(color: str) -> PatternFill:
    return PatternFill("solid", start_color=color, end_color=color)


def escribir(ws, fila: int, columna: int, valor):
    """Escribe un valor.  Un texto que empieza por «=» se guarda como texto y no como fórmula.

    Los nombres de las partidas vienen de documentos ajenos: ninguno debe ejecutarse en Excel.
    """
    if isinstance(valor, str):
        valor = sin_caracteres_de_control(valor)
    celda = ws.cell(row=fila, column=columna, value=valor)
    if isinstance(valor, str) and celda.data_type == "f":
        celda.data_type = "s"
    return celda


def formato_de(unidad: str, valor) -> str:
    """Formato de contabilidad para un importe, según su unidad («USD millones», «Acciones (miles)»…)."""
    if unidad == "USD por acción":
        return FMT_USD2
    entero = valor is None or abs(valor - round(valor)) < 1e-9
    if unidad.startswith("Acciones"):
        return FMT_NUM if entero else FMT_NUM2
    return FMT_USD if entero else FMT_USD2


def pintar_resultado(celda):
    """Colorea una celda «✔ Correcto», «⚠ Revisar» o «✖ Error»."""
    colores = COLOR_RESULTADO.get(str(celda.value or "")[:1])
    if colores:
        celda.fill = relleno(colores[0])
        celda.font = fuente(bold=True, color=colores[1])


def comentario(texto: str, ancho: int = 320, alto: int = 110) -> Comment:
    c = Comment(texto, AUTOR)
    c.width, c.height = ancho, alto
    return c


# --------------------------------------------------------------------------- bloques

def _borde(fila, col, f0, f1, c0, c1, color_grueso, color_fino, interior=True):
    """Borde de una celda dentro del rectángulo f0:f1 x c0:c1: grueso en el contorno y fino dentro."""
    grueso = Side(style="thick", color=color_grueso)
    fino = Side(style="thin", color=color_fino) if interior else Side(style=None)
    return Border(top=grueso if fila == f0 else fino, bottom=grueso if fila == f1 else fino,
                  left=grueso if col == c0 else fino, right=grueso if col == c1 else fino)


def encabezado(ws, fila, c0, c1):
    """Da estilo a una fila de encabezados."""
    for col in range(c0, c1 + 1):
        celda = ws.cell(row=fila, column=col)
        celda.fill = relleno(AZUL)
        celda.font = Font(name=FUENTE, size=11, bold=True, color="FFFFFF")
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.border = _borde(fila, col, fila, fila, c0, c1, AZUL, AZUL, interior=False)
    ws.row_dimensions[fila].height = 32


def enmarcar(ws, f0, f1, c1, c0=1):
    """Bordes de un bloque de datos."""
    for i in range(f0, f1 + 1):
        for j in range(c0, c1 + 1):
            ws.cell(row=i, column=j).border = _borde(i, j, f0, f1, c0, c1, GRIS_BORDE, GRIS_BORDE)


def ajustar_anchos(ws, c0, c1, fila_inicio=1, minimo=10, maximo=60, fijos=None):
    """Ancho de cada columna según su contenido; `fijos` = {columna: ancho}."""
    fijos = fijos or {}
    for col in range(c0, c1 + 1):
        letra = get_column_letter(col)
        if col in fijos:
            ws.column_dimensions[letra].width = fijos[col]
            continue
        largo = 0
        for fila in ws.iter_rows(min_row=fila_inicio, min_col=col, max_col=col):
            v = fila[0].value
            if v is None:
                continue
            if isinstance(v, (int, float)):
                texto = f"{v:,.2f}" + "    "
            elif isinstance(v, (dt.date, dt.datetime)):
                texto = "00/00/0000"
            else:
                texto = str(v)
            largo = max(largo, max(len(t) for t in texto.split("\n")))
        ws.column_dimensions[letra].width = min(max(largo + 2, minimo), maximo)


def titulo(ws, texto: str, notas: list):
    """Título de la hoja en A1 y una nota por fila debajo."""
    ws["A1"] = texto
    ws["A1"].font = Font(name=FUENTE, size=14, bold=True, color=AZUL)
    for n, nota in enumerate(notas, start=2):
        ws.cell(row=n, column=1, value=nota).font = fuente(color=GRIS_TEXTO)


def franja_de_grupos(ws, fila: int, grupos: list):
    """Franja de colores sobre los encabezados.  `grupos` = [(texto, color, primera columna, última)]."""
    for texto, color, c0, c1 in grupos:
        for c in range(c0, c1 + 1):
            celda = ws.cell(row=fila, column=c, value=texto if c == c0 else None)
            celda.fill = relleno(color)
            celda.font = Font(name=FUENTE, size=11, bold=True, color="FFFFFF")
            celda.alignment = IZQUIERDA
    ws.row_dimensions[fila].height = 22


# --------------------------------------------------------------------------- hojas y libros

def nueva_hoja(wb, nombre: str, posicion: int | None = None, color: str = AZUL):
    """Crea la hoja sin cuadrícula; si ya existía, la reemplaza."""
    if nombre in wb.sheetnames:
        del wb[nombre]
    ws = wb.create_sheet(nombre, posicion)
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = color
    return ws


def nombre_de_hoja(base: str, sufijo: str) -> str:
    """«base sufijo» sin los caracteres que Excel prohíbe y recortando la base para no pasar de 31."""
    limpio = re.sub(r"[\[\]:*?/\\']", "-", base).strip() or "Empresa"
    return f"{limpio[:31 - len(sufijo) - 1]} {sufijo}"


def nombre_de_tabla(prefijo: str, clave: str) -> str:
    return f"{prefijo}_{re.sub(r'[^A-Za-z0-9_]', '_', clave) or 'Empresa'}"[:200]


def anadir_tabla(ws, nombre: str, cab: int, f1: int, ncol: int):
    """Convierte el rango en tabla de Excel: filtros, tablas dinámicas y Power Query."""
    ws.add_table(Table(displayName=nombre, ref=f"A{cab}:{get_column_letter(ncol)}{f1}"))


def hoja_tabla(wb, nombre, columnas, registros, posicion, formatos=None, numericas=(), anchos=None,
               nombre_tabla=None):
    """Crea (o reemplaza) una hoja con una tabla de datos con el estilo estándar.

    `registros` es una lista de diccionarios {columna: valor}; `formatos` es una función que
    recibe (hoja, columnas, registros) para los formatos propios de cada tabla.
    """
    ws = nueva_hoja(wb, nombre, posicion)
    ncol, ultima = len(columnas), max(len(registros) + 1, 2)
    for j, columna in enumerate(columnas, start=1):
        ws.cell(row=1, column=j, value=columna)
    encabezado(ws, 1, 1, ncol)
    for i in range(2, ultima + 1):
        registro = registros[i - 2] if registros else {}
        for j, columna in enumerate(columnas, start=1):
            celda = escribir(ws, i, j, registro.get(columna))
            celda.font = fuente()
            celda.alignment = DERECHA if columna in numericas else IZQUIERDA
            if isinstance(celda.value, dt.datetime):
                celda.number_format = "DD/MM/YYYY HH:MM"
            elif isinstance(celda.value, dt.date):
                celda.number_format = FMT_FECHA
    enmarcar(ws, 2, ultima, ncol)
    if formatos:
        formatos(ws, columnas, registros)
    ws.freeze_panes = "A2"
    if nombre_tabla:
        anadir_tabla(ws, nombre_tabla, 1, ultima, ncol)
    else:
        ws.auto_filter.ref = f"A1:{get_column_letter(ncol)}{ultima}"
    ajustar_anchos(ws, 1, ncol, fijos=anchos)
    return ws


def guardar(wb, ruta: str):
    """Guarda el libro sin poner en riesgo el que ya exista.

    Se escribe en un archivo temporal de la misma carpeta y solo al terminar reemplaza al
    anterior: si algo falla a medias, el libro original queda intacto.
    """
    carpeta = os.path.dirname(os.path.abspath(ruta))
    descriptor, temporal = tempfile.mkstemp(suffix=".xlsx", prefix=".~", dir=carpeta)
    os.close(descriptor)
    try:
        wb.save(temporal)
        permisos = os.stat(ruta).st_mode if os.path.exists(ruta) else 0o644
        os.chmod(temporal, permisos)
        os.replace(temporal, ruta)
    except BaseException:
        os.unlink(temporal)
        raise
