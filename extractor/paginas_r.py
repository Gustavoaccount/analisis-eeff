"""Lectura de las páginas «R» que la SEC genera para cada informe.

La SEC publica, por cada informe con datos XBRL, un índice (FilingSummary.xml)
y una página por estado financiero (R2.htm, R4.htm…) con las cifras oficiales
ya ordenadas y la etiqueta XBRL de cada fila.  Este módulo localiza las de los
estados principales y las convierte en `EstadoFinanciero`.
"""
from __future__ import annotations

import datetime as dt
import html as html_lib
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from .estandar import ETIQUETAS_XBRL, FLUJOS, estandarizar
from .modelos import EstadoFinanciero, Fila, Periodo
from .textos import MESES, NOMBRES_ESCALA, numero_de_texto, sin_caracteres_de_control, tipo_de_titulo

# etiqueta XBRL -> cuenta estándar (respaldo cuando el nombre en inglés no tiene regla)
_POR_ETIQUETA = {tag: nombre for nombre, tags in ETIQUETAS_XBRL.items() for tag in tags}

_MAGNITUD = r"(thousands|millions|billions)"
_RE_ESCALA = re.compile(rf"[^\w\s)]\s*in\s*{_MAGNITUD}", re.I)                       # «$ in Millions», «¥ in Millions»
_RE_ESCALA_ACCIONES = re.compile(rf"shares?(?:\s+data)?\s*in\s*{_MAGNITUD}", re.I)
# informes anteriores a 2015: «In Millions, except Share data, unless otherwise specified»
_RE_ESCALA_ANTIGUA = re.compile(rf"(?:^|\))\s*in\s*{_MAGNITUD}", re.I)
_RE_MONEDA = re.compile(r"\b([A-Z]{3})\s*\(|\(([A-Z]{3})\s")                            # «USD ($)», «(USD $)»
_RE_DURACION = re.compile(r"(\d+)\s+Months?\s+Ended", re.I)
_RE_FECHA = re.compile(r"([A-Z][a-z]{2,8})\.?\s+(\d{1,2}),\s+(\d{4})")
_RE_SUFIJO_UNIDAD = re.compile(r"\s*\((in (dollars|usd) per share|in shares|usd per share|\$ per share)\)\s*$", re.I)
_RE_SUFIJO_XBRL = re.compile(r"\s*\[(Abstract|Member|Line Items|Table|Axis|Domain)\]$")
_RE_RENGLON_TECNICO = re.compile(r"^statement.*\b(abstract|line items|table)\b", re.I)


# --------------------------------------------------------------------------- índice del informe

def _tipo_por_palabras(titulo: str):
    """Títulos poco habituales («Consolidated Results of Operations», «Financial Position»…)."""
    t = titulo.lower()
    if re.search(r"cash\s+flows?", t):
        return "EFE"
    if re.search(r"financial\s+(position|condition)|balance\s+sheets?|assets\s+and\s+liabilities", t):
        return "ESF"
    if re.search(r"comprehensive\s+(income|loss|earnings|\(loss\))", t):
        return "ERI"
    if re.search(r"equity|stockholders|shareholders|deficit|partners.? capital|changes in .*capital", t):
        return "PAT"
    if re.search(r"results\s+of\s+operations|\b(operations|income|earnings|profit)\b", t):
        return "ER"
    return None


def estados_del_indice(xml: str) -> list:
    """FilingSummary.xml -> [(tipo, título, archivo R)] de los estados principales."""
    hallados, vistos = [], set()
    for m in re.finditer(r"<Report[^>]*>(.*?)</Report>", xml, re.S):
        campos = {nombre: html_lib.unescape(valor).strip()
                  for nombre, valor in re.findall(r"<(\w+)>(.*?)</\1>", m.group(1), re.S)}
        archivo, titulo = campos.get("HtmlFileName"), campos.get("ShortName", "")
        es_estado = campos.get("MenuCategory") == "Statements" or " - Statement - " in campos.get("LongName", "")
        if not archivo or not es_estado or "parenthetical" in titulo.lower():
            continue
        tipo = tipo_de_titulo(titulo) or tipo_de_titulo("Statement " + titulo) or _tipo_por_palabras(titulo)
        if tipo and tipo not in vistos:
            vistos.add(tipo)
            hallados.append((tipo, titulo, archivo))
    return hallados


# --------------------------------------------------------------------------- tabla HTML

class _Tabla(HTMLParser):
    """Lee la primera tabla class="report" -> filas de celdas."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.filas = []
        self._dentro = 0
        self._fila = None
        self._celda = None
        self._terminada = False
        self._spans = []          # por cada <span> abierto: ¿está oculto?

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "span":
            # en los informes de 2014-2015 cada cifra lleva al lado su etiqueta XBRL en un span oculto
            self._spans.append("display:none" in (a.get("style") or "").replace(" ", "").lower())
        if tag == "table":
            if self._dentro or "report" in (a.get("class") or ""):
                self._dentro += 1
            return
        if not self._dentro or self._terminada:
            return
        if tag == "tr":
            self._fila = {"clase": a.get("class") or "", "celdas": []}
        elif tag in ("td", "th") and self._fila is not None:
            self._celda = {"tag": tag, "clase": (a.get("class") or "").strip(), "texto": "",
                           "colspan": int(a.get("colspan") or 1), "ref": "", "fuerte": False}
        elif self._celda is not None:
            if tag == "a":
                m = re.search(r"defref_([^']+)'", a.get("onclick") or "")
                if m:
                    self._celda["ref"] = m.group(1)
            elif tag == "strong":
                self._celda["fuerte"] = True
            elif tag == "br":
                self._celda["texto"] += "\n"
            elif tag == "sup":
                self._celda["texto"] += " ["

    def handle_endtag(self, tag):
        if tag == "span" and self._spans:
            self._spans.pop()
        if tag == "table" and self._dentro:
            self._dentro -= 1
            if not self._dentro:
                self._terminada = True
            return
        if not self._dentro:
            return
        if tag in ("td", "th") and self._celda is not None and self._fila is not None:
            self._fila["celdas"].append(self._celda)
            self._celda = None
        elif tag == "tr" and self._fila is not None:
            self.filas.append(self._fila)
            self._fila = None
        elif tag == "sup" and self._celda is not None:
            self._celda["texto"] += "] "

    def handle_data(self, data):
        if self._celda is not None and not any(self._spans):
            self._celda["texto"] += data


def _limpio(t: str) -> str:
    t = sin_caracteres_de_control(html_lib.unescape(t).replace("\xa0", " ").replace("\n", " "))
    t = re.sub(r"\[\s*\d+\s*\]", " ", t)                 # llamadas a notas al pie
    return re.sub(r"[ \t]+", " ", t).strip()


def _numero(texto: str) -> float | None:
    t = _limpio(texto).replace(" ", "")
    return None if t.endswith("%") else numero_de_texto(t)


# --------------------------------------------------------------------------- encabezado

def _leer_unidades(est: EstadoFinanciero, texto: str):
    """Interpreta la esquina de la tabla: «Título - USD ($) shares in Thousands, $ in Millions»."""
    est.texto_unidades = unidades = texto.split(" - ", 1)[1] if " - " in texto else texto
    importes = _RE_ESCALA.search(unidades)
    antigua = _RE_ESCALA_ANTIGUA.search(unidades)
    acciones = _RE_ESCALA_ACCIONES.search(unidades)
    hallada = importes or antigua
    est.escala = NOMBRES_ESCALA[hallada.group(1).lower()] if hallada else 1
    if acciones:
        est.escala_acciones = NOMBRES_ESCALA[acciones.group(1).lower()]
    elif antigua and not importes and not re.search(r"except\s+(per\s+)?share", unidades, re.I):
        est.escala_acciones = est.escala
    moneda = _RE_MONEDA.search(unidades)
    if moneda:
        est.moneda = moneda.group(1) or moneda.group(2)


def _fecha(texto: str):
    """(¿hay una fecha en el texto?, la fecha o None si no es válida)."""
    m = _RE_FECHA.search(texto)
    if not m:
        return False, None
    try:
        return True, dt.date(int(m.group(3)), MESES[m.group(1).lower()], int(m.group(2)))
    except (KeyError, ValueError):
        return True, None


def _leer_periodos(encabezado: list, tipo: str, formulario: str) -> list:
    """Período de cada columna de datos.

    Cada celda del encabezado ocupa un tramo de columnas de la tabla.  Cuando el estado tiene
    notas al pie, la SEC intercala columnas extra y «3 Months Ended» abarca tres columnas aunque
    solo dos sean de datos; por eso la duración se asigna por posición y no contando celdas.
    """
    tramos = []                           # (inicio, fin, meses) de cada «N Months Ended»
    fechas = []                           # (posición, fecha) de cada columna de datos
    for fila in encabezado:
        posicion = 0
        for celda in fila["celdas"]:
            if not celda["clase"].startswith("th"):
                continue
            texto = _limpio(celda["texto"])
            es_fecha, fecha = _fecha(texto)
            duracion = _RE_DURACION.search(texto)
            if es_fecha:
                fechas.append((posicion, fecha))
            elif duracion:
                tramos.append((posicion, posicion + celda["colspan"], int(duracion.group(1))))
            posicion += celda["colspan"]
    if tipo == "ESF":
        return [Periodo(fecha, 0) for _, fecha in fechas]
    por_defecto = 12 if not tramos and formulario == "10-K" else None
    return [Periodo(fecha, next((m for a, b, m in tramos if a <= pos < b), por_defecto)) for pos, fecha in fechas]


# --------------------------------------------------------------------------- filas

@dataclass
class _Renglon:
    """Un renglón de la tabla, antes de interpretarlo."""
    etiqueta: str
    clase: str                  # clase CSS de la fila
    negrita: bool
    referencias: list           # referencia XBRL de cada columna, p. ej. «us-gaap_Assets»
    valores: list

    @property
    def vacio(self) -> bool:
        return all(v is None for v in self.valores)

    @property
    def es_desglose(self) -> bool:
        """Encabeza un desglose por segmento, producto, clase de acción…"""
        return "Axis=" in self.referencias[0] or self.clase == "rh" or self.etiqueta.endswith("[Member]")

    @property
    def concepto(self) -> str:
        return _concepto(self.referencias[0])


def _concepto(referencia: str) -> str:
    """«us-gaap_Assets» -> «Assets»."""
    t = referencia.split("=")[-1]
    return t.split("_", 1)[1] if "_" in t else t


def _leer_renglones(cuerpo: list, ncol: int) -> list:
    """Celdas -> renglones.

    Cuando la empresa cambia de etiqueta XBRL de un año a otro, la SEC muestra la misma cuenta en
    dos renglones, cada uno con unas columnas.  Se unen para que el estado quede como el impreso.
    """
    renglones, por_nombre, grupo = [], {}, 0
    for fila in cuerpo:
        celdas = fila["celdas"]
        if not celdas or not celdas[0]["clase"].startswith("pl"):
            continue
        etiqueta = _limpio(celdas[0]["texto"])
        if not etiqueta:
            continue
        valores = [_numero(c["texto"]) for c in celdas[1:] if c["clase"].split(" ")[0] in ("nump", "num", "text")]
        r = _Renglon(etiqueta, fila["clase"], celdas[0]["fuerte"], [celdas[0]["ref"]] * ncol,
                     (valores + [None] * ncol)[:ncol])
        if r.vacio:
            grupo += 1                    # un título separa grupos: «Other» puede repetirse en cada uno
            renglones.append(r)
            continue
        previo = por_nombre.setdefault((grupo, etiqueta), r)
        if previo is not r and all(a is None or b is None for a, b in zip(previo.valores, r.valores, strict=True)):
            for c, v in enumerate(r.valores):
                if v is not None:
                    previo.valores[c], previo.referencias[c] = v, r.referencias[c]
            continue
        renglones.append(r)
    return renglones


def _unidad(r: _Renglon) -> str:
    bajo = r.etiqueta.lower()
    if "per share" in bajo or re.search(r"PerShare|PerUnit", r.concepto):
        return "por_accion"
    if bajo.endswith("(in shares)") or re.search(
            r"^WeightedAverageNumber|SharesOutstanding$|SharesIssued$", r.concepto):
        return "acciones"
    return "monetario"


def _interpretar_renglones(est: EstadoFinanciero, renglones: list):
    """Renglones -> filas con su sección, unidad y cuenta estándar."""
    ncol = len(est.periodos)
    seccion, en_desglose = "", False
    for r in renglones:
        etiqueta = _RE_SUFIJO_XBRL.sub("", _RE_SUFIJO_UNIDAD.sub("", r.etiqueta)).strip()
        if r.vacio:
            if not etiqueta or r.concepto in ("StatementLineItems", "StatementTable") \
                    or _RE_RENGLON_TECNICO.search(r.etiqueta):
                continue                       # renglones técnicos del XBRL
            titulo = etiqueta.rstrip(":").strip()
            if r.es_desglose:
                seccion, en_desglose = titulo, True
            elif en_desglose:
                continue                       # subtítulo dentro de un desglose: la sección no cambia
            elif r.negrita or r.concepto.endswith("Abstract"):
                seccion = titulo
            # otros renglones sin importes (p. ej. "Commitments and contingencies") no abren sección
            est.filas.append(Fila(etiqueta=titulo, es_seccion=True, valores=[None] * ncol))
            continue
        unidad = _unidad(r)
        fila = Fila(etiqueta=etiqueta, seccion=seccion, valores=r.valores, unidad=unidad,
                    es_total=bool(re.match(r"^(sub)?total\b", etiqueta, re.I)) and not en_desglose,
                    nivel=1 if seccion else 0, desglose=en_desglose, sec=[""] * ncol,
                    etiqueta_xbrl=[_concepto(ref) for ref in r.referencias])
        # los desgloses y el número de acciones del balance no tienen cuenta estándar
        if not en_desglose and (unidad == "monetario" or est.tipo == "ER"):
            fila.estandar = estandarizar(est.tipo, seccion, etiqueta, unidad) or _POR_ETIQUETA.get(r.concepto, "")
        est.filas.append(fila)
        if not en_desglose and (fila.es_total or fila.estandar in FLUJOS):
            seccion = ""                   # un total cierra el grupo que lo precede


def _identificar_flujos(est: EstadoFinanciero):
    """Los tres flujos de efectivo se identifican por su etiqueta XBRL, que es inequívoca.

    Es el total de la empresa (o, si no lo presenta, el de operaciones continuas), nunca el de las
    operaciones discontinuadas.
    """
    for actividad, cuenta in zip(("Operating", "Investing", "Financing"), FLUJOS, strict=True):
        total = f"NetCashProvidedByUsedIn{actividad}Activities"
        elegida = next((f for concepto in (total, total + "ContinuingOperations") for f in est.filas_datos()
                        if not f.desglose and concepto in f.etiqueta_xbrl), None)
        for f in est.filas_datos():
            if f.estandar == cuenta and (elegida or any("DiscontinuedOperations" in t for t in f.etiqueta_xbrl)):
                f.estandar = ""
        if elegida:
            elegida.estandar = cuenta


def _quitar_cuentas_repetidas(est: EstadoFinanciero):
    """Una misma cuenta estándar no debe repetirse: se conserva solo en la primera fila."""
    vistas = set()
    for fila in est.filas_datos():
        if fila.estandar in vistas:
            fila.estandar = ""
        elif fila.estandar:
            vistas.add(fila.estandar)


def leer_estado(pagina: bytes, tipo: str, titulo: str, formulario: str = "") -> EstadoFinanciero | None:
    """Convierte una página R de la SEC en un EstadoFinanciero (o None si no es una tabla válida)."""
    lector = _Tabla()
    lector.feed(pagina.decode("utf-8", errors="replace"))
    encabezado = [f for f in lector.filas if any(c["tag"] == "th" for c in f["celdas"])]
    cuerpo = [f for f in lector.filas if all(c["tag"] != "th" for c in f["celdas"])]
    if not encabezado:
        return None
    est = EstadoFinanciero(tipo=tipo, titulo=titulo)
    esquina = next((c["texto"] for c in encabezado[0]["celdas"] if c["clase"].startswith("tl")), "")
    _leer_unidades(est, _limpio(esquina))
    est.periodos = _leer_periodos(encabezado, tipo, formulario)
    if not est.periodos:
        return None
    _interpretar_renglones(est, _leer_renglones(cuerpo, len(est.periodos)))
    if tipo == "EFE":
        _identificar_flujos(est)
    _quitar_cuentas_repetidas(est)
    return est if len(est.filas_datos()) >= 3 else None
