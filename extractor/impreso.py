"""Signo de cada cifra tal como aparece en el informe impreso.

Los datos estructurados de la SEC (XBRL) guardan cada importe con el signo
propio del concepto contable, que no siempre es el del informe impreso: un
pago puede venir como 1,118 aunque el estado de flujos de efectivo lo
muestre como (1,118).  Las páginas de datos que la SEC genera solo aciertan
con el signo si la empresa marcó bien cada concepto, y a veces no lo hizo.

El informe original (.htm) trae las mismas cifras incrustadas en el texto
(«inline XBRL»), cada una con sus paréntesis visibles.  Este módulo lee de
ahí el signo impreso y lo aplica a los estados descargados, de modo que las
cifras queden iguales a las del informe y las sumas cuadren.
"""
from __future__ import annotations

import bisect
import datetime as dt
import html as html_lib
import re
from typing import NamedTuple

from .modelos import Documento, EstadoFinanciero, Fila
from .sec import meses_entre, tolerancia
from .verificacion import NOTA_LINEA_IMPRESA, comprobar_totales

_RE_CONTEXTO = re.compile(r"<(?:\w+:)?context\b[^>]*?\bid=\"([^\"]+)\"[^>]*>(.*?)</(?:\w+:)?context>", re.S | re.I)
_RE_HECHO = re.compile(r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>", re.S | re.I)
_RE_ATRIBUTO = re.compile(r"([\w:-]+)\s*=\s*\"([^\"]*)\"")
_RE_TABLA = re.compile(r"<(/?)table\b", re.I)
_RE_ETIQUETA_HTML = re.compile(r"<[^>]*>")
_ESPACIOS = ("&#160;", "&nbsp;", "&#xa0;", "&#xA0;", "&#8203;", "&#x200b;", "&#x200B;")
_MENOS = ("-", "−", "–", "&#8722;", "&#x2212;", "&minus;", "&#8211;")


def _fecha(texto: str):
    try:
        return dt.date.fromisoformat(texto.strip()[:10])
    except (ValueError, AttributeError):
        return None


def _contextos(html: str) -> dict:
    """id del contexto -> (fecha de cierre, meses [0 = saldo a una fecha], ¿es de un desglose?)."""
    salida = {}
    for m in _RE_CONTEXTO.finditer(html):
        cuerpo = m.group(2)
        inst = re.search(r"instant>\s*([\d-]+)", cuerpo)
        ini = re.search(r"startDate>\s*([\d-]+)", cuerpo)
        fin = re.search(r"endDate>\s*([\d-]+)", cuerpo)
        desglose = bool(re.search(r"explicitMember|typedMember", cuerpo))
        if inst and _fecha(inst.group(1)):
            salida[m.group(1)] = (_fecha(inst.group(1)), 0, desglose)
        elif ini and fin and _fecha(ini.group(1)) and _fecha(fin.group(1)):
            f0, f1 = _fecha(ini.group(1)), _fecha(fin.group(1))
            salida[m.group(1)] = (f1, meses_entre(f0, f1), desglose)
    return salida


def _numero(texto: str, formato: str):
    t = html_lib.unescape(_RE_ETIQUETA_HTML.sub("", texto)).replace("\xa0", " ").strip()
    bajo = formato.lower()
    if "zero" in bajo or t in ("—", "–", "-"):
        return 0.0
    t = t.replace(" ", "")
    if "comma-decimal" in bajo or "numcommadecimal" in bajo:
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def _retroceder(html: str, pos: int, limite: int):
    """Carácter visible anterior a `pos` (saltando espacios, «$» y etiquetas HTML) y su posición.

    Devuelve (carácter, posición, hubo_espacio).  No sale del renglón de la tabla.
    """
    i, espacio = pos, False
    while i > limite:
        c = html[i - 1]
        if c.isspace():
            i, espacio = i - 1, True
            continue
        if c == "$":
            i -= 1
            continue
        if c == ">":
            j = html.rfind("<", limite, i)
            if j < 0 or re.match(r"</?tr\b", html[j:i], re.I):
                return "", i, espacio
            i = j
            continue
        if c == ";":
            for e in _ESPACIOS:
                if html.endswith(e, 0, i):
                    i, espacio = i - len(e), True
                    break
            else:
                if html.endswith("&#36;", 0, i):
                    i -= 5
                    continue
                for e in _MENOS:
                    if html.endswith(e, 0, i):
                        return "-", i - len(e), espacio
                if html.endswith("&#40;", 0, i):
                    return "(", i - 5, espacio
                return ";", i - 1, espacio
            continue
        return ("-" if c in _MENOS else c), i - 1, espacio
    return "", i, espacio


def _avanzar(html: str, pos: int, limite: int) -> str:
    """Carácter visible siguiente a `pos` (saltando espacios y etiquetas HTML), dentro del renglón."""
    i = pos
    while i < limite:
        c = html[i]
        if c.isspace():
            i += 1
            continue
        if c == "<":
            j = html.find(">", i, limite)
            if j < 0 or re.match(r"</?tr\b", html[i:j + 1], re.I):
                return ""
            i = j + 1
            continue
        if c == "&":
            for e in _ESPACIOS:
                if html.startswith(e, i):
                    i += len(e)
                    break
            else:
                return ")" if html.startswith("&#41;", i) else c
            continue
        return c
    return ""


def _negativo_impreso(html: str, inicio: int, fin: int) -> bool:
    """¿La cifra (entre `inicio` y `fin`) aparece entre paréntesis o con signo menos?

    «(1,118)» es negativo; «(600 shares authorized)» o «2021 - 4,009» no lo son: el paréntesis
    debe cerrarse justo después de la cifra y el signo menos debe ir pegado a ella.
    """
    limite = max(0, inicio - 1500)
    c, donde, espacio = _retroceder(html, inicio, limite)
    if c == "(":
        return _avanzar(html, fin, min(len(html), fin + 1500)) == ")"
    # en «2021-1,118» el guion separa dos cifras; pegado a un espacio o a una etiqueta es un signo menos
    return c == "-" and not espacio and not html[donde - 1:donde].isalnum()


def _renglon(html: str, pos: int):
    """(texto del renglón antes de la cifra, ¿la cifra está dentro de un texto?)."""
    tr = max(html.rfind("<tr", max(0, pos - 6000), pos), html.rfind("<TR", max(0, pos - 6000), pos))
    td = max(html.rfind("<td", max(0, pos - 3000), pos), html.rfind("<TD", max(0, pos - 3000), pos))
    celda = html_lib.unescape(_RE_ETIQUETA_HTML.sub(" ", html[td:pos])) if td >= 0 else ""
    en_texto = bool(re.search(r"[A-Za-z]", celda[celda.find(">") + 1:]))
    texto = html_lib.unescape(_RE_ETIQUETA_HTML.sub(" ", html[tr:pos])) if tr >= 0 else ""
    texto = texto[texto.find(">") + 1:].replace("\xa0", " ")
    texto = re.split(r"\s[\$\(]*\s*\d[\d,\.]*\s*\)?\s", " " + texto + " ")[0]          # hasta la primera cifra
    return re.sub(r"\s+", " ", texto).strip(" $()—–-"), en_texto


class Hecho(NamedTuple):
    """Una cifra etiquetada dentro de una tabla del informe impreso."""
    valor: float             # importe completo (ya multiplicado por su escala), siempre positivo
    negativo: bool           # ¿aparece entre paréntesis o con signo menos?
    orden: int               # posición entre las cifras del informe
    desglose: bool           # pertenece a un segmento, producto, clase de acción…
    monetario: bool
    posicion: int            # dónde empieza en el HTML


def _tabla_de_cada_posicion(html: str):
    """Devuelve una función: posición en el HTML -> número de la tabla (la más externa) o -1."""
    marcas = [(m.start(), not m.group(1)) for m in _RE_TABLA.finditer(html)]
    posiciones = [p for p, _ in marcas]
    abiertas, duena, siguiente = [], [], 0
    for _, abre in marcas:
        if abre:
            abiertas.append(siguiente)
            siguiente += 1
        elif abiertas:
            abiertas.pop()
        duena.append(abiertas[0] if abiertas else -1)

    def tabla(posicion: int) -> int:
        k = bisect.bisect_right(posiciones, posicion) - 1
        return duena[k] if k >= 0 else -1
    return tabla


def leer_informe(html: str) -> list:
    """Devuelve una lista de tablas; cada tabla es {(etiqueta, fin, meses): [Hecho, …]}."""
    contextos = _contextos(html)
    if not contextos:
        return []
    tabla_en = _tabla_de_cada_posicion(html)
    tablas = {}
    for orden, m in enumerate(_RE_HECHO.finditer(html)):
        tabla = tabla_en(m.start())
        atributos = dict(_RE_ATRIBUTO.findall(m.group(1)))
        contexto = contextos.get(atributos.get("contextRef", ""))
        nombre = atributos.get("name", "").split(":")[-1]
        numero = _numero(m.group(2), atributos.get("format", ""))
        if tabla < 0 or contexto is None or not nombre or numero is None:
            continue                               # cifra dentro de un párrafo, o ilegible
        try:
            escala = int(atributos.get("scale") or 0)
        except ValueError:
            escala = 0
        fin, meses, desglose = contexto
        unidad = atributos.get("unitRef", "").lower()
        tablas.setdefault(tabla, {}).setdefault((nombre, fin, meses), []).append(Hecho(
            abs(numero) * 10 ** escala, _negativo_impreso(html, m.start(), m.end()), orden, desglose,
            "usd" in unidad and "share" not in unidad, m.start()))
    return [tablas[k] for k in sorted(tablas)]


def _mismo_periodo(fin, meses, periodo) -> bool:
    """Misma fecha de cierre y misma duración (con un mes de margen: 24 semanas son «6 meses»)."""
    if fin != periodo.fin or periodo.meses is None:
        return False
    return meses == periodo.meses or (meses > 0 and periodo.meses > 0 and abs(meses - periodo.meses) <= 1)


# --------------------------------------------------------------------------- ajuste de los estados

class _Celda(NamedTuple):
    """Una cifra del estado descargado que se buscará en el informe impreso."""
    fila: Fila
    c: int                   # columna
    etiqueta: str            # etiqueta XBRL
    periodo: object
    importe: float           # importe completo, en positivo
    tol: float


def _celdas(est: EstadoFinanciero) -> list:
    celdas = []
    for fila in est.filas_datos():
        if fila.unidad == "acciones":
            continue
        for c, (v, periodo, etiqueta) in enumerate(zip(fila.valores, est.periodos, fila.etiqueta_xbrl, strict=False)):
            if v and etiqueta:
                celdas.append(_Celda(fila, c, etiqueta, periodo, abs(v) * fila.multiplicador(est),
                                     tolerancia(fila, est)))
    return celdas


def _signo_impreso(tabla: dict, celda: _Celda) -> bool | None:
    """¿La cifra aparece en negativo en esta tabla?  None si no está o es ambiguo."""
    signos = set()
    for (etiqueta, fin, meses), hechos in tabla.items():
        if etiqueta != celda.etiqueta:
            continue
        es_saldo = meses == 0 and celda.periodo.meses not in (0, None)     # efectivo inicial/final en un flujo
        if es_saldo or _mismo_periodo(fin, meses, celda.periodo):
            signos |= {h.negativo for h in hechos if abs(h.valor - celda.importe) <= celda.tol}
    return signos.pop() if len(signos) == 1 else None


def _tablas_del_estado(tablas: list, celdas: list) -> list:
    """Tablas del informe que son este estado: las que contienen muchas de sus cifras, de más a menos."""
    aciertos = [sum(1 for celda in celdas if _signo_impreso(t, celda) is not None) for t in tablas]
    mejor = max(aciertos)
    if mejor < max(4, 0.25 * len(celdas)):
        return []                                  # no se localizó el estado en el informe
    orden = sorted(range(len(tablas)), key=lambda k: (-aciertos[k], k))
    return [tablas[k] for k in orden if aciertos[k] >= max(4, 0.25 * mejor)]


def _ajustar_signos(tablas: list, celdas: list) -> tuple:
    """Pone el signo impreso.  Devuelve (cambios, celdas cuya cifra no está en el estado impreso)."""
    cambios, halladas, ausentes = 0, set(), []
    for celda in celdas:
        negativo = next((s for s in (_signo_impreso(t, celda) for t in tablas) if s is not None), None)
        if negativo is None:
            if not any(etiqueta == celda.etiqueta and _mismo_periodo(fin, meses, celda.periodo)
                       for t in tablas for etiqueta, fin, meses in t):
                ausentes.append(celda)
            continue
        fila, c = celda.fila, celda.c
        halladas.add(id(fila))
        if (fila.valores[c] < 0) != negativo:
            fila.signo_sec[c] = fila.valores[c]
            fila.valores[c] = -fila.valores[c]
            cambios += 1
    # solo interesan las filas que el estado impreso sí muestra en otra columna
    return cambios, [celda for celda in ausentes if id(celda.fila) in halladas]


def _descuadres(est: EstadoFinanciero) -> int:
    """Cuántas sumas del estado no cuadran."""
    return sum(1 for p in comprobar_totales(est, de_pdf=False) if p.resultado != "ok")


def _quitar_ausentes(est: EstadoFinanciero, ausentes: list) -> int:
    """Deja en cero las cifras que el estado impreso muestra con un guion, si así cuadran más sumas."""
    if not ausentes:
        return 0
    antes = _descuadres(est)
    previos = [(celda.fila, celda.c, celda.fila.valores[celda.c]) for celda in ausentes]
    for fila, c, _ in previos:
        fila.valores[c] = 0.0
    if _descuadres(est) < antes:
        for fila, c, v in previos:
            fila.signo_sec[c] = v
        return len(previos)
    for fila, c, v in previos:
        fila.valores[c] = v
    return 0


def _lineas_omitidas(est: EstadoFinanciero, html: str, tablas: list) -> list:
    """Líneas que el estado impreso muestra y los datos de la SEC no traen -> [(fila que la precede, Fila)]."""
    indice = {}                                    # etiqueta XBRL -> índice de su fila en el estado
    for k, f in enumerate(est.filas):
        for etiqueta in filter(None, f.etiqueta_xbrl):
            indice.setdefault(etiqueta, k)
    nuevas = {}                                    # etiqueta XBRL -> (índice de la fila anterior, Fila)
    for tabla in tablas:
        anterior = None                            # última fila conocida que precede a cada cifra
        hechos = sorted(((h, clave) for clave, lista in tabla.items() for h in lista), key=lambda x: x[0].orden)
        for h, (etiqueta, fin, meses) in hechos:
            if etiqueta in indice:
                anterior = indice[etiqueta]
                continue
            c = next((c for c, p in enumerate(est.periodos) if _mismo_periodo(fin, meses, p)), None)
            if c is None or anterior is None or h.desglose or not h.monetario:
                continue
            nombre, en_texto = _renglon(html, h.posicion)
            if en_texto or not nombre:
                continue                           # cifra citada dentro de un texto, no una línea propia
            if etiqueta not in nuevas:
                base, ncol = est.filas[anterior], len(est.periodos)
                nuevas[etiqueta] = (anterior, Fila(
                    etiqueta=nombre[:150], seccion=base.seccion, valores=[0.0] * ncol, nivel=base.nivel,
                    sec=[""] * ncol, etiqueta_xbrl=[etiqueta] * ncol, nota=NOTA_LINEA_IMPRESA))
            nuevas[etiqueta][1].valores[c] = (-h.valor if h.negativo else h.valor) / est.escala
    return [(k, f) for k, f in nuevas.values() if any(f.valores)]


def _anadir_omitidas(est: EstadoFinanciero, omitidas: list) -> int:
    """Inserta las líneas omitidas en su lugar, si así cuadran más sumas."""
    if not omitidas:
        return 0
    antes, previas = _descuadres(est), list(est.filas)
    for anterior, fila in sorted(omitidas, key=lambda x: x[0])[::-1]:         # de abajo arriba: conserva los índices
        est.filas.insert(anterior + 1, fila)
    if _descuadres(est) < antes:
        return len(omitidas)
    est.filas = previas
    return 0


def ajustar_al_impreso(doc: Documento, html: str) -> int:
    """Deja cada estado como aparece en el informe impreso.

    1. Pone a cada cifra el signo con que aparece impresa.
    2. Deja en cero las cifras que la SEC incluye pero el estado impreso no muestra.
    3. Añade las líneas que el estado impreso muestra y los datos de la SEC omiten.
    Los pasos 2 y 3 cambian el contenido del estado, así que solo se conservan si con ellos
    cuadran sumas que antes no cuadraban.  Devuelve cuántas cifras cambió; el valor original
    de la SEC queda en `fila.signo_sec`.
    """
    tablas = leer_informe(html)
    cambios = 0
    for est in doc.estados:
        celdas = _celdas(est)
        propias = _tablas_del_estado(tablas, celdas) if tablas and celdas else []
        if not propias:
            continue
        ajustes, ausentes = _ajustar_signos(propias, celdas)
        cambios += ajustes + _quitar_ausentes(est, ausentes)
        cambios += _anadir_omitidas(est, _lineas_omitidas(est, html, propias))
    return cambios
