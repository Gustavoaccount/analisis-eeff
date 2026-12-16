"""Generación del libro de Excel.

Hojas que produce:
  * Documentos     – un renglón por informe cargado, con su semáforo.
  * Base de datos  – una fila por dato (formato "largo"), lista para tablas
                     dinámicas, Power Query y cruces con otras fuentes.
  * Verificación   – el detalle de cada prueba realizada.
  * Por empresa: serie trimestral, serie anual e indicadores (ver series.py y hojas_series.py),
    más una hoja Diccionario con el significado de cada columna.
  * Una hoja por cada estado financiero de cada informe, tal como se presenta.

Todos los importes se escriben como números reales con formato de contabilidad.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

from . import hojas, hojas_series
from .modelos import ESTADOS, Documento, EstadoFinanciero

H_DOCS, H_BD, H_VERIF = "Documentos", "Base de datos", "Verificación"

COLS_BD = [
    "Empresa", "Ticker", "Formulario", "Documento", "Estado financiero", "Sección",
    "Cuenta (original)", "Cuenta estándar", "Período", "Tipo de período", "Meses",
    "Fecha de cierre", "Año", "Valor reportado", "Unidad", "Valor completo (sin escala)",
    "Origen", "Verificación SEC", "Etiqueta XBRL", "Nota", "Archivo", "Página", "Orden", "Desglose",
]
COLS_VERIF = ["Documento", "Estado financiero", "Prueba", "Período", "Valor esperado",
              "Valor obtenido", "Diferencia", "Resultado", "Detalle"]
COLS_DOCS = ["Documento", "Empresa", "Ticker", "Formulario", "Fin del período", "Archivo", "Origen",
             "Estados extraídos", "Datos extraídos", "Pruebas correctas", "Pruebas por revisar",
             "Pruebas con error", "Cifras confirmadas SEC", "% confirmado SEC", "Resultado",
             "Fuente de verificación SEC", "Dirección en la SEC", "Fecha de carga", "Observaciones",
             "Año fiscal", "Período fiscal", "Fecha de presentación"]

TEXTO_SEC = {"coincide": "Coincide", "diferencia": "Diferencia", "no_disponible": "Sin dato comparable", "": ""}
_COLOR_PESTANA = {"ER": "2E7D32", "ERI": "558B2F", "ESF": hojas.AZUL, "EFE": "00838F"}
TEXTO_RES = {"ok": "✔ Correcto", "revisar": "⚠ Revisar", "error": "✖ Error"}


# --------------------------------------------------------------------------- registros

def _nota_ajuste(fila, c, v) -> str:
    """Aclaración para las cifras que se ajustaron al informe impreso (ver impreso.py)."""
    original = fila.signo_sec.get(c)
    if not original:
        return fila.nota
    if v == -original:
        return "Signo según el informe impreso (los datos de la SEC lo traen con el signo contrario)"
    if v == 0:
        return f"El estado impreso muestra un guion (los datos de la SEC traen {original:,.0f}, de una nota)"
    return ""


def registros_de_documento(doc: Documento) -> list:
    """Convierte un documento en filas de la base de datos (una por dato)."""
    regs = []
    de_sec = doc.origen == "SEC"
    origen = "Descargado de la SEC" if de_sec else "Extraído"
    for est in doc.estados:
        for orden, fila in enumerate(est.filas_datos(), start=1):
            unidad = fila.nombre_unidad(est)
            mult = fila.multiplicador(est)
            for c, v in enumerate(fila.valores):
                if v is None or c >= len(est.periodos):
                    continue
                per = est.periodos[c]
                regs.append({
                    "Empresa": doc.empresa, "Ticker": doc.ticker, "Formulario": doc.formulario,
                    "Documento": doc.identificador, "Estado financiero": est.nombre,
                    "Sección": fila.seccion, "Cuenta (original)": fila.etiqueta,
                    "Cuenta estándar": fila.estandar, "Período": per.etiqueta,
                    "Tipo de período": per.tipo, "Meses": per.meses, "Fecha de cierre": per.fin,
                    "Año": per.fin.year if per.fin else None, "Valor reportado": v, "Unidad": unidad,
                    "Valor completo (sin escala)": v * mult,
                    "Origen": origen + (" (editado a mano)" if c in fila.editadas else ""),
                    "Verificación SEC": TEXTO_SEC.get(fila.sec[c] if c < len(fila.sec) else "", ""),
                    "Etiqueta XBRL": fila.etiqueta_xbrl[c] if c < len(fila.etiqueta_xbrl) else "",
                    "Nota": _nota_ajuste(fila, c, v),
                    "Archivo": doc.archivo,
                    "Página": None if de_sec else fila.pagina + 1, "Orden": orden,
                    # línea de un desglose por segmento o producto: no es una partida del estado
                    "Desglose": "Sí" if fila.desglose else None,
                })
    return regs


def _clave(r: dict):
    return (r.get("Ticker") or r.get("Empresa"), r.get("Estado financiero"), r.get("Sección") or "",
            r.get("Cuenta (original)"), r.get("Fecha de cierre"), r.get("Meses"))


def _es_propio(r: dict) -> bool:
    """¿El dato es del período que cierra su propio informe (y no un comparativo)?"""
    fecha = r.get("Fecha de cierre")
    return bool(fecha) and str(r.get("Documento") or "").endswith(fecha.strftime("%Y-%m-%d"))


def combinar(existentes: list, nuevos: list) -> list:
    """Une los datos nuevos con los existentes sin duplicar.

    Un 10-K repite los años anteriores.  Si el dato ya existe con el mismo
    valor, no se repite; si el valor es distinto (posible reexpresión), se
    conservan ambos y se anota la diferencia.
    """
    docs_nuevos = {r["Documento"] for r in nuevos}
    base = [r for r in existentes
            if r.get("Documento") not in docs_nuevos and not str(r.get("Origen", "")).startswith("Calculado")]
    indice = {}
    for r in base:
        indice.setdefault(_clave(r), r)
    sobran = set()
    for r in nuevos:
        previo = indice.setdefault(_clave(r), r)
        if previo is r or previo.get("Documento") == r.get("Documento"):
            base.append(r)             # dato nuevo, o cuenta repetida dentro del mismo estado
        elif abs(previo["Valor reportado"] - r["Valor reportado"]) > 1e-6:
            base.append({**r, "Nota": f"Valor distinto al de {previo['Documento']} (posible reexpresión)"})
        elif _es_propio(r) and not _es_propio(previo):
            # mismo dato en dos informes: se conserva el del informe al que pertenece el período,
            # no el que lo repite como comparativo
            sobran.add(id(previo))
            indice[_clave(r)] = r
            base.append(r)
    return [r for r in base if id(r) not in sobran]


_ESTADOS_FLUJO = {ESTADOS["ER"], ESTADOS["ERI"], ESTADOS["EFE"]}
_NO_RESTAR = {"Efectivo al inicio del período", "Efectivo al final del período"}


def _se_puede_restar(r: dict) -> bool:
    """Solo importes de resultados y flujos: ni saldos, ni datos por acción, ni cifras reexpresadas."""
    unidad = str(r.get("Unidad") or "")
    return bool(r.get("Estado financiero") in _ESTADOS_FLUJO
                and unidad.startswith("USD") and unidad != "USD por acción"
                and r.get("Cuenta estándar") not in _NO_RESTAR
                and r.get("Fecha de cierre") and r.get("Meses") and not r.get("Desglose")
                and "reexpresión" not in str(r.get("Nota") or ""))


def _escala(r: dict) -> float | None:
    return r["Valor completo (sin escala)"] / r["Valor reportado"] if r["Valor reportado"] else None


def _restar(r: dict, previo: dict) -> dict:
    """Registro del trimestre aislado: acumulado `r` menos el acumulado anterior `previo`."""
    fin, meses = r["Fecha de cierre"], int(r["Meses"])
    valor = r["Valor reportado"] - previo["Valor reportado"]
    nota = f"{meses}M ({r['Documento']}) − {meses - 3}M ({previo['Documento']})"
    return {**r, "Período": f"3M al {fin.strftime('%d/%m/%Y')}", "Tipo de período": "Trimestre (calculado)",
            "Meses": 3, "Valor reportado": round(valor, 4),
            "Valor completo (sin escala)": round(valor * (_escala(r) or _escala(previo) or 1), 4),
            "Origen": "Calculado", "Verificación SEC": "", "Etiqueta XBRL": "", "Página": None,
            "Nota": f"{nota}. {r['Nota']}" if r.get("Nota") else nota}


def calcular_trimestres(registros: list) -> list:
    """Trimestres aislados que ningún informe trae: 12M − 9M, 9M − 6M y 6M − 3M."""
    cuentas = {}                      # cuenta de una empresa -> {(cierre, meses): registro}
    for r in filter(_se_puede_restar, registros):
        cuenta = (r.get("Ticker") or r.get("Empresa"), r["Estado financiero"], r.get("Sección") or "",
                  r["Cuenta (original)"])
        cuentas.setdefault(cuenta, {}).setdefault((r["Fecha de cierre"], int(r["Meses"])), r)
    calculados = []
    for periodos in cuentas.values():
        for (fin, meses), r in periodos.items():
            if meses not in (6, 9, 12) or (fin, 3) in periodos:
                continue
            previo = next((p for (f2, m2), p in periodos.items()
                           if m2 == meses - 3 and 75 <= (fin - f2).days <= 105), None)
            if previo is not None:
                calculados.append(_restar(r, previo))
    return calculados


def registros_de_pruebas(doc: Documento) -> list:
    return [{
        "Documento": doc.identificador, "Estado financiero": p.estado, "Prueba": p.nombre,
        "Período": p.periodo, "Valor esperado": p.esperado, "Valor obtenido": p.obtenido,
        "Diferencia": p.diferencia, "Resultado": TEXTO_RES[p.resultado], "Detalle": p.detalle,
    } for p in doc.pruebas]


def registro_de_documento(doc: Documento) -> dict:
    ok, rev, err = doc.resumen_pruebas()
    coinc, _, _, total = doc.resumen_sec()
    obs = list(doc.avisos) + [a for e in doc.estados for a in e.avisos]
    if doc.no_incluidos:
        obs.append("No incluido en esta versión: " + ", ".join(doc.no_incluidos))
    if doc.error:
        obs.insert(0, doc.error)
    return {
        "Documento": doc.identificador, "Empresa": doc.empresa, "Ticker": doc.ticker,
        "Formulario": doc.formulario, "Fin del período": doc.fin_periodo, "Archivo": doc.archivo,
        "Origen": "Descarga directa de la SEC" if doc.origen == "SEC" else "PDF",
        "Estados extraídos": ", ".join(e.nombre for e in doc.estados),
        "Datos extraídos": total, "Pruebas correctas": ok, "Pruebas por revisar": rev,
        "Pruebas con error": err, "Cifras confirmadas SEC": coinc if doc.fuente_sec else None,
        "% confirmado SEC": (coinc / total) if (doc.fuente_sec and total) else None,
        "Resultado": TEXTO_RES[doc.semaforo()], "Fuente de verificación SEC": doc.fuente_sec or "No se consultó",
        "Dirección en la SEC": doc.url_sec, "Fecha de carga": dt.datetime.now().replace(microsecond=0),
        "Observaciones": " | ".join(obs),
        "Año fiscal": doc.anio_fiscal, "Período fiscal": doc.periodo_fiscal or None,
        "Fecha de presentación": doc.presentado,
    }


# --------------------------------------------------------------------------- hojas

def _formatos_bd(ws, columnas, registros):
    for i, r in enumerate(registros, start=2):
        for nombre in ("Valor reportado", "Valor completo (sin escala)"):
            celda = ws.cell(row=i, column=columnas.index(nombre) + 1)
            celda.number_format = hojas.formato_de(str(r.get("Unidad") or ""), r.get(nombre))
        if r.get("Verificación SEC") == "Diferencia":
            ws.cell(row=i, column=columnas.index("Verificación SEC") + 1).fill = hojas.relleno(hojas.ROJO_CLARO)


# columnas de las hojas Documentos y Verificación que no llevan el formato general
_FORMATOS = {"Valor esperado": hojas.FMT_NUM2, "Valor obtenido": hojas.FMT_NUM2, "Diferencia": hojas.FMT_NUM2,
             "% confirmado SEC": "0%", "Datos extraídos": "#,##0", "Pruebas correctas": "#,##0",
             "Pruebas por revisar": "#,##0", "Pruebas con error": "#,##0", "Cifras confirmadas SEC": "#,##0"}


def _formatos_resultado(ws, columnas, registros):
    for i in range(2, len(registros) + 2):
        hojas.pintar_resultado(ws.cell(row=i, column=columnas.index("Resultado") + 1))
        for j, columna in enumerate(columnas, start=1):
            if columna in _FORMATOS:
                ws.cell(row=i, column=j).number_format = _FORMATOS[columna]


def nombre_hoja(doc: Documento, est: EstadoFinanciero) -> str:
    return hojas.nombre_de_hoja(doc.identificador, est.tipo)


def _resultado_sec(fila) -> str | None:
    """Resumen de la comparación con la SEC de toda la fila."""
    estados = {s for s, v in zip(fila.sec, fila.valores, strict=False) if v is not None}
    if not any(estados):
        return None
    if "diferencia" in estados:
        return "Diferencia"
    if "coincide" in estados:
        return "Coincide" if len(estados) == 1 else "Coincide en parte"
    return "Sin dato comparable"


def _fuente_del_estado(doc: Documento, est: EstadoFinanciero) -> str:
    if doc.origen == "SEC":
        return f"Fuente: datos estructurados de la SEC (EDGAR)  ·  {est.url or doc.url_sec}"
    paginas = ", ".join(str(p + 1) for p in est.paginas)
    return f"Fuente: {doc.archivo}, página {paginas}" + (f"  ·  {doc.url_sec}" if doc.url_sec else "")


def _hoja_estado(wb, doc: Documento, est: EstadoFinanciero):
    """Hoja con el estado financiero tal como se presenta en el informe."""
    ws = hojas.nueva_hoja(wb, nombre_hoja(doc, est), color=_COLOR_PESTANA.get(est.tipo, hojas.AZUL))
    cierre = doc.fin_periodo.strftime("%d/%m/%Y") if doc.fin_periodo else "—"
    hojas.titulo(ws, f"{doc.empresa} — {est.nombre}", [
        f"{est.titulo}  ·  Formulario {doc.formulario}  ·  Período cerrado el {cierre}",
        "Unidades: " + (est.texto_unidades or "no indicadas"), _fuente_del_estado(doc, est)])
    titulos = ["Cuenta (original)", "Cuenta estándar", *(p.etiqueta for p in est.periodos), "Unidad",
               "Verificación SEC"]
    cab, f0, ncol = 6, 7, len(titulos)
    c_unidad, c_sec = ncol - 1, ncol
    f1 = cab + max(len(est.filas), 1)
    for j, t in enumerate(titulos, start=1):
        ws.cell(row=cab, column=j, value=t)
    hojas.encabezado(ws, cab, 1, ncol)
    for i, fila in enumerate(est.filas, start=f0):
        for j in range(1, ncol + 1):
            celda = ws.cell(row=i, column=j)
            celda.font = hojas.fuente(bold=fila.es_seccion or fila.es_total)
            celda.alignment = hojas.DERECHA if 3 <= j < c_unidad else hojas.IZQUIERDA
            if fila.es_seccion:
                celda.fill = hojas.relleno(hojas.AZUL_CLARO)
        hojas.escribir(ws, i, 1, fila.etiqueta).alignment = hojas.Alignment(
            horizontal="left", vertical="center", indent=fila.nivel, wrap_text=True)
        hojas.escribir(ws, i, 2, fila.estandar or None)
        if fila.es_seccion:
            continue
        unidad = fila.nombre_unidad(est)
        for c, v in enumerate(fila.valores):
            if v is None:
                continue
            celda = hojas.escribir(ws, i, 3 + c, v)
            celda.number_format = hojas.formato_de(unidad, v)
            if c < len(fila.sec) and fila.sec[c] == "diferencia":
                celda.fill = hojas.relleno(hojas.ROJO_CLARO)
        hojas.escribir(ws, i, c_unidad, unidad)
        hojas.escribir(ws, i, c_sec, _resultado_sec(fila))
    hojas.enmarcar(ws, f0, f1, ncol)
    ws.freeze_panes = ws.cell(row=f0, column=3).coordinate
    ws.auto_filter.ref = f"A{cab}:{get_column_letter(ncol)}{f1}"
    hojas.ajustar_anchos(ws, 1, ncol, fijos={1: 58, 2: 44, **dict.fromkeys(range(3, c_sec), 20), c_sec: 22})


def _enlazar_documentos(wb, ws, lista_docs: list):
    """Enlaza cada informe de la hoja Documentos con la primera hoja de sus estados."""
    for i, r in enumerate(lista_docs, start=2):
        posibles = {hojas.nombre_de_hoja(str(r.get("Documento") or ""), tipo) for tipo in ESTADOS}
        destino = next((h for h in wb.sheetnames if h in posibles), None)
        if destino:
            celda = ws.cell(row=i, column=1)
            celda.hyperlink = Hyperlink(ref=celda.coordinate, location=f"'{destino}'!A1",
                                        tooltip="Ir al primer estado de este informe")
            celda.font = hojas.fuente(color=hojas.AZUL_ENLACE, underline="single")


# --------------------------------------------------------------------------- lectura del maestro

def _leer_hoja(wb, nombre: str, columnas: list) -> list:
    """Hoja de una exportación anterior -> lista de diccionarios {columna: valor}."""
    if nombre not in wb.sheetnames:
        return []
    filas = wb[nombre].iter_rows(values_only=True)
    titulos = next(filas, ())
    registros = []
    for valores in filas:
        if all(v is None for v in valores):
            continue
        r = dict(zip(titulos, valores, strict=False))
        for k in ("Fecha de cierre", "Fin del período", "Fecha de presentación"):
            if isinstance(r.get(k), dt.datetime):
                r[k] = r[k].date()
        registros.append({c: r.get(c) for c in columnas})
    return registros


# --------------------------------------------------------------------------- exportación

def sin_repetidos(docs: list) -> list:
    """Un mismo informe puede estar cargado dos veces (desde un PDF y desde la SEC): se usa el primero."""
    unicos = {}
    for d in docs:
        if d.estados:
            unicos.setdefault(d.identificador, d)
    return list(unicos.values())


def _abrir_maestro(ruta: str):
    """Guarda una copia de respaldo y devuelve (libro, base de datos, verificación, documentos)."""
    base, _ = os.path.splitext(ruta)
    shutil.copy2(ruta, base + " (respaldo).xlsx")
    wb = load_workbook(ruta)
    return (wb, _leer_hoja(wb, H_BD, COLS_BD), _leer_hoja(wb, H_VERIF, COLS_VERIF),
            _leer_hoja(wb, H_DOCS, COLS_DOCS))


def exportar(docs: list, ruta: str, maestro: bool = False) -> str:
    """Escribe el Excel y devuelve su ruta.

    maestro=False: crea un libro nuevo solo con los documentos indicados.
    maestro=True : agrega los documentos al libro existente (o lo crea), sin
                   duplicar datos; antes guarda una copia de respaldo.
    """
    docs = sin_repetidos(docs)
    if not docs:
        raise ValueError("No hay documentos con estados financieros para exportar.")
    if not ruta.lower().endswith(".xlsx"):
        ruta += ".xlsx"
    if maestro and os.path.exists(ruta):
        wb, bd, verif, lista_docs = _abrir_maestro(ruta)
    else:
        wb, bd, verif, lista_docs = Workbook(), [], [], []
        del wb[wb.sheetnames[0]]
    nuevos = {d.identificador for d in docs}
    bd = combinar(bd, [r for d in docs for r in registros_de_documento(d)])
    bd += calcular_trimestres(bd)
    verif = [r for r in verif if r["Documento"] not in nuevos] + [r for d in docs for r in registros_de_pruebas(d)]
    lista_docs = [r for r in lista_docs if r["Documento"] not in nuevos] + [registro_de_documento(d) for d in docs]

    ws_docs = hojas.hoja_tabla(wb, H_DOCS, COLS_DOCS, lista_docs, 0, formatos=_formatos_resultado,
                               numericas=set(_FORMATOS),
                               anchos={COLS_DOCS.index(c) + 1: a for c, a in
                                       (("Estados extraídos", 50), ("Dirección en la SEC", 50), ("Observaciones", 60))})
    hojas.hoja_tabla(wb, H_BD, COLS_BD, bd, 1, formatos=_formatos_bd,
                     numericas={"Meses", "Año", "Valor reportado", "Valor completo (sin escala)", "Página", "Orden"},
                     anchos={COLS_BD.index(c) + 1: a for c, a in
                             (("Sección", 34), ("Cuenta (original)", 52), ("Cuenta estándar", 44),
                              ("Valor reportado", 20), ("Valor completo (sin escala)", 26), ("Nota", 40))},
                     nombre_tabla="BaseDatos")
    hojas.hoja_tabla(wb, H_VERIF, COLS_VERIF, verif, 2, formatos=_formatos_resultado, numericas=set(_FORMATOS),
                     anchos={COLS_VERIF.index("Prueba") + 1: 62, COLS_VERIF.index("Detalle") + 1: 70})
    hojas_series.escribir(wb, bd, lista_docs, 3)
    for d in docs:
        for est in d.estados:
            _hoja_estado(wb, d, est)
    _enlazar_documentos(wb, ws_docs, lista_docs)
    wb.active = 0
    hojas.guardar(wb, ruta)
    return ruta
