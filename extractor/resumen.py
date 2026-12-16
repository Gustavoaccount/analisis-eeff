"""Reporte resumen: la evolución de las partidas elegidas en los informes elegidos.

Genera un Excel aparte con, por cada empresa:

  * «TICKER Resumen»  – una fila por informe (del más antiguo al más reciente) y una
    columna por partida elegida.  Cada cifra figura tal como la presenta su informe.
  * «TICKER Gráficos» – un gráfico de evolución por partida.

y una hoja «Notas» con el origen de cada columna y de cada informe.

Opcionalmente añade el precio de cierre de la acción en la fecha de cierre del
período y en la fecha en que el informe se presentó a la SEC.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.chart.axis import DateAxis
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

from . import edgar, excel, hojas, hojas_series, precios, series
from .modelos import ESTADOS

MODOS = {"acumulado": "Acumulado del año fiscal", "trimestre": "El período más corto que presenta el informe"}
T_CIERRE = "Precio de cierre de la acción al cierre del período (USD)"
T_PRESENTACION = "Precio de cierre de la acción en la fecha de presentación (USD)"
MAX_GRAFICOS = 30
MAX_NOMBRES = 4               # otros nombres de una partida que se listan en las notas
_ANCHO_FIJAS = {"Fecha de cierre": 13, "Informe": 10, "Año fiscal": 10, "Trimestre": 11, "Fecha de presentación": 14,
                "Meses de resultados": 12, "Meses de flujo de efectivo": 12}
_TITULO_MESES = {"ER": "Meses de resultados", "EFE": "Meses de flujo de efectivo"}


# --------------------------------------------------------------------------- selección

@dataclass
class Partida:
    """Una partida que se puede elegir; reúne a todas las empresas que la presentan."""
    clave: str
    tipo: str                   # ER | ESF | EFE
    titulo: str                 # nombre en inglés
    espanol: str = ""
    empresas: list = field(default_factory=list)
    informes: int = 0           # en cuántos informes tiene dato


def clave_partida(col: series.Columna) -> str:
    """Identificador de una partida que se conserva entre empresas y entre sesiones."""
    if col.estandar:
        return f"{col.tipo}|{col.estandar}"
    return f"{col.tipo}|{series.normalizar_nombre(col.etiqueta)}|{series.normalizar_nombre(col.seccion)}"


def preparar(docs: list) -> list:
    """Series de las empresas de los documentos dados (una por empresa)."""
    docs = excel.sin_repetidos(docs)
    bd = excel.combinar([], [r for d in docs for r in excel.registros_de_documento(d)])
    return series.construir(bd, [excel.registro_de_documento(d) for d in docs])


def partidas_disponibles(lista_series: list, elegidos=None) -> list:
    """Partidas con dato en los informes elegidos (o en todos), en el orden de los estados."""
    halladas = {}
    for s in lista_series:
        informes = [i for i in s.informes if elegidos is None or i.doc in elegidos]
        for col in s.columnas:
            con_dato = sum(col.tiene_dato_propio(i) for i in informes)
            if con_dato:
                clave = clave_partida(col)
                p = halladas.setdefault(clave, Partida(clave, col.tipo, col.titulo, col.espanol))
                p.empresas.append(s.clave)
                p.informes += con_dato
    return sorted(halladas.values(), key=lambda p: series.TIPOS.index(p.tipo))   # orden estable dentro del estado


# --------------------------------------------------------------------------- hoja Resumen

@dataclass
class _Bloque:
    """Lo que se escribe de una empresa."""
    serie: series.Serie
    informes: list
    cols: list
    presentados: dict                    # documento -> fecha de presentación
    precios: dict | None                 # fecha -> (precio, fecha usada); None si no se pidieron


@dataclass
class _Graficable:
    """Una columna de la hoja Resumen que se puede graficar."""
    titulo: str
    columna: int
    medida: str


def _meses(serie: series.Serie, inf: series.Informe, tipo: str, modo: str) -> int | None:
    """Meses que cubre la cifra de resultados o de flujos de ese informe, según el modo."""
    if tipo == "ESF":
        return 0
    propios = series.meses_propios([c.filas[inf.doc] for c in serie.columnas if c.tipo == tipo and inf.doc in c.filas],
                                   inf.fin)
    acumulados = series.meses_acumulados(propios, inf.formulario)
    if acumulados is None:
        return None
    return propios[0] if modo == "trimestre" and inf.formulario != "10-K" else acumulados


def _nombre_trimestre(inf: series.Informe) -> str | None:
    if inf.formulario == "10-K":
        return "Anual"
    return f"Q{inf.trimestre}" if inf.trimestre else None


def _escribir_precios(ws, f0: int, primera: int, b: _Bloque):
    for j, t in enumerate((T_CIERRE, T_PRESENTACION), start=primera):
        ws.cell(row=f0 - 1, column=j, value=t).comment = hojas.comentario(
            "Precio de cierre ajustado por divisiones de acciones (splits), no por dividendos.\n"
            "Si ese día no hubo mercado, se toma el último día hábil anterior (la celda lo indica).\n"
            "Fuente: Yahoo Finance.", 340, 120)
        ws.column_dimensions[get_column_letter(j)].width = hojas_series.ANCHO_PARTIDA
    for i, inf in enumerate(b.informes, start=f0):
        for j, fecha in enumerate((inf.fin, b.presentados.get(inf.doc)), start=primera):
            celda = ws.cell(row=i, column=j)
            celda.font, celda.alignment = hojas.fuente(), hojas.DERECHA
            precio, usada = b.precios.get(fecha, (None, None))
            if precio is None:
                continue
            celda.value, celda.number_format = precio, hojas.FMT_USD2
            if usada != fecha:
                celda.comment = hojas.comentario(f"El {fecha.strftime('%d/%m/%Y')} no hubo mercado: es el cierre del "
                                                 f"{usada.strftime('%d/%m/%Y')}.", 280, 60)


def _hoja_resumen(wb, b: _Bloque, modo: str):
    """Devuelve (hoja, fila del encabezado, última fila, [_Graficable])."""
    ws = hojas.nueva_hoja(wb, hojas.nombre_de_hoja(b.serie.clave, "Resumen"))
    con_meses = [t for t in ("ER", "EFE") if any(c.tipo == t for c in b.cols)]
    fijas = ["Fecha de cierre", "Informe", "Año fiscal", "Trimestre", "Fecha de presentación",
             *(_TITULO_MESES[t] for t in con_meses)]
    primera = len(fijas) + 1
    c_precios = primera + len(b.cols)
    ncol = c_precios - 1 + (2 if b.precios is not None else 0)
    periodo = ("el acumulado del año fiscal" if modo == "acumulado"
               else "el período más corto que presenta el informe (normalmente el trimestre)")
    hojas.titulo(ws, f"{b.serie.empresa} — Reporte resumen", [
        "Cifras en USD millones; utilidad por acción en USD; número de acciones en millones. "
        "Cada cifra figura tal como la presenta su informe. Celda vacía = el informe no presenta esa partida.",
        f"Balance: saldo a la fecha de cierre. Resultados y flujos de efectivo: en los 10-K, los doce meses; en "
        f"los 10-Q, {periodo}. Las columnas «Meses» indican cuántos meses cubre cada fila.",
        "Cada encabezado lleva un comentario con su nombre en español. Una celda con comentario indica una cifra "
        "que un informe posterior reexpresó."])
    cab, f0 = 7, 8
    f1 = cab + len(b.informes)
    grupos = hojas_series.grupos_de_partidas(b.cols, primera)
    if b.precios is not None:
        grupos.append(("Precio de la acción", "8E5A00", c_precios, ncol))
    hojas.franja_de_grupos(ws, cab - 1, grupos)
    for j, t in enumerate(fijas, start=1):
        ws.cell(row=cab, column=j, value=t)
        ws.column_dimensions[get_column_letter(j)].width = _ANCHO_FIJAS[t]
    matriz = []
    for i, inf in enumerate(b.informes, start=f0):
        meses = {t: _meses(b.serie, inf, t, modo) for t in series.TIPOS}
        matriz.append([series.celda_reportada(c, inf, meses[c.tipo], b.serie.informes) for c in b.cols])
        datos = [inf.fin, inf.formulario, inf.anio, _nombre_trimestre(inf), b.presentados.get(inf.doc),
                 *(meses[t] for t in con_meses)]
        for j, (t, valor) in enumerate(zip(fijas, datos, strict=True), start=1):
            celda = ws.cell(row=i, column=j, value=valor)
            celda.font = hojas.fuente()
            celda.alignment = hojas.CENTRO if t.startswith("Meses") else hojas.IZQUIERDA
            if t.startswith("Fecha"):
                celda.number_format = hojas.FMT_FECHA
    hojas_series.encabezar_partidas(ws, cab, primera, b.cols, con_seccion=False)
    hojas_series.escribir_partidas(ws, f0, primera, b.cols, matriz)
    if b.precios is not None:
        _escribir_precios(ws, f0, c_precios, b)
    hojas.encabezado(ws, cab, 1, ncol)
    ws.row_dimensions[cab].height = 62
    hojas.enmarcar(ws, f0, f1, ncol)
    ws.freeze_panes = ws.cell(row=f0, column=3).coordinate
    hojas.anadir_tabla(ws, hojas.nombre_de_tabla("Resumen", b.serie.clave), cab, f1, ncol)
    graficables = [_Graficable(f"{c.titulo} · {c.espanol}" if c.espanol else c.titulo, primera + k,
                               {"por_accion": "USD", "acciones": "millones de acciones"}.get(c.unidad, "USD millones"))
                   for k, c in enumerate(b.cols)]
    if b.precios is not None:
        graficables += [_Graficable(t, c_precios + k, "USD") for k, t in enumerate((T_CIERRE, T_PRESENTACION))]
    return ws, cab, f1, graficables


# --------------------------------------------------------------------------- hoja Gráficos

def _grafico(ws_datos, cab: int, f1: int, g: _Graficable) -> LineChart:
    grafico = LineChart()
    grafico.title = f"{g.titulo[:100]} ({g.medida})"
    grafico.title.overlay = False                  # el título va encima del gráfico, no sobre él
    grafico.height, grafico.width = 7.6, 16.5
    grafico.legend = None
    grafico.add_data(Reference(ws_datos, min_col=g.columna, min_row=cab, max_row=f1), titles_from_data=True)
    grafico.set_categories(Reference(ws_datos, min_col=1, min_row=cab + 1, max_row=f1))
    linea = grafico.series[0]
    linea.smooth = False
    linea.graphicalProperties.line.solidFill = hojas.AZUL
    linea.graphicalProperties.line.width = 22000
    linea.marker.symbol, linea.marker.size = "circle", 5
    linea.marker.graphicalProperties.solidFill = hojas.AZUL
    linea.marker.graphicalProperties.line.solidFill = hojas.AZUL
    grafico.x_axis = DateAxis(crossAx=100)
    grafico.x_axis.number_format = "mmm-yy"
    grafico.x_axis.majorTimeUnit = "months"
    grafico.x_axis.delete = False
    grafico.x_axis.tickLblPos = "low"              # las fechas abajo aunque haya valores negativos
    grafico.y_axis.crossAx = 500
    grafico.y_axis.delete = False
    grafico.y_axis.number_format = "#,##0.00" if g.medida == "USD" else "#,##0"
    return grafico


def _hoja_graficos(wb, serie: series.Serie, ws_datos, cab: int, f1: int, graficables: list):
    """Un gráfico de líneas por partida, dos por fila."""
    ws = hojas.nueva_hoja(wb, hojas.nombre_de_hoja(serie.clave, "Gráficos"), color=hojas_series.MORADO)
    notas = [f"Cada gráfico lee la hoja «{ws_datos.title}»: si cambias una cifra allí, el gráfico se actualiza. "
             "El eje horizontal es la fecha de cierre de cada informe."]
    if len(graficables) > MAX_GRAFICOS:
        notas.append(f"Se grafican las primeras {MAX_GRAFICOS} columnas del reporte.")
    hojas.titulo(ws, f"{serie.empresa} — Evolución de las partidas elegidas", notas)
    for n, g in enumerate(graficables[:MAX_GRAFICOS]):
        ws.add_chart(_grafico(ws_datos, cab, f1, g), f"{'A' if n % 2 == 0 else 'K'}{5 + (n // 2) * 16}")


# --------------------------------------------------------------------------- hoja Notas

def _otros_nombres(col: series.Columna) -> str | None:
    """Otros nombres de la partida, sin repetir los que solo cambian en lo que va entre paréntesis."""
    distintos = {series.normalizar_nombre(n): n for n in reversed(col.nombres)}      # gana el primero
    distintos.pop(series.normalizar_nombre(col.etiqueta), None)
    lista = [n if len(n) <= 90 else n[:87] + "…" for n in col.nombres if n in distintos.values()]
    if len(lista) > MAX_NOMBRES:
        lista = [*lista[:MAX_NOMBRES], f"(y {len(lista) - MAX_NOMBRES} más)"]
    return "; ".join(lista) or None


def _bloque_notas(ws, fila: int, titulo: str, nombre_tabla: str, registros: list) -> int:
    """Escribe un bloque con título y tabla; devuelve la fila siguiente libre."""
    ws.cell(row=fila, column=1, value=titulo).font = hojas.fuente(size=12, bold=True, color=hojas.AZUL)
    columnas, cab = list(registros[0]), fila + 1
    f1, ncol = cab + len(registros), len(columnas)
    for j, t in enumerate(columnas, start=1):
        ws.cell(row=cab, column=j, value=t)
    hojas.encabezado(ws, cab, 1, ncol)
    for i, r in enumerate(registros, start=cab + 1):
        for j, t in enumerate(columnas, start=1):
            celda = hojas.escribir(ws, i, j, r[t])
            celda.font, celda.alignment = hojas.fuente(), hojas.IZQUIERDA
            if t.startswith("Fecha"):
                celda.number_format = hojas.FMT_FECHA
            elif t == "Verificación":
                hojas.pintar_resultado(celda)
            elif t == "Dirección en la SEC" and celda.value:
                celda.hyperlink = Hyperlink(ref=celda.coordinate, target=celda.value)
                celda.font = hojas.fuente(color=hojas.AZUL_ENLACE, underline="single")
    hojas.enmarcar(ws, cab + 1, f1, ncol)
    hojas.anadir_tabla(ws, nombre_tabla, cab, f1, ncol)
    return f1 + 3


def _nota_informe(b: _Bloque, inf: series.Informe, doc) -> dict:
    correctas, por_revisar, con_error = doc.resumen_pruebas()
    return {"Empresa": b.serie.clave, "Informe": inf.formulario, "Año fiscal": inf.anio,
            "Trimestre": _nombre_trimestre(inf), "Fecha de cierre": inf.fin,
            "Fecha de presentación": b.presentados.get(inf.doc), "Verificación": inf.resultado or None,
            "Pruebas correctas": correctas, "Por revisar": por_revisar, "Con error": con_error,
            "Origen": "Descarga directa de la SEC" if doc.origen == "SEC" else "PDF",
            "Dirección en la SEC": doc.url_sec or None}


def _nota_columna(b: _Bloque, c: series.Columna) -> dict:
    return {"Empresa": b.serie.clave, "Columna": c.titulo, "Nombre en español": c.espanol or None,
            "Estado financiero": ESTADOS[c.tipo], "Unidad": hojas_series.UNIDADES[c.unidad],
            "Etiqueta oficial (XBRL)": ", ".join(c.etiquetas_xbrl) or None,
            "Otros nombres usados en los informes": _otros_nombres(c)}


def _hoja_notas(wb, bloques: list, docs: dict, modo: str, con_precios: bool, avisos: list):
    ws = hojas.nueva_hoja(wb, "Notas", color=hojas.GRIS_TEXTO)
    hojas.titulo(ws, "Notas del reporte", [
        "Unidad: USD millones (utilidad por acción en USD; número de acciones en millones).",
        f"Resultados y flujos de efectivo de los 10-Q: {MODOS[modo].lower()}. En los 10-K, los doce meses.",
        ("Precio de la acción: cierre ajustado por splits, de Yahoo Finance (fuente no oficial; conviene "
         "contrastar las cifras que vayas a publicar)." if con_precios else
         "Este reporte no incluye el precio de la acción."),
        *(f"Aviso: {a}" for a in avisos)])
    fila = _bloque_notas(ws, 6 + len(avisos), "Columnas del reporte", "NotasColumnas",
                         [_nota_columna(b, c) for b in bloques for c in b.cols])
    _bloque_notas(ws, fila, "Informes incluidos", "NotasInformes",
                  [_nota_informe(b, inf, docs[inf.doc]) for b in bloques for inf in b.informes])
    for j, ancho in enumerate((12, 46, 40, 30, 20, 46, 50, 14, 12, 12, 26, 70), start=1):
        ws.column_dimensions[get_column_letter(j)].width = ancho


# --------------------------------------------------------------------------- reporte

def _fechas_de_presentacion(docs: list, correo: str) -> dict:
    """{documento: fecha o None}.  Las de los informes leídos de un PDF se consultan a la SEC."""
    fechas = {}
    for d in docs:
        try:
            fechas[d.identificador] = edgar.fecha_presentacion(d, correo)
        except Exception:  # noqa: BLE001  (sin conexión, la columna queda vacía y se avisa)
            fechas[d.identificador] = None
    return fechas


def _consultar_precios(empresa: str, informes: list, presentados: dict, avisos: list) -> dict:
    try:
        return precios.precios_para(empresa, [f for i in informes for f in (i.fin, presentados.get(i.doc))])
    except Exception as e:  # noqa: BLE001  (el reporte se genera igual, con las columnas vacías)
        avisos.append(f"No se pudo obtener el precio de la acción de {empresa}: {e}.")
        return {}


def exportar(docs: list, ruta: str, elegidos, claves, modo: str = "acumulado", con_precios: bool = True,
             con_graficos: bool = True, correo: str = ""):
    """Escribe el reporte resumen.  Devuelve (ruta, avisos).

    docs      – todos los documentos cargados (los no elegidos solo sirven para detectar reexpresiones)
    elegidos  – identificadores de los informes que forman las filas
    claves    – claves de las partidas que forman las columnas (ver clave_partida)
    modo      – "acumulado" o "trimestre" (ver MODOS): qué período muestran los 10-Q
    """
    if modo not in MODOS:
        raise ValueError(f"modo desconocido: {modo}")
    docs, elegidos, claves = excel.sin_repetidos(docs), set(elegidos), set(claves)
    if not elegidos or not claves:
        raise ValueError("Elige al menos un informe y una partida.")
    if not ruta.lower().endswith(".xlsx"):
        ruta += ".xlsx"
    avisos = []
    presentados = _fechas_de_presentacion([d for d in docs if d.identificador in elegidos], correo)
    sin_fecha = sum(f is None for f in presentados.values())
    if sin_fecha:
        avisos.append(f"No se obtuvo la fecha de presentación de {sin_fecha} informe(s).")
    wb = Workbook()
    del wb[wb.sheetnames[0]]
    bloques = []
    for serie in preparar(docs):
        informes = [i for i in serie.informes if i.doc in elegidos]
        cols = [c for c in serie.columnas if clave_partida(c) in claves and any(map(c.tiene_dato_propio, informes))]
        if not cols:
            continue
        cotizaciones = _consultar_precios(serie.clave, informes, presentados, avisos) if con_precios else None
        bloque = _Bloque(serie, informes, cols, presentados, cotizaciones)
        ws, cab, f1, graficables = _hoja_resumen(wb, bloque, modo)
        if con_graficos and len(informes) >= 2:
            _hoja_graficos(wb, serie, ws, cab, f1, graficables)
        bloques.append(bloque)
    if not bloques:
        raise ValueError("Ninguno de los informes elegidos presenta las partidas elegidas.")
    _hoja_notas(wb, bloques, {d.identificador: d for d in docs}, modo, con_precios, avisos)
    wb.active = 0
    hojas.guardar(wb, ruta)
    return ruta, avisos
