"""Hojas de Excel de las series de tiempo: «Trimestral», «Anual», «Indicadores» y «Diccionario».

Las funciones `grupos_de_partidas`, `encabezar_partidas` y `escribir_partidas`
las comparte el reporte resumen (resumen.py).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from openpyxl.utils import get_column_letter

from . import hojas
from .modelos import ESTADOS
from .series import EFECTIVO_FINAL, EFECTIVO_INICIAL, FIJAS_ANUAL, FIJAS_TRIMESTRAL, TIPOS, Informe, Serie, construir

H_DICCIONARIO = "Diccionario"
MORADO = "6A1B9A"                     # pestañas de las hojas de series
_COLOR_GRUPO = {"ER": "2E7D32", "ESF": hojas.AZUL, "EFE": "00838F"}
_PREFIJOS_TABLA = ("Trim_", "Anual_", "IndTrim_", "IndAnual_", "Diccionario")     # tablas que crea este módulo
UNIDADES = {"monetario": "USD millones", "por_accion": "USD por acción", "acciones": "Millones de acciones"}
_ANCHO_FIJAS = {"Fecha de cierre": 13, "Informe": 12, "Año fiscal": 10, "Trimestre": 14, "Verificación": 14,
                "Cifras calculadas": 40}
ANCHO_PARTIDA = 19


# --------------------------------------------------------------------------- partidas en columnas

def grupos_de_partidas(cols: list, primera: int) -> list:
    """Franjas «Estado de resultados», «Estado de situación financiera»… para `hojas.franja_de_grupos`.

    Las primeras columnas (hasta `primera`) identifican el informe.
    """
    grupos = [("Informe", hojas.GRIS_TEXTO, 1, primera - 1)]
    for tipo in TIPOS:
        n = sum(1 for c in cols if c.tipo == tipo)
        if n:
            grupos.append((ESTADOS[tipo], _COLOR_GRUPO[tipo], primera, primera + n - 1))
            primera += n
    return grupos


def encabezar_partidas(ws, cab: int, primera: int, cols: list, con_seccion: bool = True):
    """Encabezados en inglés, cada uno con un comentario: nombre en español, estado y unidad."""
    for j, col in enumerate(cols, start=primera):
        celda = hojas.escribir(ws, cab, j, col.titulo)
        seccion = f" · Sección: {col.seccion}" if con_seccion and col.seccion else ""
        lineas = [col.espanol or "Sin traducción definida: partida propia de la empresa.", ESTADOS[col.tipo] + seccion]
        if col.unidad != "monetario":
            lineas.append("Unidad: " + {"por_accion": "USD por acción", "acciones": "millones de acciones"}[col.unidad])
        celda.comment = hojas.comentario("\n".join(lineas))
        ws.column_dimensions[get_column_letter(j)].width = ANCHO_PARTIDA


def _formato(unidad: str, valores: list) -> str:
    """Formato de la columna: con decimales solo si alguna cifra los necesita."""
    if unidad == "por_accion":
        return hojas.FMT_USD2
    enteros = all(abs(v - round(v)) < 1e-6 for v in valores)
    if unidad == "acciones":
        return hojas.FMT_NUM if enteros else hojas.FMT_NUM2
    return hojas.FMT_USD if enteros else hojas.FMT_USD2


def escribir_partidas(ws, f0: int, primera: int, cols: list, matriz: list):
    """Escribe las cifras: `matriz` es una lista de filas y cada fila una lista de `Celda` (una por columna)."""
    for k, col in enumerate(cols):
        formato = _formato(col.unidad, [fila[k].valor for fila in matriz if fila[k].valor is not None])
        for i, fila in enumerate(matriz, start=f0):
            dato, celda = fila[k], ws.cell(row=i, column=primera + k)
            celda.alignment = hojas.DERECHA
            celda.font = hojas.fuente(italic=True, color="1F4E79") if dato.calculada else hojas.fuente()
            if dato.valor is None:
                continue
            celda.value, celda.number_format = dato.valor, formato
            if dato.comentario:
                celda.comment = hojas.comentario(dato.comentario, 300, 90)


# --------------------------------------------------------------------------- series trimestral y anual

@dataclass
class _Origen:
    """Dónde quedó escrita una serie, para que las fórmulas de los indicadores la lean."""
    hoja: str
    primera_fila: int
    letras: dict                # índice de la partida en la serie -> letra de su columna


def _hoja_serie(wb, serie: Serie, anual: bool, posicion: int) -> _Origen:
    filas, fijas = (serie.anual, FIJAS_ANUAL) if anual else (serie.trimestral, FIJAS_TRIMESTRAL)
    ws = hojas.nueva_hoja(wb, hojas.nombre_de_hoja(serie.clave, "Anual" if anual else "Trimestral"), posicion, MORADO)
    visibles = [k for k in range(len(serie.columnas)) if any(f.celdas[k].valor is not None for f in filas)]
    cols = [serie.columnas[k] for k in visibles]
    primera, ncol = len(fijas) + 1, len(fijas) + len(cols)
    periodo = ("los doce meses del año fiscal. " if anual else
               "trimestre aislado (las cifras en cursiva se calcularon restando el acumulado anterior; "
               "el cuarto trimestre = año − nueve meses). ")
    hojas.titulo(ws, f"{serie.empresa} — Serie {'anual' if anual else 'trimestral'}", [
        "Cifras en USD millones; utilidad por acción en USD; número de acciones en millones. "
        f"Resultados y flujos de efectivo: {periodo}"
        "Balance: saldo a la fecha de cierre. Celda vacía = el informe no presenta esa partida.",
        "Cada encabezado lleva un comentario con su nombre en español. Una celda con comentario indica "
        "una cifra que un informe posterior reexpresó."])
    cab, f0 = 6, 7
    f1 = cab + len(filas)
    hojas.franja_de_grupos(ws, cab - 1, grupos_de_partidas(cols, primera))
    for j, t in enumerate(fijas, start=1):
        ws.cell(row=cab, column=j, value=t)
        ws.column_dimensions[get_column_letter(j)].width = _ANCHO_FIJAS[t]
    encabezar_partidas(ws, cab, primera, cols)
    hojas.encabezado(ws, cab, 1, ncol)
    ws.row_dimensions[cab].height = 62
    for i, fila in enumerate(filas, start=f0):
        inf = fila.informe
        datos = {"Fecha de cierre": inf.fin, "Informe": inf.nombre, "Año fiscal": inf.anio,
                 "Trimestre": f"Q{inf.trimestre}" if inf.trimestre else "", "Verificación": inf.resultado or None,
                 "Cifras calculadas": fila.nota}
        for j, t in enumerate(fijas, start=1):
            celda = ws.cell(row=i, column=j, value=datos[t])
            celda.font, celda.alignment = hojas.fuente(), hojas.IZQUIERDA
            if t == "Fecha de cierre":
                celda.number_format = hojas.FMT_FECHA
            elif t == "Verificación":
                hojas.pintar_resultado(celda)
    escribir_partidas(ws, f0, primera, cols, [[f.celdas[k] for k in visibles] for f in filas])
    hojas.enmarcar(ws, f0, f1, ncol)
    ws.freeze_panes = ws.cell(row=f0, column=3).coordinate
    hojas.anadir_tabla(ws, hojas.nombre_de_tabla("Anual" if anual else "Trim", serie.clave), cab, f1, ncol)
    return _Origen(ws.title, f0, {k: get_column_letter(primera + j) for j, k in enumerate(visibles)})


# --------------------------------------------------------------------------- indicadores

@dataclass
class _Indicador:
    """Un indicador y su fórmula de Excel.

    `formula` recibe dos funciones que traducen una partida a la dirección de su celda: la del
    período de la fila y la del mismo período del año anterior (None si no está en la serie).
    """
    nombre: str
    formato: str
    explicacion: str
    partidas: tuple             # índices de las partidas que usa
    formula: Callable


def _razon(a: int, b: int) -> Callable:
    """a / b; vacío si falta alguna cifra o el divisor es cero."""
    return lambda r, _: f'=IF(OR({r(a)}="",{r(b)}="",{r(b)}=0),"",{r(a)}/{r(b)})'


def _variacion(a: int) -> Callable:
    return lambda r, p: (None if p is None else
                         f'=IF(OR({r(a)}="",{p(a)}="",{p(a)}=0),"",({r(a)}-{p(a)})/ABS({p(a)}))')


def _indicadores(serie: Serie, anual: bool) -> list:
    """Indicadores que se pueden calcular con las partidas que presenta la empresa."""
    def partida(*cuentas) -> int | None:
        return next((k for e in cuentas for k, c in enumerate(serie.columnas) if c.estandar == e), None)

    def nombre(k):
        return f"«{serie.columnas[k].titulo}»"

    ingresos, bruta, operativa, neta = map(partida, (
        "Ingresos totales", "Utilidad bruta", "Utilidad operativa", "Utilidad neta"))
    activo_corriente, pasivo_corriente, activo, pasivo = map(partida, (
        "Total activo corriente", "Total pasivo corriente", "Total activo", "Total pasivo"))
    patrimonio = partida("Total patrimonio", "Total patrimonio atribuible a accionistas")
    operacion = partida("Flujo de efectivo de actividades de operación")
    capex = partida("Inversiones en propiedades, planta y equipo (CapEx)")
    lista = []

    def anadir(titulo, formato, partidas, formula, explicacion=None):
        if None not in partidas:
            lista.append(_Indicador(titulo, formato, explicacion() if explicacion else
                                    f"{nombre(partidas[0])} ÷ {nombre(partidas[1])}", partidas, formula))

    anadir("Margen bruto", "0.0%", (bruta, ingresos), _razon(bruta, ingresos))
    anadir("Margen operativo", "0.0%", (operativa, ingresos), _razon(operativa, ingresos))
    anadir("Margen neto", "0.0%", (neta, ingresos), _razon(neta, ingresos))
    anadir("Liquidez corriente", "0.00", (activo_corriente, pasivo_corriente),
           _razon(activo_corriente, pasivo_corriente))
    if pasivo is not None:
        anadir("Endeudamiento (pasivo ÷ activo)", "0.0%", (pasivo, activo), _razon(pasivo, activo))
    else:
        anadir("Endeudamiento (pasivo ÷ activo)", "0.0%", (activo, patrimonio),
               lambda r, _: f'=IF(OR({r(activo)}="",{r(patrimonio)}="",{r(activo)}=0),"",'
                            f'({r(activo)}-{r(patrimonio)})/{r(activo)})',
               lambda: f"({nombre(activo)} − {nombre(patrimonio)}) ÷ {nombre(activo)}. La empresa no presenta "
                       "el total del pasivo: se obtiene restando el patrimonio al activo.")
    if anual:
        anadir("ROE (utilidad neta ÷ patrimonio)", "0.0%", (neta, patrimonio), _razon(neta, patrimonio),
               lambda: f"{nombre(neta)} ÷ {nombre(patrimonio)} (patrimonio al cierre del año)")
        anadir("ROA (utilidad neta ÷ activo)", "0.0%", (neta, activo), _razon(neta, activo),
               lambda: f"{nombre(neta)} ÷ {nombre(activo)} (activo al cierre del año)")
    anadir("Flujo de caja libre (USD millones)", hojas.FMT_USD, (operacion, capex),
           lambda r, _: f'=IF(OR({r(operacion)}="",{r(capex)}=""),"",{r(operacion)}-ABS({r(capex)}))',
           lambda: f"{nombre(operacion)} − valor absoluto de {nombre(capex)}")
    base = "del año anterior" if anual else "del mismo trimestre del año anterior"
    anadir("Variación de ingresos", "0.0%", (ingresos,), _variacion(ingresos),
           lambda: f"Cambio de {nombre(ingresos)} respecto {base}")
    anadir("Variación de utilidad neta", "0.0%", (neta,), _variacion(neta),
           lambda: f"Cambio de {nombre(neta)} respecto {base}, sobre el valor absoluto de la base")
    return lista


def _fila_anio_anterior(filas: list, inf: Informe) -> int | None:
    """Posición en la serie del mismo período del año anterior."""
    return next((n for n, f in enumerate(filas) if f.informe.anio and inf.anio
                 and f.informe.anio == inf.anio - 1 and f.informe.trimestre == inf.trimestre), None)


def _bloque_indicadores(ws, fila: int, serie: Serie, anual: bool, origen: _Origen) -> tuple:
    """Escribe una tabla de indicadores a partir de `fila`.  Devuelve (siguiente fila libre, columnas usadas)."""
    datos = serie.anual if anual else serie.trimestral
    indicadores = [i for i in _indicadores(serie, anual) if all(k in origen.letras for k in i.partidas)]
    if not datos or not indicadores:
        return fila, 0
    fijas = FIJAS_TRIMESTRAL[:3] if anual else FIJAS_TRIMESTRAL[:4]
    ws.cell(row=fila, column=1, value="Indicadores anuales" if anual else "Indicadores trimestrales").font = \
        hojas.fuente(size=12, bold=True, color=hojas.AZUL)
    cab, f0 = fila + 1, fila + 2
    f1, ncol = cab + len(datos), len(fijas) + len(indicadores)
    for j, t in enumerate(fijas, start=1):
        ws.cell(row=cab, column=j, value=t)
    for j, indicador in enumerate(indicadores, start=len(fijas) + 1):
        celda = ws.cell(row=cab, column=j, value=indicador.nombre)
        celda.comment = hojas.comentario(f"{indicador.explicacion}\nFuente: hoja «{origen.hoja}».", 340, 110)
    hojas.encabezado(ws, cab, 1, ncol)
    ws.row_dimensions[cab].height = 46

    def direcciones(n):
        """Función partida -> celda de la fila n de la serie."""
        return lambda k: f"'{origen.hoja}'!{origen.letras[k]}{origen.primera_fila + n}"

    for n, f in enumerate(datos):
        previa = _fila_anio_anterior(datos, f.informe)
        for j in range(1, len(fijas) + 1):
            celda = ws.cell(row=f0 + n, column=j,
                            value=f"='{origen.hoja}'!{get_column_letter(j)}{origen.primera_fila + n}")
            celda.font, celda.alignment = hojas.fuente(), hojas.IZQUIERDA
            if j == 1:
                celda.number_format = hojas.FMT_FECHA
        for j, indicador in enumerate(indicadores, start=len(fijas) + 1):
            celda = ws.cell(row=f0 + n, column=j, value=indicador.formula(
                direcciones(n), direcciones(previa) if previa is not None else None))
            celda.font, celda.alignment, celda.number_format = hojas.fuente(), hojas.DERECHA, indicador.formato
    hojas.enmarcar(ws, f0, f1, ncol)
    hojas.anadir_tabla(ws, hojas.nombre_de_tabla("IndAnual" if anual else "IndTrim", serie.clave), cab, f1, ncol)
    return f1 + 3, ncol


def _hoja_indicadores(wb, serie: Serie, trimestral: _Origen, anual: _Origen | None, posicion: int):
    ws = hojas.nueva_hoja(wb, hojas.nombre_de_hoja(serie.clave, "Indicadores"), posicion, MORADO)
    hojas.titulo(ws, f"{serie.empresa} — Indicadores", [
        "Todas las cifras son fórmulas que leen las hojas de la serie: puedes verlas, cambiarlas o añadir "
        "las tuyas. Cada encabezado lleva un comentario con su cálculo. Si ordenas la hoja de la serie, "
        "las fórmulas siguen leyendo la misma posición de fila."])
    fila, columnas = 4, 0
    for es_anual, origen in ((True, anual), (False, trimestral)):
        if origen is not None:
            fila, usadas = _bloque_indicadores(ws, fila, serie, es_anual, origen)
            columnas = max(columnas, usadas)
    for j in range(1, columnas + 1):
        ws.column_dimensions[get_column_letter(j)].width = 14 if j <= 4 else 20
    ws.freeze_panes = "C4"


# --------------------------------------------------------------------------- diccionario

COLS_DICCIONARIO = ["Empresa", "Estado financiero", "Columna", "Nombre en español", "Sección en el informe", "Unidad",
                    "Etiqueta oficial (XBRL)", "Otros nombres usados en los informes", "Trimestres con dato",
                    "Años con dato", "Cuarto trimestre"]


def _cuarto_trimestre(col) -> str:
    """Cómo se obtiene la cifra del cuarto trimestre en la serie trimestral."""
    if col.tipo == "ESF" or col.estandar == EFECTIVO_FINAL:
        return "Saldo al cierre (no se calcula)"
    if col.estandar == EFECTIVO_INICIAL:
        return "Efectivo final del trimestre anterior"
    if col.unidad != "monetario":
        return "Queda vacío: por acción y n.º de acciones no se pueden restar"
    return "Año − nueve meses"


def _diccionario(lista_series: list) -> list:
    return [{
        "Empresa": s.clave, "Estado financiero": ESTADOS[c.tipo], "Columna": c.titulo,
        "Nombre en español": c.espanol or None, "Sección en el informe": c.seccion or None,
        "Unidad": UNIDADES[c.unidad], "Etiqueta oficial (XBRL)": ", ".join(c.etiquetas_xbrl) or None,
        "Otros nombres usados en los informes": "; ".join(n for n in c.nombres if n != c.etiqueta) or None,
        "Trimestres con dato": sum(1 for f in s.trimestral if f.celdas[k].valor is not None),
        "Años con dato": sum(1 for f in s.anual if f.celdas[k].valor is not None),
        "Cuarto trimestre": _cuarto_trimestre(c),
    } for s in lista_series for k, c in enumerate(s.columnas)]


def _borrar_hojas_previas(wb):
    """Quita las hojas de una exportación anterior.

    Se reconocen por sus tablas y no por su nombre: en el Excel maestro el usuario puede tener
    hojas propias llamadas, por ejemplo, «Resumen Anual».
    """
    for ws in list(wb.worksheets):
        if any(nombre.startswith(_PREFIJOS_TABLA) for nombre in ws.tables):
            wb.remove(ws)


def escribir(wb, bd: list, lista_docs: list, posicion: int):
    """Crea las hojas de series e indicadores de cada empresa y el diccionario, desde `posicion`."""
    _borrar_hojas_previas(wb)
    lista_series = construir(bd, lista_docs)
    for serie in lista_series:
        trimestral = _hoja_serie(wb, serie, False, posicion)
        anual = _hoja_serie(wb, serie, True, posicion + 1) if serie.anual else None
        posicion += 2 if anual else 1
        _hoja_indicadores(wb, serie, trimestral, anual, posicion)
        posicion += 1
    if lista_series:
        hojas.hoja_tabla(wb, H_DICCIONARIO, COLS_DICCIONARIO, _diccionario(lista_series), posicion,
                         numericas={"Trimestres con dato", "Años con dato"},
                         anchos={3: 52, 4: 44, 5: 40, 7: 44, 8: 52, 11: 44}, nombre_tabla="Diccionario")
