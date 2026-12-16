"""Series de tiempo por empresa: una fila por informe y una columna por partida.

A partir de la base de datos (una fila por dato) se construyen, para cada
empresa:

  * «TICKER Trimestral»  – una fila por trimestre.  Resultados y flujos de
    efectivo muestran el trimestre aislado; el cuarto trimestre se obtiene
    restando al año los nueve meses.  El balance es el saldo al cierre.
  * «TICKER Anual»       – una fila por 10-K, con los doce meses.

Este módulo solo construye los datos; las hojas se escriben en hojas_series.py.

Reglas de limpieza:
  * Todo en una sola unidad: USD millones (utilidad por acción en USD y número
    de acciones en millones), venga el informe en miles, millones o dólares.
  * Una partida que cambia de nombre de un año a otro queda en una sola columna.
  * Si una partida no existe en un período la celda queda vacía; cero solo
    cuando el informe muestra un guion.
  * Cada fila usa solo las cifras de su propio informe.  Si un informe
    posterior cambió una cifra (reexpresión), se anota en un comentario.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import NamedTuple

from .glosario import traducir
from .modelos import ESTADOS

TIPOS = ["ER", "ESF", "EFE"]
FIJAS_TRIMESTRAL = ["Fecha de cierre", "Informe", "Año fiscal", "Trimestre", "Verificación", "Cifras calculadas"]
FIJAS_ANUAL = ["Fecha de cierre", "Informe", "Año fiscal", "Verificación"]
EFECTIVO_INICIAL, EFECTIVO_FINAL = "Efectivo al inicio del período", "Efectivo al final del período"
_TIPO_POR_NOMBRE = {ESTADOS[t]: t for t in TIPOS}
_EN_INGLES = {"ER": "Income statement", "ESF": "Balance sheet", "EFE": "Cash flow"}
# entre el cierre de un 10-Q y el del 10-K de su mismo año fiscal hay, como mucho, tres trimestres largos
_MAX_DIAS_AL_CIERRE = 320


# --------------------------------------------------------------------------- modelo

@dataclass
class Informe:
    """Un 10-K o un 10-Q de la empresa."""
    doc: str                    # identificador del documento
    formulario: str             # 10-K | 10-Q
    fin: dt.date
    resultado: str = ""         # semáforo de la verificación
    anio: int | None = None     # año fiscal
    trimestre: int | None = None  # 1-4 (4 = cierre anual)

    @property
    def nombre(self) -> str:
        return f"{self.formulario} {self.anio}" if self.anio else self.formulario


@dataclass
class FilaInforme:
    """Una línea de un estado, con todas las cifras que trae ese informe."""
    doc: str
    tipo: str                   # ER | ESF | EFE
    seccion: str
    etiqueta: str
    orden: int
    estandar: str
    unidad: str                 # monetario | por_accion | acciones
    etiquetas_xbrl: list = field(default_factory=list)
    registros: dict = field(default_factory=dict)   # (cierre, meses) -> registro de la base de datos


@dataclass
class Columna:
    """Una partida, reunida de todos los informes de la empresa."""
    tipo: str                   # ER | ESF | EFE
    etiqueta: str               # nombre en inglés, del informe más reciente
    seccion: str = ""
    estandar: str = ""          # nombre en español
    unidad: str = "monetario"   # monetario | por_accion | acciones
    claves: set = field(default_factory=set)       # (etiqueta, sección) normalizadas
    nombres: list = field(default_factory=list)    # nombres originales usados en los informes
    etiquetas_xbrl: list = field(default_factory=list)
    filas: dict = field(default_factory=dict)      # documento -> FilaInforme
    titulo: str = ""            # encabezado final (único en la tabla)

    def registro(self, doc: str, cierre: dt.date, meses: int) -> dict | None:
        fila = self.filas.get(doc)
        return fila.registros.get((cierre, meses)) if fila else None

    def tiene_dato_propio(self, informe: Informe) -> bool:
        """¿El informe presenta esta partida para su propio cierre (y no solo como comparativo)?"""
        fila = self.filas.get(informe.doc)
        return fila is not None and any(cierre == informe.fin for cierre, _ in fila.registros)

    @property
    def espanol(self) -> str:
        """Nombre en español: la cuenta estándar o, si no tiene, la traducción del glosario."""
        return self.estandar or traducir(self.tipo, self.etiqueta)


@dataclass
class Celda:
    """Una cifra de la serie; valor None = el informe no presenta la partida."""
    valor: float | None = None
    calculada: bool = False
    comentario: str = ""


class FilaSerie(NamedTuple):
    """Una fila de la serie: un informe y su cifra en cada columna."""
    informe: Informe
    nota: str                   # qué cifras se calcularon
    celdas: list


@dataclass
class Serie:
    clave: str                  # ticker o nombre corto, para nombrar hojas y tablas
    empresa: str
    informes: list
    columnas: list
    trimestral: list = field(default_factory=list)   # [FilaSerie]
    anual: list = field(default_factory=list)        # [FilaSerie]


# --------------------------------------------------------------------------- utilidades

def normalizar_nombre(texto: str) -> str:
    """Nombre comparable: sin mayúsculas, puntuación ni paréntesis («Net income (loss)» = «Net income»)."""
    t = re.sub(r"\([^)]*\)", " ", str(texto or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def en_unidad_de_serie(registro: dict, unidad: str) -> float:
    """Valor en USD millones, USD por acción o millones de acciones, según la unidad de la columna."""
    if unidad == "por_accion":
        return registro["Valor reportado"]
    return registro["Valor completo (sin escala)"] / 1e6


def _tipo_unidad(unidad) -> str:
    """Unidad de la base de datos («USD millones») -> monetario | por_accion | acciones."""
    u = str(unidad or "")
    if u == "USD por acción":
        return "por_accion"
    if u.startswith("Acciones"):
        return "acciones"
    return "monetario"


def _fecha(v):
    if isinstance(v, dt.datetime):
        return v.date()
    return v if isinstance(v, dt.date) else None


def _entero(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _clave_empresa(r: dict) -> str:
    return str(r.get("Ticker") or r.get("Empresa") or "").strip()


def _cifra(v: float) -> str:
    t = f"{abs(v):,.2f}".rstrip("0").rstrip(".")
    return f"({t})" if v < 0 else t


# --------------------------------------------------------------------------- lectura de la base de datos

def _leer_filas(bd: list, empresa: str) -> dict:
    """{(documento, tipo): [FilaInforme…]} en el orden del estado, sin desgloses ni trimestres calculados."""
    indice = {}
    for r in bd:
        if _clave_empresa(r) != empresa or r.get("Desglose") or r.get("Valor reportado") is None \
                or str(r.get("Origen") or "").startswith("Calculado"):
            continue
        tipo = _TIPO_POR_NOMBRE.get(r.get("Estado financiero"))
        fecha, meses = _fecha(r.get("Fecha de cierre")), _entero(r.get("Meses"))
        if tipo is None or fecha is None or meses is None:
            continue
        doc, seccion, etiqueta = r.get("Documento"), r.get("Sección") or "", r.get("Cuenta (original)") or ""
        orden = r.get("Orden") or 0
        fila = indice.setdefault((doc, tipo, seccion, etiqueta, orden), FilaInforme(
            doc, tipo, seccion, etiqueta, orden, r.get("Cuenta estándar") or "", _tipo_unidad(r.get("Unidad"))))
        fila.registros.setdefault((fecha, meses), r)
        concepto = r.get("Etiqueta XBRL")
        if concepto and concepto not in fila.etiquetas_xbrl:
            fila.etiquetas_xbrl.append(concepto)
    por_estado = {}
    for fila in sorted(indice.values(), key=lambda f: f.orden):
        por_estado.setdefault((fila.doc, fila.tipo), []).append(fila)
    return por_estado


def meses_propios(filas: list, fin: dt.date) -> list:
    """Duraciones (en meses) que el informe presenta para su propio cierre, de menor a mayor."""
    return sorted({m for f in filas for (fecha, m) in f.registros if fecha == fin and m > 0})


def meses_acumulados(meses: list, formulario: str) -> int | None:
    """Meses del año fiscal que acumula el informe a su cierre, entre las duraciones que presenta.

    Un 10-Q puede traer además una columna de doce meses móviles (Amazon): esa no cuenta.
    """
    if formulario == "10-K":
        return max([m for m in meses if m >= 11] or meses, default=None)
    return max([m for m in meses if m <= 10], default=None)


# --------------------------------------------------------------------------- año fiscal

def _trimestre(informe: Informe, acumulado: int, declarado: str) -> int | None:
    """1-4 según los meses acumulados que presenta el informe o, si no los trae, lo declarado («Q2»)."""
    if informe.formulario == "10-K":
        return 4
    for trimestre, maximo in ((1, 4), (2, 7), (3, 10)):
        if 0 < acumulado <= maximo:
            return trimestre
    m = re.match(r"Q([1-3])$", declarado)
    return int(m.group(1)) if m else None


def _completar_anios(informes: list):
    """Deduce por fechas el año fiscal de los informes que no lo traen (los leídos de un PDF).

    Un 10-Q pertenece al año fiscal del 10-K que lo cierra.  `ajuste` recoge que hay empresas que
    nombran el año fiscal con el anterior al de su cierre (Target cierra el 2021 en enero de 2022).
    """
    anuales = [i for i in informes if i.formulario == "10-K"]
    diferencias = Counter(i.anio - i.fin.year for i in anuales if i.anio)
    ajuste = diferencias.most_common(1)[0][0] if diferencias else 0
    for k in anuales:
        k.anio = k.anio or k.fin.year + ajuste
    for q in informes:
        if q.formulario == "10-K" or q.anio:
            continue
        cierre = next((k for k in anuales if 0 < (k.fin - q.fin).days <= _MAX_DIAS_AL_CIERRE), None)
        previo = next((k for k in reversed(anuales) if 0 < (q.fin - k.fin).days <= _MAX_DIAS_AL_CIERRE), None)
        if cierre is not None:
            q.anio = cierre.anio
        elif previo is not None:
            q.anio = previo.anio + 1
        else:
            dias_al_cierre = (4 - q.trimestre) * 91 - 15 if q.trimestre else 0
            q.anio = (q.fin + dt.timedelta(days=dias_al_cierre)).year + ajuste


# --------------------------------------------------------------------------- columnas

def _buscar_columna(columnas: list, fila: FilaInforme, despues_de: int) -> int | None:
    """Índice de la columna donde va la fila, o None si es una partida nueva.

    Por orden de confianza: misma cuenta estándar, mismo nombre y sección, mismo nombre, o misma
    etiqueta oficial de la SEC.  A igualdad, se prefiere la que sigue el orden del estado.
    """
    etiqueta, seccion = normalizar_nombre(fila.etiqueta), normalizar_nombre(fila.seccion)
    libres = [(k, c) for k, c in enumerate(columnas)
              if fila.doc not in c.filas and c.unidad == fila.unidad
              and not (c.estandar and fila.estandar and c.estandar != fila.estandar)]
    reglas = (
        lambda c: bool(fila.estandar) and c.estandar == fila.estandar,
        lambda c: (etiqueta, seccion) in c.claves,
        lambda c: any(e == etiqueta for e, _ in c.claves),
        lambda c: any(t in c.etiquetas_xbrl for t in fila.etiquetas_xbrl),
    )
    for regla in reglas:
        candidatas = [k for k, c in libres if regla(c)]
        if candidatas:
            return next((k for k in candidatas if k > despues_de), candidatas[0])
    return None


def _alinear(informes: list, filas: dict) -> list:
    """Reúne en una misma columna la misma partida de todos los informes.

    Se recorre del informe más reciente al más antiguo.  Una partida que no encaja en ninguna
    columna abre una nueva, junto a la que la precede en su estado.
    """
    columnas = {t: [] for t in TIPOS}
    for inf in sorted(informes, key=lambda i: (i.fin, i.formulario == "10-K"), reverse=True):
        for tipo, cols in columnas.items():
            posicion = -1
            for fila in filas.get((inf.doc, tipo), []):
                hallada = _buscar_columna(cols, fila, posicion)
                if hallada is None:
                    posicion += 1
                    cols.insert(posicion, Columna(tipo, fila.etiqueta, fila.seccion, fila.estandar, fila.unidad))
                else:
                    posicion = hallada
                _anadir_a_columna(cols[posicion], fila)
    todas = [c for t in TIPOS for c in columnas[t]]
    for c in todas:
        # Algunos informes muestran el nombre técnico de la SEC («Proceeds from Maturities, Prepayments
        # and Calls of Debt Securities») en lugar del que usa la empresa: se prefiere el de la empresa.
        c.etiqueta = next((n for n in c.nombres if not _es_nombre_tecnico(n)), c.nombres[0])
    return todas


def _anadir_a_columna(col: Columna, fila: FilaInforme):
    col.estandar = col.estandar or fila.estandar
    col.claves.add((normalizar_nombre(fila.etiqueta), normalizar_nombre(fila.seccion)))
    if fila.etiqueta not in col.nombres:
        col.nombres.append(fila.etiqueta)
    col.etiquetas_xbrl += [t for t in fila.etiquetas_xbrl if t not in col.etiquetas_xbrl]
    col.filas[fila.doc] = fila


def _es_nombre_tecnico(nombre: str) -> bool:
    """Nombre con casi todas las palabras en mayúscula inicial, propio de la taxonomía de la SEC."""
    palabras = [p for p in re.findall(r"[A-Za-z][A-Za-z'-]*", nombre) if len(p) > 3]
    if len(palabras) < 2 or nombre.isupper():
        return False
    return sum(1 for p in palabras if p[0].isupper()) / len(palabras) >= 0.7


def _titular(columnas: list):
    """Encabezado de cada columna: el nombre en inglés tal como sale en el informe.

    Excel exige que los encabezados de una tabla no se repitan.  Solo cuando un nombre se repite
    («Other» en inversión y en financiamiento, «Net income» en resultados y en flujos) se le añade
    la sección o el estado.
    """
    repetidas = Counter((c.tipo, c.etiqueta.lower()) for c in columnas)
    usados = {n.lower() for n in FIJAS_TRIMESTRAL}
    for c in columnas:
        base = re.sub(r"\s+", " ", c.etiqueta).strip()[:200] or "(sin nombre)"
        if repetidas[(c.tipo, c.etiqueta.lower())] > 1 and c.seccion:
            base = f"{base} — {c.seccion}"[:240]          # se repite dentro del mismo estado
        candidatos = [base, f"{base} ({_EN_INGLES[c.tipo]})"]
        candidatos += [f"{base} ({_EN_INGLES[c.tipo]} {n})" for n in range(2, len(columnas) + 3)]
        c.titulo = next(t for t in candidatos if t.lower() not in usados)
        usados.add(c.titulo.lower())


# --------------------------------------------------------------------------- filas de la serie

def celda_reportada(col: Columna, inf: Informe, meses: int | None, informes: list) -> Celda:
    """Cifra tal como figura en el informe, con un comentario si otro informe la reexpresó después."""
    registro = col.registro(inf.doc, inf.fin, meses) if meses is not None else None
    if registro is None:
        return Celda()
    return Celda(en_unidad_de_serie(registro, col.unidad), comentario=_reexpresion(col, inf, meses, registro, informes))


def _reexpresion(col: Columna, inf: Informe, meses: int, registro: dict, informes: list) -> str:
    """Texto para el comentario si otro informe muestra otra cifra para el mismo período."""
    def escala(r):
        return abs(r["Valor completo (sin escala)"] / r["Valor reportado"]) if r["Valor reportado"] else 1

    notas = set()
    for otro_inf in informes:
        otro = col.registro(otro_inf.doc, inf.fin, meses)
        if otro_inf.doc == inf.doc or otro is None:
            continue
        if col.unidad == "por_accion":
            distinto = abs(otro["Valor reportado"] - registro["Valor reportado"]) > 0.006
        else:
            distinto = (abs(otro["Valor completo (sin escala)"] - registro["Valor completo (sin escala)"])
                        > 0.6 * max(escala(registro), escala(otro)))
        if distinto:
            notas.add(f"{otro_inf.nombre} (cierre {otro_inf.fin.strftime('%d/%m/%Y')}) muestra "
                      f"{_cifra(en_unidad_de_serie(otro, col.unidad))}")
    if not notas:
        return ""
    return "Cifra reexpresada después. Aquí figura la original del informe; " + "; ".join(sorted(notas)) + "."


class _ConstructorFilas:
    """Calcula las filas trimestrales y anuales de una empresa."""

    def __init__(self, informes: list, columnas: list, filas: dict):
        self.informes, self.columnas = informes, columnas
        self.duraciones = {(i.doc, t): meses_propios(filas.get((i.doc, t), []), i.fin) for i in informes for t in TIPOS}
        self.acumulados = {(i.doc, t): meses_acumulados(self.duraciones[(i.doc, t)], i.formulario)
                           for i in informes for t in TIPOS}
        self.col_efectivo_final = next((c for c in columnas if c.tipo == "EFE" and c.estandar == EFECTIVO_FINAL), None)

    def anual(self, inf: Informe) -> FilaSerie:
        return FilaSerie(inf, "", [
            celda_reportada(c, inf, 0 if c.tipo == "ESF" else self.acumulados[(inf.doc, c.tipo)], self.informes)
            for c in self.columnas])

    def trimestral(self, inf: Informe) -> FilaSerie:
        previo = self._trimestre_anterior(inf)
        restas = {}                   # tipo de estado -> «12M − 9M», si alguna cifra se obtuvo por resta
        celdas = []
        for col in self.columnas:
            celda = self._celda_trimestral(col, inf, previo)
            if celda.calculada and col.estandar != EFECTIVO_INICIAL:
                restas[col.tipo] = f"{self._acumulado_de(inf, col.tipo)}M − {self._acumulado_de(previo, col.tipo)}M"
            celdas.append(celda)
        notas = []
        for tipo, nombre in (("ER", "Resultados"), ("EFE", "Flujo de efectivo")):
            if tipo in restas:
                notas.append(f"{nombre}: {restas[tipo]}")
            elif self._solo_acumulado(inf, tipo) and not self._acumulado_de(previo, tipo):
                notas.append(f"{nombre}: sin calcular, falta el informe del trimestre anterior")
        return FilaSerie(inf, "; ".join(notas) or "No", celdas)

    def _trimestre_anterior(self, inf: Informe) -> Informe | None:
        if not inf.trimestre:
            return None
        return next((p for p in reversed(self.informes)
                     if 60 <= (inf.fin - p.fin).days <= 135 and p.trimestre == inf.trimestre - 1), None)

    def _acumulado_de(self, inf: Informe | None, tipo: str) -> int | None:
        return self.acumulados[(inf.doc, tipo)] if inf else None

    def _solo_acumulado(self, inf: Informe, tipo: str) -> bool:
        """¿El informe presenta el estado solo acumulado, sin el trimestre aislado?"""
        return self.acumulados[(inf.doc, tipo)] is not None and self.duraciones[(inf.doc, tipo)][0] > 4

    def _celda_trimestral(self, col: Columna, inf: Informe, previo: Informe | None) -> Celda:
        if col.tipo == "ESF":
            return celda_reportada(col, inf, 0, self.informes)
        acumulado = self.acumulados[(inf.doc, col.tipo)]
        if acumulado is None or inf.doc not in col.filas:
            return Celda()
        if col.estandar == EFECTIVO_FINAL:
            return celda_reportada(col, inf, acumulado, self.informes)
        if not self._solo_acumulado(inf, col.tipo):
            return celda_reportada(col, inf, self.duraciones[(inf.doc, col.tipo)][0], self.informes)
        if col.estandar == EFECTIVO_INICIAL:
            # el efectivo con que empieza el trimestre es el final del trimestre anterior
            valor = self._valor(self.col_efectivo_final, previo)
            return Celda(valor, calculada=valor is not None)
        if col.unidad != "monetario":
            return Celda()                          # por acción o n.º de acciones: no se restan
        total, antes = self._valor(col, inf), self._valor(col, previo)
        if total is None or antes is None:
            return Celda()                          # falta el informe anterior, o no trae esa partida
        return Celda(round(total - antes, 6), calculada=True)

    def _valor(self, col: Columna | None, inf: Informe | None) -> float | None:
        """Cifra acumulada de la partida en ese informe."""
        meses = self._acumulado_de(inf, col.tipo) if col else None
        registro = col.registro(inf.doc, inf.fin, meses) if meses else None
        return en_unidad_de_serie(registro, col.unidad) if registro else None


# --------------------------------------------------------------------------- construcción

def _informes_de(empresa: str, lista_docs: list) -> dict:
    """{documento: (Informe, registro de la hoja Documentos)} de los 10-K y 10-Q, en orden cronológico."""
    hallados = {}
    for r in lista_docs:
        fin = _fecha(r.get("Fin del período"))
        if _clave_empresa(r) == empresa and r.get("Formulario") in ("10-K", "10-Q") and fin is not None:
            hallados.setdefault(r["Documento"], (Informe(
                r["Documento"], r["Formulario"], fin, str(r.get("Resultado") or ""), _entero(r.get("Año fiscal"))), r))
    return dict(sorted(hallados.items(), key=lambda kv: (kv[1][0].fin, kv[1][0].formulario == "10-K")))


def _construir_serie(empresa: str, bd: list, lista_docs: list) -> Serie | None:
    hallados = _informes_de(empresa, lista_docs)
    if not hallados:
        return None
    informes = [inf for inf, _ in hallados.values()]
    filas = _leer_filas(bd, empresa)
    columnas = _alinear(informes, filas)
    constructor = _ConstructorFilas(informes, columnas, filas)
    for inf, registro in hallados.values():
        acumulado = max(constructor.acumulados[(inf.doc, t)] or 0 for t in ("ER", "EFE"))
        inf.trimestre = _trimestre(inf, acumulado, str(registro.get("Período fiscal") or ""))
    _completar_anios(informes)
    trimestral = [constructor.trimestral(i) for i in informes]
    anual = [constructor.anual(i) for i in informes if i.formulario == "10-K"]
    # fuera las columnas sin ningún dato propio (solo aparecían como comparativo)
    utiles = [k for k in range(len(columnas)) if any(f.celdas[k].valor is not None for f in trimestral + anual)]
    if not utiles:
        return None
    nombre = next((r["Empresa"] for _, r in reversed(hallados.values()) if r.get("Empresa")), empresa)
    serie = Serie(empresa, nombre, informes, [columnas[k] for k in utiles],
                  *([f._replace(celdas=[f.celdas[k] for k in utiles]) for f in filas_serie]
                    for filas_serie in (trimestral, anual)))
    _titular(serie.columnas)
    return serie


def construir(bd: list, lista_docs: list) -> list:
    """Devuelve una Serie por empresa, a partir de las hojas «Base de datos» y «Documentos»."""
    empresas = dict.fromkeys(filter(None, map(_clave_empresa, lista_docs)))
    return [s for s in (_construir_serie(e, bd, lista_docs) for e in empresas) if s is not None]
