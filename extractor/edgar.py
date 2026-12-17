"""Descarga directa de estados financieros desde la SEC (EDGAR), sin PDF.

Flujo:
  1. buscar_empresas("apple" o "AAPL")  -> lista de empresas
  2. listar_informes(empresa)           -> sus 10-K y 10-Q, con año fiscal
  3. descargar_informe(informe)         -> Documento con los estados financieros

Los estados se leen de las páginas "R" que la SEC genera para cada informe a
partir de sus datos XBRL (FilingSummary.xml indica cuál es cada estado).  Son
las mismas cifras oficiales, ya ordenadas y con su etiqueta XBRL por fila.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from collections import Counter
from dataclasses import dataclass

from . import impreso, paginas_r, sec
from .modelos import CAMBIOS_PATRIMONIO, Documento

FORMULARIOS = ("10-K", "10-Q")
ARCHIVOS = "https://www.sec.gov/Archives/edgar/data"

DIAS_TRIMESTRE = 91.3
# entre el cierre de un 10-Q y el del 10-K de su mismo año fiscal hay, como mucho, tres trimestres largos
MAX_DIAS_AL_CIERRE = 320


@dataclass
class Empresa:
    cik: int
    ticker: str
    nombre: str

    @property
    def texto(self) -> str:
        return f"{self.nombre} ({self.ticker})" if self.ticker else self.nombre


@dataclass
class Informe:
    empresa: Empresa
    formulario: str
    fin: dt.date                 # cierre del período informado
    presentado: dt.date
    acceso: str                  # número de acceso, con guiones
    doc_principal: str
    anio_fiscal: int
    periodo_fiscal: str          # FY, Q1, Q2, Q3
    declarado: str = ""          # lo que la empresa declaró, solo si difiere de lo deducido por fechas

    @property
    def carpeta(self) -> str:
        return f"{ARCHIVOS}/{self.empresa.cik}/{self.acceso.replace('-', '')}"

    @property
    def url(self) -> str:
        return f"{self.carpeta}/{self.doc_principal}"

    @property
    def identificador(self) -> str:
        quien = self.empresa.ticker or self.empresa.nombre[:10].strip()
        return f"{quien} {self.formulario} {self.fin.isoformat()}"


# --------------------------------------------------------------------------- búsqueda

def buscar_empresas(texto: str, correo: str, maximo: int = 40) -> list:
    """Busca por ticker exacto o por parte del nombre."""
    texto = texto.strip()
    if not texto:
        return []
    datos = json.loads(sec.descargar("https://www.sec.gov/files/company_tickers.json", correo))
    q = texto.lower()
    exactos, empiezan, contienen, vistos = [], [], [], set()
    for d in datos.values():
        e = Empresa(int(d["cik_str"]), str(d.get("ticker") or "").upper(), str(d.get("title") or ""))
        if e.ticker.lower() == q:
            exactos.append(e)
        elif e.nombre.lower().startswith(q):
            empiezan.append(e)
        elif q in e.nombre.lower():
            contienen.append(e)
    resultado = []
    for e in exactos + empiezan + contienen:
        if e.cik in vistos:
            continue            # una empresa con varias clases de acciones aparece varias veces
        vistos.add(e.cik)
        resultado.append(e)
    return resultado[:maximo]


def _anio_fiscal_estimado(fin: dt.date, cierre_mmdd: str, formulario: str):
    """Respaldo si la SEC no informa el año fiscal: se deduce del cierre fiscal de la empresa."""
    try:
        mes, dia = int(cierre_mmdd[:2]), int(cierre_mmdd[2:])
    except (ValueError, TypeError):
        mes, dia = 12, 31
    if formulario == "10-K":
        return fin.year, "FY"
    cierre = dt.date(fin.year, mes, min(dia, 28))
    anio = fin.year if fin <= cierre + dt.timedelta(days=10) else fin.year + 1
    cierre_previo = dt.date(anio - 1, mes, min(dia, 28))
    return anio, _trimestre(cierre_previo, fin)


def _trimestre(inicio: dt.date, fin: dt.date) -> str:
    """Q1, Q2 o Q3 según los días transcurridos desde el cierre del año fiscal anterior."""
    return f"Q{max(1, min(3, round((fin - inicio).days / DIAS_TRIMESTRE)))}"


def _expediente(cik: int, correo: str):
    """Devuelve (ficha de la empresa, bloques con todos los informes que presentó a la SEC)."""
    ficha = json.loads(sec.descargar(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", correo))
    bloques = [ficha["filings"]["recent"]]
    for extra in ficha["filings"].get("files", []):
        try:
            bloques.append(json.loads(sec.descargar(f"https://data.sec.gov/submissions/{extra['name']}", correo)))
        except Exception:  # noqa: BLE001  (sin los bloques antiguos, se sigue con los recientes)
            break
    return ficha, bloques


def _anios_declarados(cik: int, correo: str) -> dict:
    """{número de acceso: (año fiscal, período)} según los datos que presentó la propia empresa."""
    try:
        hechos = json.loads(sec.descargar(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", correo))
    except Exception:  # noqa: BLE001  (si no se puede consultar, el año se deduce de las fechas)
        return {}
    conteo = {}
    for taxonomia in (hechos.get("facts") or {}).values():
        for cuerpo in taxonomia.values():
            for lista in (cuerpo.get("units") or {}).values():
                for h in lista:
                    if h.get("form") in FORMULARIOS and h.get("fy") and h.get("fp"):
                        conteo.setdefault(h["accn"], Counter())[(int(h["fy"]), str(h["fp"]))] += 1
    return {acceso: c.most_common(1)[0][0] for acceso, c in conteo.items()}


def listar_informes(empresa: Empresa, correo: str) -> list:
    """Devuelve los 10-K y 10-Q de la empresa con datos estructurados, del más reciente al más antiguo."""
    ficha, bloques = _expediente(empresa.cik, correo)
    empresa.nombre = ficha.get("name") or empresa.nombre
    empresa.ticker = empresa.ticker or next(iter(ficha.get("tickers") or []), "")
    declarados = _anios_declarados(empresa.cik, correo)
    informes = []
    for b in bloques:
        for i, formulario in enumerate(b.get("form", [])):
            con_datos = not b.get("isXBRL") or b["isXBRL"][i]
            if formulario not in FORMULARIOS or not b["reportDate"][i] or not con_datos:
                continue
            fin, acceso = dt.date.fromisoformat(b["reportDate"][i]), b["accessionNumber"][i]
            anio, periodo = declarados.get(acceso) or _anio_fiscal_estimado(fin, ficha.get("fiscalYearEnd"), formulario)
            informes.append(Informe(empresa, formulario, fin, dt.date.fromisoformat(b["filingDate"][i]), acceso,
                                    b["primaryDocument"][i], anio, "FY" if formulario == "10-K" else periodo))
    _ordenar_por_anio_fiscal(informes)
    informes.sort(key=lambda x: x.fin, reverse=True)
    return informes


def _ordenar_por_anio_fiscal(informes: list):
    """Asigna año y trimestre fiscal por fechas, no por la etiqueta que declaró la empresa.

    La etiqueta de año fiscal que cada empresa pone en sus informes trimestrales a veces está
    equivocada (NVIDIA rotuló como «2020» los dos primeros trimestres de su año fiscal 2021).
    Las fechas no engañan: un 10-Q pertenece al año fiscal del 10-K que lo cierra, es decir, el
    primer 10-K con fecha de cierre posterior.  El nombre del año se toma del 10-K.
    """
    anuales = sorted((i for i in informes if i.formulario == "10-K"), key=lambda x: x.fin)
    # Nombre del año fiscal de cada 10-K.  Los 10-K se numeran de forma consecutiva según sus fechas
    # y se ancla la numeración en lo que declara la mayoría de ellos, de modo que una etiqueta
    # equivocada en un informe aislado no produce años repetidos ni saltos.
    orden, bases = [], Counter()
    for n, k in enumerate(anuales):
        paso = 0 if n == 0 else max(1, round((k.fin - anuales[n - 1].fin).days / 365.25))
        orden.append((orden[-1] if orden else 0) + paso)
        if k.anio_fiscal - k.fin.year in (0, -1):
            bases[k.anio_fiscal - orden[-1]] += 1
    if bases:
        base = bases.most_common(1)[0][0]
        for k, posicion in zip(anuales, orden, strict=True):
            if k.anio_fiscal != base + posicion:
                k.declarado = f"año fiscal {k.anio_fiscal}"
                k.anio_fiscal = base + posicion
    for q in informes:
        if q.formulario != "10-Q":
            continue
        original = (q.anio_fiscal, q.periodo_fiscal)
        cierre = next((k for k in anuales if 0 < (k.fin - q.fin).days <= MAX_DIAS_AL_CIERRE), None)
        previo = next((k for k in reversed(anuales) if 0 < (q.fin - k.fin).days <= MAX_DIAS_AL_CIERRE), None)
        if cierre is not None:
            q.anio_fiscal = cierre.anio_fiscal
            inicio = previo.fin if previo is not None else cierre.fin - dt.timedelta(days=365)
        elif previo is not None:
            q.anio_fiscal = previo.anio_fiscal + 1          # año fiscal aún en curso
            inicio = previo.fin
        else:
            continue                                         # sin 10-K cercano: se deja lo declarado
        q.periodo_fiscal = _trimestre(inicio, q.fin)
        if (q.anio_fiscal, q.periodo_fiscal) != original:
            q.declarado = f"año fiscal {original[0]} {original[1]}"


# --------------------------------------------------------------------------- descarga

def fecha_presentacion(doc: Documento, correo: str) -> dt.date | None:
    """Fecha en que el informe se presentó a la SEC (la consulta si el documento vino de un PDF)."""
    if doc.presentado or not doc.cik:
        return doc.presentado
    m = re.search(r"/(\d{10})(\d{2})(\d{6})/", doc.url_sec)
    acceso = "-".join(m.groups()) if m else ""
    cierre = doc.fin_periodo.isoformat() if doc.fin_periodo else ""
    _, bloques = _expediente(int(doc.cik), correo)
    for b in bloques:
        for i, numero in enumerate(b.get("accessionNumber", [])):
            mismo = numero == acceso if acceso else (b["form"][i], b["reportDate"][i]) == (doc.formulario, cierre)
            if mismo and b["filingDate"][i]:
                doc.presentado = dt.date.fromisoformat(b["filingDate"][i])
                return doc.presentado
    return None


def _descargar_estados(doc: Documento, informe: Informe, correo: str):
    """Añade al documento los estados financieros que encuentra en las páginas R del informe."""
    try:
        indice = sec.descargar(f"{informe.carpeta}/FilingSummary.xml", correo).decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        doc.error = f"La SEC no tiene datos estructurados para este informe ({e})."
        return
    for tipo, titulo, archivo in paginas_r.estados_del_indice(indice):
        if tipo == "PAT":
            doc.no_incluidos.append(CAMBIOS_PATRIMONIO)
            continue
        url = f"{informe.carpeta}/{archivo}"
        try:
            est = paginas_r.leer_estado(sec.descargar(url, correo), tipo, titulo, informe.formulario)
        except Exception as e:  # noqa: BLE001  (un estado ilegible no impide leer los demás)
            doc.avisos.append(f"No se pudo leer «{titulo}»: {e}")
            doc.no_leidos.append(titulo)
            continue
        if est is None:
            doc.avisos.append(f"No se pudo interpretar «{titulo}».")
            doc.no_leidos.append(titulo)
            continue
        est.url = url
        doc.estados.append(est)
    doc.ordenar_estados()
    if not doc.estados:
        doc.error = "No se encontraron estados financieros en los datos de la SEC para este informe."
    else:
        doc.avisos += [f"No se encontró el {nombre}." for nombre in doc.estados_que_faltan()]


def _guardar_copia(doc: Documento, informe: Informe, contenido: bytes, carpeta: str):
    """Guarda en disco el informe original (.htm)."""
    nombre = re.sub(r'[\\/:*?"<>|]', "-", informe.identificador)
    try:
        os.makedirs(carpeta, exist_ok=True)
        destino = os.path.join(carpeta, f"{nombre}.htm")
        with open(destino, "wb") as fh:
            fh.write(contenido)
        doc.copia_local = destino
    except OSError as e:
        doc.avisos.append(f"No se pudo guardar la copia del informe original: {e}")


def descargar_informe(informe: Informe, correo: str, carpeta_copia: str = "") -> Documento:
    """Descarga los estados financieros de un informe y devuelve un Documento.

    Los problemas no interrumpen el proceso: quedan en `doc.error` (no hay datos utilizables) o
    en `doc.avisos` (faltó algo).
    """
    doc = Documento(ruta=informe.url, archivo=informe.doc_principal, empresa=informe.empresa.nombre,
                    ticker=informe.empresa.ticker, formulario=informe.formulario, fin_periodo=informe.fin,
                    url_sec=informe.url, cik=str(informe.empresa.cik), origen="SEC",
                    anio_fiscal=informe.anio_fiscal, periodo_fiscal=informe.periodo_fiscal,
                    presentado=informe.presentado)
    _descargar_estados(doc, informe, correo)
    if not doc.estados and not carpeta_copia:
        return doc
    # El informe original se usa para dejar cada cifra como aparece impresa
    try:
        original = sec.descargar(informe.url, correo, espera=90, guardar=False)
    except Exception as e:  # noqa: BLE001
        doc.avisos.append(f"No se pudo descargar el informe original: {e}")
        return doc
    if doc.estados:
        try:
            impreso.ajustar_al_impreso(doc, original.decode("utf-8", errors="replace"))
        except Exception as e:  # noqa: BLE001
            doc.avisos.append(f"No se pudieron comparar los signos con el informe original: {e}")
    if carpeta_copia:
        _guardar_copia(doc, informe, original, carpeta_copia)
    return doc
