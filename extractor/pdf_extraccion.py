"""Lectura de los estados financieros desde el PDF de un 10-K o 10-Q.

El método no usa inteligencia artificial: trabaja con la posición exacta de
cada palabra en la página.  Los números de una tabla financiera están
alineados a la derecha, así que el borde derecho de cada número revela a qué
columna pertenece; las fechas del encabezado se asignan a cada columna por su
posición horizontal.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import statistics
import unicodedata
from dataclasses import dataclass, field
from itertools import pairwise

import pymupdf

from .estandar import estandarizar
from .modelos import CAMBIOS_PATRIMONIO, Documento, EstadoFinanciero, Fila, Periodo
from .textos import MESES, NOMBRES_ESCALA, RE_NUMERO, numero_de_texto, sin_caracteres_de_control, tipo_de_titulo

NUMEROS_TEXTO = {"three": 3, "six": 6, "nine": 9, "twelve": 12}

# Distancias en puntos tipográficos (1 pt = 1/72 de pulgada)
MISMA_LINEA = 3.0             # dos palabras con centros más próximos que esto están en la misma línea
ETIQUETA_PARTIDA = 2.2        # separación entre líneas de una misma etiqueta partida en dos
ANCHO_COLUMNA = (40.0, 140.0) # ancho mínimo y máximo admitido para una columna de cifras
MARGEN_ENCABEZADO = 45        # cuánto puede sobresalir el encabezado a la izquierda de su columna
SANGRIA = 9.0                 # sangría de cada nivel

RE_ANIO = re.compile(r"^(19|20)\d\d$")
RE_URL_SEC = re.compile(r"sec\.gov/(?:ix\?doc=/)?Archives/edgar/data/(\d+)/(\d+)/([\w\-.]+?\.htm)", re.I)
RE_FIN_NOTAS = re.compile(
    r"accompanying notes|see (the )?(accompanying )?notes to|notes (to|are an integral)", re.I)
RE_ESCALA = re.compile(r"\b(millions|thousands|billions)\b", re.I)


def _norm(t: str) -> str:
    t = sin_caracteres_de_control(unicodedata.normalize("NFKC", t))
    return t.replace("’", "'").replace("‘", "'").replace(" ", " ")


@dataclass
class Palabra:
    x0: float
    y0: float
    x1: float
    y1: float
    t: str

    @property
    def xc(self):
        return (self.x0 + self.x1) / 2


@dataclass
class Linea:
    palabras: list = field(default_factory=list)
    pagina: int = 0

    @property
    def x0(self):
        return min(p.x0 for p in self.palabras)

    @property
    def x1(self):
        return max(p.x1 for p in self.palabras)

    @property
    def y0(self):
        return min(p.y0 for p in self.palabras)

    @property
    def y1(self):
        return max(p.y1 for p in self.palabras)

    @property
    def texto(self):
        return " ".join(p.t for p in self.palabras)


def lineas_de_pagina(pagina, indice: int) -> list:
    """Agrupa las palabras de la página en líneas (de arriba hacia abajo)."""
    palabras = []
    for x0, y0, x1, y1, texto, *_ in pagina.get_text("words"):
        texto = _norm(texto).strip()
        if texto:
            palabras.append(Palabra(x0, y0, x1, y1, texto))
    palabras.sort(key=lambda p: ((p.y0 + p.y1) / 2, p.x0))
    lineas, centros = [], []
    for p in palabras:
        yc = (p.y0 + p.y1) / 2
        if lineas and abs(yc - centros[-1]) <= MISMA_LINEA:
            lineas[-1].palabras.append(p)
        else:
            lineas.append(Linea([p], indice))
            centros.append(yc)
    alto = pagina.rect.height
    resultado = []
    for ln in lineas:
        ln.palabras.sort(key=lambda p: p.x0)
        t = ln.texto
        # Encabezado y pie que añade el navegador al imprimir la página de la SEC
        if ln.y1 < alto * 0.05 and re.search(r"\d{1,2}/\d{1,2}/\d{2,4}|\d{1,2}:\d{2}", t):
            continue
        if ln.y0 > alto * 0.94 and (re.search(r"https?://|\d+/\d+$", t)):
            continue
        resultado.append(ln)
    return resultado


# --------------------------------------------------------------------------- títulos

def _tipo_si_es_titulo(ln: Linea, ancho_pagina: float) -> str | None:
    """Tipo de estado si la línea es su título; None si no lo es."""
    t = ln.texto.strip()
    if len(ln.palabras) > 16 or len(t) > 130:
        return None
    if t.endswith(".") or re.search(r"\d$", t):
        return None            # frase de una nota, o línea de índice con número de página
    if not (t[0].isupper() or t[0] == "("):
        return None
    tipo = tipo_de_titulo(t)
    if not tipo:
        return None
    centrada = abs((ln.x0 + ln.x1) / 2 - ancho_pagina / 2) < 70 and ln.x0 > 60
    primera = t.split()[0].lower().strip("(),")
    if not (centrada or primera in ("consolidated", "condensed", "unaudited", "statements", "statement", "balance")):
        return None
    return tipo


# --------------------------------------------------------------------------- portada

def _fecha_de_portada(texto: str) -> dt.date | None:
    m = re.search(
        r"for the (?:fiscal |quarterly |transition )?(?:year|period|quarter)(?:ly period)? ended\s*:?\s*"
        r"([A-Za-z]+\.?)\s+(\d{1,2}),\s*(\d{4})", texto, re.I)
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), MESES[m.group(1).lower().strip(".")], int(m.group(2)))
    except (KeyError, ValueError):
        return None


def _leer_url_sec(doc, documento: Documento):
    """La dirección en la SEC aparece en el pie de cada página cuando el PDF se imprime desde EDGAR."""
    for i in range(min(doc.page_count, 6)):
        m = RE_URL_SEC.search(doc[i].get_text().replace("\n", ""))
        if m:
            cik, acceso, archivo = m.groups()
            documento.cik = cik
            documento.url_sec = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acceso}/{archivo}"
            base = archivo.split("-")[0]
            if base.isalpha() and len(base) <= 5:
                documento.ticker = base.upper()
            return


def _ticker_alternativo(doc, texto: str) -> str:
    """Ticker según el título del PDF («aapl-20250927») o la tabla de valores registrados de la portada."""
    m = re.match(r"([a-z]{1,5})-\d{8}", ((doc.metadata or {}).get("title") or "").strip(), re.I)
    if m:
        return m.group(1).upper()
    m = re.search(r"(?:Common Stock|Ordinary Shares|Class A)[^\n]*?\s([A-Z]{1,5})\s+(?:The\s+)?"
                  r"(?:Nasdaq|NASDAQ|New York|NYSE)", texto)
    return m.group(1) if m else ""


def leer_portada(doc, documento: Documento):
    """Completa formulario, empresa, período, ticker y dirección en la SEC."""
    texto = "\n".join(_norm(doc[i].get_text()) for i in range(min(3, doc.page_count)))
    m = re.search(r"FORM\s+(10-[KQ])(/A)?", texto, re.I)
    if m:
        documento.formulario = m.group(1).upper() + (m.group(2) or "").upper()
    m = re.search(r"\n\s*([^\n]{2,90})\n\s*\(Exact name of (the )?registrant", texto, re.I)
    if m:
        documento.empresa = m.group(1).strip()
    documento.fin_periodo = _fecha_de_portada(texto)
    _leer_url_sec(doc, documento)
    documento.ticker = documento.ticker or _ticker_alternativo(doc, texto)
    documento.empresa = documento.empresa or documento.ticker or os.path.splitext(documento.archivo)[0]


# --------------------------------------------------------------------------- columnas

def _borde_derecho(p: Palabra) -> float:
    """Borde derecho de la cifra, sin contar el paréntesis de cierre."""
    return p.x1 - 2.3 if p.t.endswith(")") else p.x1


def detectar_columnas(lineas: list):
    """Encuentra las columnas numéricas: devuelve la lista de bordes derechos."""
    bordes = []
    for ln in lineas:
        for p in ln.palabras:
            if RE_NUMERO.match(p.t) and not p.t.endswith("%"):
                bordes.append(_borde_derecho(p))
    if not bordes:
        return []
    bordes.sort()
    grupos = [[bordes[0]]]
    for b in bordes[1:]:
        if b - grupos[-1][-1] <= 4.0:
            grupos[-1].append(b)
        else:
            grupos.append([b])
    maximo = max(len(g) for g in grupos)
    if maximo < 4:
        return []
    anclas = [statistics.median(g) for g in grupos if len(g) >= max(4, 0.35 * maximo)]
    return anclas


class Rejilla:
    """Zonas horizontales de cada columna numérica."""

    def __init__(self, anclas: list):
        self.anclas = anclas
        paso = min((b - a for a, b in pairwise(anclas)), default=90.0)
        self.paso = max(ANCHO_COLUMNA[0], min(paso, ANCHO_COLUMNA[1]))
        self.izquierda = anclas[0] - self.paso
        self.limites = [a + 7.0 for a in anclas]

    def columna_de(self, x: float):
        if x < self.izquierda - 2:
            return None
        for i, lim in enumerate(self.limites):
            if x <= lim:
                return i
        return None

    def es_encabezado(self, palabras: list) -> bool:
        """¿Todas las palabras están sobre las columnas de cifras (y no en la zona de etiquetas)?"""
        return all(p.x0 >= self.izquierda - MARGEN_ENCABEZADO for p in palabras)

    def en_etiquetas(self, p: Palabra) -> bool:
        """¿La palabra termina antes de la primera columna de cifras?"""
        return p.x1 < self.izquierda + 2

    def centro(self, i: int) -> float:
        izq = self.izquierda if i == 0 else self.limites[i - 1]
        return (izq + self.limites[i]) / 2


# --------------------------------------------------------------------------- encabezado

def _duraciones(palabras: list):
    """Busca 'Three Months Ended', 'Years Ended', '13 Weeks Ended'... -> [(meses, x_centro)]"""
    res = []
    n = len(palabras)
    for i, p in enumerate(palabras):
        w = p.t.lower().strip(",.:()")
        sig = palabras[i + 1].t.lower().strip(",.:()") if i + 1 < n else ""
        if sig in ("months", "month") and (w in NUMEROS_TEXTO or w.isdigit()):
            meses = NUMEROS_TEXTO.get(w) or int(w)
            fin = palabras[min(i + 2, n - 1)]
            res.append((meses, (p.x0 + fin.x1) / 2))
        elif sig in ("weeks", "week") and w.isdigit():
            meses = round(int(w) / 4.345)
            fin = palabras[min(i + 2, n - 1)]
            res.append((meses, (p.x0 + fin.x1) / 2))
        elif w in ("year", "years") and sig in ("ended", "ending"):
            res.append((12, (p.x0 + palabras[i + 1].x1) / 2))
        elif w in ("quarter", "quarters") and sig in ("ended", "ending"):
            res.append((3, (p.x0 + palabras[i + 1].x1) / 2))
    return res


def _mes_dia(palabras: list):
    """Busca 'September 26,' -> [(mes, día, x_centro)]"""
    res = []
    for i, p in enumerate(palabras[:-1]):
        mes = MESES.get(p.t.lower().strip(".,"))
        if not mes:
            continue
        m = re.match(r"^(\d{1,2}),?$", palabras[i + 1].t)
        if m and 1 <= int(m.group(1)) <= 31:
            res.append((mes, int(m.group(1)), (p.x0 + palabras[i + 1].x1) / 2))
    return res


def _mas_cercano(candidatos: list, x: float):
    return min(candidatos, key=lambda c: abs(c[-1] - x)) if candidatos else None


def interpretar_encabezado(lineas_enc: list, rejilla: Rejilla, tipo: str, documento: Documento, avisos: list):
    palabras = [p for ln in lineas_enc for p in ln.palabras]
    duraciones, fechas = [], []
    for ln in lineas_enc:
        duraciones += _duraciones(ln.palabras)
        fechas += _mes_dia(ln.palabras)
    anios = [(int(p.t), p.xc) for p in palabras if RE_ANIO.match(p.t)]
    periodos = []
    for i in range(len(rejilla.anclas)):
        c = rejilla.centro(i)
        izq = rejilla.izquierda if i == 0 else rejilla.limites[i - 1]
        en_zona = [a for a in anios if izq - 4 <= a[1] <= rejilla.limites[i] + 4]
        anio = _mas_cercano(en_zona, c) or (anios[0] if len(anios) == 1 else None)
        md = _mas_cercano(fechas, c)
        fecha = None
        if anio:
            mes, dia = (md[0], md[1]) if md else (None, None)
            if mes is None and documento.fin_periodo:
                mes, dia = documento.fin_periodo.month, documento.fin_periodo.day
            if mes:
                try:
                    fecha = dt.date(anio[0], mes, dia)
                except ValueError:
                    fecha = dt.date(anio[0], mes, 28)
        if tipo == "ESF":
            meses = 0
        else:
            d = _mas_cercano(duraciones, c)
            meses = d[0] if d else (12 if documento.formulario.startswith("10-K") else None)
        periodos.append(Periodo(fecha, meses))
    if any(p.fin is None for p in periodos):
        avisos.append("No se pudo leer la fecha de alguna columna; revísala en la vista previa.")
    if any(p.meses is None for p in periodos):
        avisos.append("No se pudo determinar la duración (meses) de alguna columna.")
    return periodos


# --------------------------------------------------------------------------- filas

def _unidad_de_fila(tipo: str, seccion: str, etiqueta: str) -> str:
    if tipo != "ER":
        return "monetario"
    junto = f"{seccion} {etiqueta}".lower()
    if re.search(r"shares? used|weighted[- ]average|number of shares|shares outstanding|average shares", junto):
        return "acciones"
    if re.search(r"per (common |diluted |basic |ordinary |class [a-c] )?(share|ads|unit)", junto):
        return "por_accion"
    return "monetario"


def _nucleo(t: str) -> str:
    """Nombre sin «total», signos ni mayúsculas, para comparar un total con el título de su sección."""
    t = t.lower().strip().rstrip(":")
    t = re.sub(r"^total\s+", "", t)
    return re.sub(r"[^a-z ]", "", t).strip()


def _escalas(texto_unidades: str):
    """(escala de los importes, escala del número de acciones)"""
    t = texto_unidades.lower()
    m = RE_ESCALA.search(t)
    escala = NOMBRES_ESCALA[m.group(1).lower()] if m else 1
    m = re.search(r"shares?,?\s+which\s+(?:are|is)\s+reflected\s+in\s+(thousands|millions|billions)", t)
    if m:
        return escala, NOMBRES_ESCALA[m.group(1)]
    # «(In millions, except share and per-share amounts)»: el número de acciones va en unidades
    excepto = r"except\s+(?:for\s+)?"
    solo_por_accion = re.search(excepto + r"per[- ]share", t)
    acciones_en_unidades = re.search(
        excepto + r"(?:number\s+of\s+)?shares?(?!\s*-?based)\b(?!\s+price)", t) and not solo_por_accion
    acciones_y_por_accion = re.search(excepto + r"share\s+and\s+per[- ]share|except\s+shares?\s+and", t)
    return escala, 1 if acciones_en_unidades or acciones_y_por_accion else escala


def _separar_encabezado(lineas: list, rejilla: Rejilla):
    """Zona previa a la tabla.  Devuelve (líneas de encabezado, texto de unidades, índice de la primera fila)."""
    encabezado, unidades = [], []
    en_parentesis = False                  # dentro de «(In millions, except …)», que puede ocupar varias líneas
    ancho = max(ln.x1 for ln in lineas)
    for i, ln in enumerate(lineas):
        etiquetas = [p for p in ln.palabras if rejilla.en_etiquetas(p)]
        cifras = [p for p in ln.palabras if not rejilla.en_etiquetas(p)]
        if en_parentesis or (etiquetas and etiquetas[0].t.startswith("(")):
            unidades.append(ln.texto)
            en_parentesis = ")" not in ln.texto
            if not en_parentesis:
                # lo que sigue al paréntesis, sobre las columnas, es encabezado
                cierre = max(k for k, p in enumerate(ln.palabras) if ")" in p.t)
                resto = [p for p in ln.palabras[cierre + 1:] if rejilla.es_encabezado([p])]
                if resto:
                    encabezado.append(Linea(resto, ln.pagina))
            continue
        if not etiquetas or rejilla.es_encabezado(ln.palabras):
            hay_texto = any(re.search(r"[A-Za-z]", p.t) or RE_ANIO.match(p.t) for p in ln.palabras)
            if not hay_texto and any(RE_NUMERO.match(p.t) for p in cifras):
                return encabezado, unidades, i        # fila sin etiqueta: ya empezó la tabla
            encabezado.append(ln)
            continue
        centrada = ln.x0 > 110 and abs((ln.x0 + ln.x1) / 2 - (ancho + 35) / 2) < 60
        if not (centrada and not cifras and i < 6):
            return encabezado, unidades, i
        # subtítulo centrado (nombre de la empresa, "Unaudited", etc.)
        if RE_ESCALA.search(ln.texto):
            unidades.append(ln.texto)
    return encabezado, unidades, len(lineas)


def _unir_cajas(a: tuple, b: tuple) -> tuple:
    return min(a[0], b[0]), a[1], max(a[2], b[2]), b[3]


@dataclass
class _EtiquetaPendiente:
    """Etiqueta sin cifras: será un título de sección o el comienzo de una etiqueta partida."""
    texto: str
    x0: float
    caja: tuple
    pagina: int


class _LectorFilas:
    """Convierte las líneas de la tabla en filas del estado, siguiendo secciones y etiquetas partidas."""

    def __init__(self, est: EstadoFinanciero, rejilla: Rejilla):
        self.est, self.rejilla = est, rejilla
        self.ncol = len(rejilla.anclas)
        self.seccion, self.seccion_x0, self.seccion_con_hijos = "", 0.0, False
        self.pendiente: _EtiquetaPendiente | None = None
        self.ultima_fila: Fila | None = None
        self.ultimo_y1: float | None = None

    def leer(self, lineas: list) -> bool:
        """Lee hasta el pie de notas.  Devuelve True si lo encontró (la tabla terminó)."""
        for ln in lineas:
            if RE_FIN_NOTAS.search(ln.texto) and len(ln.palabras) > 3:
                return True
            palabras, valores = self._separar(ln)
            if not palabras and valores is None:
                continue
            contigua = self.ultimo_y1 is not None and ln.y0 - self.ultimo_y1 < ETIQUETA_PARTIDA
            self.ultimo_y1 = ln.y1
            if valores is None:
                self._linea_sin_cifras(ln, palabras, contigua)
            else:
                self._linea_con_cifras(ln, palabras, valores, contigua)
        return False

    def _separar(self, ln: Linea):
        """(palabras de la etiqueta, cifra por columna o None si la línea no trae cifras)."""
        etiqueta, valores = [], [None] * self.ncol
        parentesis_suelto = False              # «( 1,234 )» escrito con espacios
        for p in ln.palabras:
            if self.rejilla.en_etiquetas(p):
                etiqueta.append(p)
                continue
            if p.t in ("$", ")", "(", "%"):
                parentesis_suelto = p.t == "("
                continue
            v = numero_de_texto(p.t)
            columna = self.rejilla.columna_de(_borde_derecho(p)) if v is not None else None
            if columna is None:
                etiqueta.append(p)
            elif valores[columna] is None:
                valores[columna] = -v if parentesis_suelto and v > 0 else v
            parentesis_suelto = False
        return etiqueta, (valores if any(v is not None for v in valores) else None)

    def _linea_sin_cifras(self, ln: Linea, palabras: list, contigua: bool):
        if self.rejilla.es_encabezado(ln.palabras):
            return                             # encabezado repetido en una página de continuación
        texto = " ".join(p.t for p in palabras).strip()
        caja = (ln.x0, ln.y0, ln.x1, ln.y1)
        if contigua and self.pendiente:
            self.pendiente.texto += " " + texto
            self.pendiente.caja = _unir_cajas(self.pendiente.caja, caja)
        elif contigua and self.ultima_fila and texto[:1].islower():
            # última línea de una etiqueta partida cuyos valores iban arriba
            self.ultima_fila.etiqueta += " " + texto
        else:
            self._abrir_seccion_pendiente()
            self.pendiente = _EtiquetaPendiente(texto, palabras[0].x0, caja, ln.pagina)

    def _linea_con_cifras(self, ln: Linea, palabras: list, valores: list, contigua: bool):
        etiqueta = " ".join(p.t for p in palabras).strip()
        x0 = palabras[0].x0 if palabras else ln.x0
        caja = (ln.x0, ln.y0, ln.x1, ln.y1)
        if contigua and self.pendiente:
            etiqueta = (self.pendiente.texto + " " + etiqueta).strip()
            x0, caja = self.pendiente.x0, _unir_cajas(self.pendiente.caja, caja)
            self.pendiente = None
        else:
            self._abrir_seccion_pendiente()
        self._actualizar_seccion(x0)
        tipo = self.est.tipo
        unidad = _unidad_de_fila(tipo, self.seccion, etiqueta)
        fila = Fila(etiqueta=etiqueta or "(sin etiqueta)", seccion=self.seccion, valores=valores,
                    es_total=bool(re.match(r"^(sub)?total\b", etiqueta, re.I)), unidad=unidad,
                    estandar=estandarizar(tipo, self.seccion, etiqueta, unidad), pagina=ln.pagina, caja=caja, x0=x0,
                    sec=[""] * self.ncol, etiqueta_xbrl=[""] * self.ncol)
        self.est.filas.append(fila)
        self.ultima_fila = fila
        if fila.es_total and self.seccion and _nucleo(etiqueta) == _nucleo(self.seccion):
            self.seccion = ""

    def _abrir_seccion_pendiente(self):
        """La etiqueta pendiente no era parte de una fila: es un título."""
        pendiente, self.pendiente = self.pendiente, None
        if pendiente is None:
            return
        titulo = pendiente.texto.strip().rstrip(":").strip()
        self.est.filas.append(Fila(etiqueta=titulo, es_seccion=True, valores=[None] * self.ncol,
                                   pagina=pendiente.pagina, caja=pendiente.caja, x0=pendiente.x0))
        if re.match(r"^commitments and contingenc", titulo, re.I):
            self.seccion = ""                  # renglón informativo sin importes: no abre una sección
            return
        self.seccion, self.seccion_x0, self.seccion_con_hijos = titulo, pendiente.x0, False

    def _actualizar_seccion(self, x0: float):
        """Una fila menos sangrada que el título, o igual tras otras más sangradas, ya está fuera de la sección."""
        if not self.seccion:
            return
        if x0 < self.seccion_x0 - 1 or (x0 <= self.seccion_x0 + 1 and self.seccion_con_hijos):
            self.seccion = ""
        elif x0 > self.seccion_x0 + 1:
            self.seccion_con_hijos = True


def construir_estado(tipo: str, titulo: str, lineas: list, documento: Documento, continuacion_de=None):
    """Convierte las líneas que siguen al título en un EstadoFinanciero.

    `lineas` son las líneas de la página posteriores al título.  Si
    `continuacion_de` es un estado, las filas se agregan a él (página siguiente).
    Devuelve (estado o None, cerrado): cerrado indica que la tabla terminó y no
    continúa en la página siguiente.
    """
    anclas = detectar_columnas(lineas)
    if not anclas or (continuacion_de is not None and len(anclas) != len(continuacion_de.periodos)):
        return None, True
    est = continuacion_de or EstadoFinanciero(tipo=tipo, titulo=titulo)
    rejilla = Rejilla(anclas)
    encabezado, unidades, primera = _separar_encabezado(lineas, rejilla)
    if continuacion_de is None:
        est.texto_unidades = " ".join(unidades).strip()
        est.escala, est.escala_acciones = _escalas(est.texto_unidades)
        if not RE_ESCALA.search(est.texto_unidades):
            est.avisos.append("No se encontró la unidad (millones/miles); se asumieron unidades.")
        est.periodos = interpretar_encabezado(encabezado, rejilla, tipo, documento, est.avisos)
    cerrado = _LectorFilas(est, rejilla).leer(lineas[primera:])
    if lineas[0].pagina not in est.paginas:
        est.paginas.append(lineas[0].pagina)
    return est, cerrado


def _asignar_niveles(est: EstadoFinanciero):
    """Nivel de sangría de cada fila, según su distancia a la menos sangrada."""
    base = min((round(f.x0) for f in est.filas), default=0)
    for f in est.filas:
        f.nivel = max(0, min(6, round((f.x0 - base) / SANGRIA)))


# --------------------------------------------------------------------------- documento

class _LectorDocumento:
    """Recorre las páginas, localiza los títulos y construye los estados financieros."""

    MIN_FILAS = 4             # con menos filas no es un estado financiero
    FILAS_DE_CUADRO = 8       # con menos, pudo ser un cuadro resumen: otro más largo lo reemplaza

    def __init__(self, documento: Documento):
        self.documento = documento
        self.abierto: EstadoFinanciero | None = None     # estado que podría continuar en la página siguiente

    def leer_pagina(self, lineas: list, ancho: float):
        titulos = [(k, tipo, ln.texto.strip()) for k, ln in enumerate(lineas)
                   if (tipo := _tipo_si_es_titulo(ln, ancho))]
        if len({tipo for _, tipo, _ in titulos}) >= 3:
            self.abierto = None                          # página de índice
            return
        if not titulos:
            if self.abierto is not None:
                self._continuar(self.abierto, lineas)
            return
        self.abierto = None
        for j, (k, tipo, titulo) in enumerate(titulos):
            fin = titulos[j + 1][0] if j + 1 < len(titulos) else len(lineas)
            self._leer_estado(tipo, titulo, lineas[k + 1:fin])

    def _continuar(self, est: EstadoFinanciero, lineas: list):
        leido, cerrado = construir_estado(est.tipo, est.titulo, lineas, self.documento, continuacion_de=est)
        self.abierto = None if cerrado or leido is None else est

    def _leer_estado(self, tipo: str, titulo: str, lineas: list):
        if tipo == "PAT":
            if CAMBIOS_PATRIMONIO not in self.documento.no_incluidos:
                self.documento.no_incluidos.append(CAMBIOS_PATRIMONIO)
            return
        previo = self.documento.estado(tipo)
        if previo is not None and "continued" in titulo.lower():
            self._continuar(previo, lineas)
            return
        if previo is not None and len(previo.filas_datos()) >= self.FILAS_DE_CUADRO:
            return                                       # ya se extrajo
        est, cerrado = construir_estado(tipo, titulo, lineas, self.documento)
        minimo = len(previo.filas_datos()) + 1 if previo is not None else self.MIN_FILAS
        if est is None or len(est.filas_datos()) < minimo:
            return
        if previo is not None:
            self.documento.estados.remove(previo)
        self.documento.estados.append(est)
        self.abierto = None if cerrado else est


def _leer_estados(doc, documento: Documento):
    lector = _LectorDocumento(documento)
    caracteres = 0
    for n in range(doc.page_count):
        lineas = lineas_de_pagina(doc[n], n)
        caracteres += sum(len(ln.texto) for ln in lineas)
        lector.leer_pagina(lineas, doc[n].rect.width)
    for est in documento.estados:
        _asignar_niveles(est)
        if not any(p.fin for p in est.periodos):
            est.avisos.append("No se detectaron fechas en el encabezado.")
    documento.ordenar_estados()
    if documento.estados:
        documento.avisos += [f"No se encontró el {nombre}." for nombre in documento.estados_que_faltan()]
    elif caracteres < 500:
        documento.error = ("El PDF no contiene texto seleccionable (parece escaneado). "
                           "Descarga el informe desde la SEC o pásalo antes por un OCR.")
    else:
        documento.error = "No se encontraron estados financieros en el PDF."


def extraer_documento(ruta: str) -> Documento:
    """Lee un PDF.  Si no se puede usar, el motivo queda en `error`."""
    documento = Documento(ruta=ruta, archivo=os.path.basename(ruta))
    try:
        doc = pymupdf.open(ruta)
    except Exception as e:  # noqa: BLE001  (PyMuPDF lanza tipos distintos según el daño del archivo)
        documento.error = f"No se pudo abrir el PDF: {e}"
        return documento
    with doc:
        if doc.is_encrypted and not doc.authenticate(""):
            documento.error = "El PDF está protegido con contraseña."
        else:
            leer_portada(doc, documento)
            _leer_estados(doc, documento)
    return documento
