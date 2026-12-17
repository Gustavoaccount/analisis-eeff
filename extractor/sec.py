"""Verificación contra los datos oficiales de la SEC (XBRL).

Las empresas presentan a la SEC, junto con cada 10-K y 10-Q, los mismos
números en un formato estructurado (XBRL).  Este módulo los descarga y
comprueba que cada cifra extraída del PDF exista, para el mismo período, en
esos datos oficiales.

Fuentes, en orden de preferencia:
  1. El archivo XBRL del propio informe (todas las cifras, incluidos los
     desgloses).  La SEC exige identificarse con un correo de contacto, por
     eso solo se usa si el usuario lo escribió en Configuración.
  2. La API pública "companyfacts" de data.sec.gov (totales y cuentas
     principales; no trae desgloses por producto o segmento).
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .estandar import ETIQUETAS_XBRL
from .modelos import ESTADO_SEC, Documento, EstadoFinanciero, Fila, Prueba

AGENTE_GENERICO = "ExtractorEEFF (herramienta local de analisis financiero)"
PAUSA = 0.13                  # segundos entre consultas: la SEC admite como máximo 10 por segundo
ESPERAS = (2, 5, 12)          # segundos antes de cada reintento, si el servidor falla
MAX_CACHE = 400               # respuestas que se guardan en memoria
_cache: dict = {}
_candado = threading.Lock()
_ultima = 0.0                 # momento de la última consulta


# --------------------------------------------------------------------------- descarga

def contexto_ssl() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _respetar_pausa():
    global _ultima
    with _candado:
        falta = PAUSA - (time.monotonic() - _ultima)
        if falta > 0:
            time.sleep(falta)
        _ultima = time.monotonic()


def _pedir(peticion: urllib.request.Request, espera: int) -> bytes:
    with urllib.request.urlopen(peticion, timeout=espera, context=contexto_ssl()) as r:
        datos = r.read()
        return gzip.decompress(datos) if r.headers.get("Content-Encoding") == "gzip" else datos


def descargar(url: str, correo: str = "", espera: int = 40, guardar: bool = True) -> bytes:
    """Descarga un archivo de la SEC, con reintentos y sin superar el ritmo que admite.

    La SEC pide identificarse con un correo de contacto.  Por eso esta función se niega a
    consultar cualquier otro sitio: el correo del usuario solo debe llegar a sec.gov.  Con
    `guardar=False` la respuesta no se queda en memoria (informes completos de varios MB).
    """
    partes = urllib.parse.urlsplit(url)
    if partes.scheme != "https" or not (partes.hostname or "").endswith(".sec.gov"):
        raise ValueError(f"dirección ajena a la SEC: {url}")
    if url in _cache:
        return _cache[url]
    agente = f"ExtractorEEFF {correo.strip()}" if correo.strip() else AGENTE_GENERICO
    peticion = urllib.request.Request(url, headers={"User-Agent": agente, "Accept-Encoding": "gzip"})
    for pausa in (*ESPERAS, None):                   # None: último intento
        _respetar_pausa()
        try:
            datos = _pedir(peticion, espera)
            break
        except urllib.error.HTTPError as e:
            if e.code == 403:
                raise RuntimeError("la SEC rechazó la consulta; revisa el correo de contacto en Configuración") from e
            if e.code == 404:
                raise RuntimeError("la SEC no tiene ese archivo") from e
            if pausa is None or e.code not in (429, 500, 502, 503, 504):
                if e.code == 429:
                    raise RuntimeError("la SEC pide esperar unos minutos antes de seguir consultando") from e
                raise RuntimeError(f"la SEC no respondió (error {e.code}); inténtalo de nuevo en unos minutos") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if pausa is None:
                raise RuntimeError(f"sin conexión con la SEC ({getattr(e, 'reason', e)})") from e
        time.sleep(pausa)
    if guardar:
        if len(_cache) > MAX_CACHE:
            _cache.clear()
        _cache[url] = datos
    return datos


# --------------------------------------------------------------------------- fuentes
#
# Las dos fuentes se convierten a la misma estructura:
#     {(fecha de cierre, meses): [(valor, etiqueta XBRL, unidad)]}
# con meses = 0 para los saldos y unidad = "USD", "USD/shares" o "shares".

def meses_entre(inicio: dt.date, fin: dt.date) -> int:
    """Duración en meses, contando ambos extremos como hace la SEC (24 semanas = 6 meses)."""
    return round(((fin - inicio).days + 1) / 30.44)


def _fecha(t: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat((t or "").strip()[:10])
    except ValueError:
        return None


def _local(tag: str) -> str:
    """Nombre de una etiqueta XML sin su espacio de nombres."""
    return tag.rsplit("}", 1)[-1]


def _periodo_de_contexto(contexto: ET.Element):
    """(fecha de cierre, meses) de un <context> de XBRL, o None."""
    fechas = {_local(sub.tag): _fecha(sub.text) for sub in contexto.iter()
              if _local(sub.tag) in ("startDate", "endDate", "instant")}
    inicio, fin, instante = (fechas.get(k) for k in ("startDate", "endDate", "instant"))
    if instante:
        return instante, 0
    return (fin, meses_entre(inicio, fin)) if inicio and fin else None


def _unidad_xbrl(unidad: ET.Element) -> str | None:
    """"USD", "USD/shares", "shares", o None si es otra (otra moneda, porcentajes…)."""
    medidas = [(s.text or "").strip().lower() for s in unidad.iter() if _local(s.tag) == "measure"]
    if any(_local(s.tag) == "divide" for s in unidad.iter()):
        en_dolares = any(m.endswith("usd") for m in medidas)
        return "USD/shares" if en_dolares and any(m.endswith("shares") for m in medidas) else None
    if medidas and medidas[0].endswith("usd"):
        return "USD"
    return "shares" if medidas and medidas[0].endswith("shares") else None


def hechos_de_instancia(xml: bytes) -> dict:
    """Lee el archivo XBRL del informe: todas sus cifras, incluidos los desgloses."""
    raiz = ET.fromstring(xml)
    contextos, unidades = {}, {}
    for el in raiz:
        if _local(el.tag) == "context":
            contextos[el.get("id")] = _periodo_de_contexto(el)
        elif _local(el.tag) == "unit":
            unidades[el.get("id")] = _unidad_xbrl(el)
    hechos = {}
    for el in raiz:
        periodo, unidad = contextos.get(el.get("contextRef")), unidades.get(el.get("unitRef"))
        if not periodo or not unidad:
            continue
        try:
            valor = float((el.text or "").strip())
        except ValueError:
            continue
        hechos.setdefault(periodo, []).append((valor, _local(el.tag), unidad))
    return hechos


def hechos_de_companyfacts(datos: bytes, fechas: set) -> dict:
    """Lee la API companyfacts, solo para los años que abarcan las `fechas`."""
    hechos = {}
    if not fechas:
        return hechos
    minimo, maximo = min(fechas) - dt.timedelta(days=400), max(fechas)
    for taxonomia in (json.loads(datos).get("facts") or {}).values():
        for etiqueta, cuerpo in taxonomia.items():
            for unidad, lista in (cuerpo.get("units") or {}).items():
                if unidad not in _TIPO_UNIDAD.values():
                    continue
                for h in lista:
                    inicio, fin = _fecha(h.get("start")), _fecha(h.get("end"))
                    if fin is None or not (minimo <= fin <= maximo) or h.get("val") is None:
                        continue
                    clave = (fin, meses_entre(inicio, fin) if inicio else 0)
                    hechos.setdefault(clave, []).append((float(h["val"]), etiqueta, unidad))
    return hechos


def obtener_hechos(doc: Documento, correo: str = ""):
    """Devuelve (hechos, descripción de la fuente).  Lanza RuntimeError si no se pueden consultar."""
    if not doc.cik:
        raise RuntimeError("El PDF no trae la dirección de la SEC en el pie de página, "
                           "así que no se puede identificar el informe.")
    errores = []
    if correo.strip() and doc.url_sec.lower().endswith(".htm"):
        try:
            return (hechos_de_instancia(descargar(doc.url_sec[:-4] + "_htm.xml", correo)),
                    "Archivo XBRL del informe (SEC EDGAR)")
        except Exception as e:  # noqa: BLE001  (los informes antiguos no tienen este archivo)
            errores.append(f"archivo XBRL: {e}")
    fechas = {p.fin for e in doc.estados for p in e.periodos if p.fin}
    try:
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(doc.cik):010d}.json"
        return hechos_de_companyfacts(descargar(url, correo), fechas), "API companyfacts (data.sec.gov)"
    except Exception as e:  # noqa: BLE001
        errores.append(f"companyfacts: {e}")
    raise RuntimeError("; ".join(errores))


# --------------------------------------------------------------------------- comparación

_TIPO_UNIDAD = {"monetario": "USD", "por_accion": "USD/shares", "acciones": "shares"}


def tolerancia(fila: Fila, est: EstadoFinanciero) -> float:
    """Diferencia admitida entre la cifra impresa (redondeada) y la oficial, en importe completo."""
    return 0.0051 if fila.unidad == "por_accion" else max(0.51 * fila.multiplicador_sec(est), 0.51)


def _del_periodo(hechos: dict, clave) -> list:
    """Hechos de un período.  Si no hay ninguno con esa duración exacta, se admite un mes de
    diferencia (períodos de 12 o 24 semanas, que no son meses redondos)."""
    exactos = hechos.get(clave)
    if exactos or not clave[1]:
        return exactos or []
    fin, meses = clave
    return [h for m in (meses - 1, meses + 1) if m > 0 for h in hechos.get((fin, m), [])]


def _candidatos(hechos: dict, fila: Fila, periodo) -> list:
    """Hechos oficiales con los que se puede comparar una cifra: mismo período y misma unidad."""
    if fila.estandar == "Efectivo al final del período":
        # en XBRL el efectivo es un saldo a una fecha, no un flujo
        lista = hechos.get((periodo.fin, 0), [])
    elif fila.estandar == "Efectivo al inicio del período":
        inicio = periodo.fin - dt.timedelta(days=round(periodo.meses * 30.44))
        lista = [h for (fecha, meses), hs in hechos.items()
                 if meses == 0 and abs((fecha - inicio).days) <= 12 for h in hs]
    else:
        lista = _del_periodo(hechos, periodo.clave())
    return [h for h in lista if h[2] == _TIPO_UNIDAD[fila.unidad]]


def _comparar_celda(hechos: dict, est: EstadoFinanciero, fila: Fila, c: int, etiqueta_previa: str):
    """Devuelve (resultado, etiqueta XBRL, valor oficial si es distinto)."""
    periodo = est.periodos[c]
    if periodo.fin is None or periodo.meses is None:
        return "no_disponible", etiqueta_previa, None
    mult, tol = fila.multiplicador_sec(est), tolerancia(fila, est)
    importe = fila.valores[c] * mult
    esperadas = ETIQUETAS_XBRL.get(fila.estandar, [])
    candidatos = _candidatos(hechos, fila, periodo)
    # el signo no se compara: XBRL usa el propio del concepto y no el del informe impreso
    iguales = [h[1] for h in candidatos if abs(abs(h[0]) - abs(importe)) <= tol]
    if iguales:
        preferida = etiqueta_previa if etiqueta_previa in iguales else next(
            (t for t in iguales if t in esperadas), iguales[0])
        return "coincide", preferida, None
    oficial = next((h for h in candidatos if h[1] in esperadas), None)
    if oficial:
        return "diferencia", oficial[1], oficial[0] / mult
    return "no_disponible", etiqueta_previa, None


def comparar(doc: Documento, hechos: dict):
    """Marca cada celda como coincide / diferencia / no_disponible."""
    for est in doc.estados:
        for fila in est.filas_datos():
            previas = list(fila.etiqueta_xbrl)          # las que ya traía (descargas directas de la SEC)
            fila.sec = [""] * len(fila.valores)
            fila.etiqueta_xbrl = [""] * len(fila.valores)
            fila.valor_sec = {}
            for c, v in enumerate(fila.valores):
                if v is None or c >= len(est.periodos):
                    continue
                previa = previas[c] if c < len(previas) else ""
                fila.sec[c], fila.etiqueta_xbrl[c], oficial = _comparar_celda(hechos, est, fila, c, previa)
                if oficial is not None:
                    fila.valor_sec[c] = oficial


def verificar_con_sec(doc: Documento, correo: str = ""):
    """Verifica el documento contra la SEC y añade el resultado a doc.pruebas."""
    if not doc.estados:
        doc.pruebas = [p for p in doc.pruebas if p.estado != ESTADO_SEC]
        return
    try:
        hechos, doc.fuente_sec = obtener_hechos(doc, correo)
    except Exception as e:  # noqa: BLE001
        doc.fuente_sec = ""
        doc.pruebas = [p for p in doc.pruebas if p.estado != ESTADO_SEC]
        doc.pruebas.append(Prueba(ESTADO_SEC, "Consulta a la SEC", "—", None, None, "revisar",
                                  f"No se pudo consultar la SEC ({e}). Las demás verificaciones son válidas."))
        return
    comparar(doc, hechos)
    rehacer_pruebas_sec(doc)


def rehacer_pruebas_sec(doc: Documento):
    """Vuelve a escribir las pruebas de la SEC a partir del resultado guardado en cada celda."""
    doc.pruebas = [p for p in doc.pruebas if p.estado != ESTADO_SEC]
    for est in doc.estados:
        for fila in est.filas_datos():
            for c, oficial in sorted(fila.valor_sec.items()):
                doc.pruebas.append(Prueba(ESTADO_SEC, f"{est.nombre}: {fila.etiqueta}", est.periodos[c].etiqueta,
                                          round(oficial, 4), fila.valores[c], "error",
                                          "El valor oficial de la SEC es distinto del extraído."))
    coinciden, diferencias, sin_dato, total = doc.resumen_sec()
    if not total:
        return
    detalle = (f"{coinciden} de {total} cifras confirmadas con la SEC ({coinciden / total:.0%}); "
               f"{sin_dato} sin dato comparable. Fuente: {doc.fuente_sec}.")
    if "companyfacts" in doc.fuente_sec and sin_dato:
        detalle += (" Esta fuente no incluye desgloses por producto o segmento; escribe tu correo en "
                    "Configuración para usar el archivo XBRL completo del informe.")
    resultado = "error" if diferencias else ("ok" if coinciden else "revisar")
    doc.pruebas.append(Prueba(ESTADO_SEC, "Cifras confirmadas con los datos oficiales", "Todas",
                              None, None, resultado, detalle))


def corregir_celda(doc: Documento, est: EstadoFinanciero, fila: Fila, c: int, valor: float | None):
    """Aplica una corrección del usuario y actualiza la comparación con la SEC de esa celda."""
    fila.valores[c] = valor
    fila.editadas.add(c)
    oficial = fila.valor_sec.pop(c, None)
    confirmada = (valor is not None and oficial is not None
                  and abs(abs(oficial) - abs(valor)) * fila.multiplicador_sec(est) <= tolerancia(fila, est))
    if c < len(fila.sec):
        fila.sec[c] = "coincide" if confirmada else ""
        if not confirmada:
            fila.etiqueta_xbrl[c] = ""
    if doc.fuente_sec:
        rehacer_pruebas_sec(doc)
