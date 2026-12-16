"""Precio de las acciones, divisiones (splits) y beta.

Fuente: el servicio público de gráficos de Yahoo Finance.  No requiere clave,
pero NO es una fuente oficial ni garantizada: puede cambiar o dejar de
responder sin aviso.  Por eso todo fallo se informa y los reportes se generan
igual, con esos datos vacíos.

El precio es el de cierre ajustado por divisiones de acciones (splits), que
es el que permite comparar años distintos; no está ajustado por dividendos.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import statistics
import urllib.parse
from itertools import pairwise

from . import red

SERVIDORES = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
INDICE = "^GSPC"                 # S&P 500, el mercado de referencia de la beta
MESES_BETA = 60
MIN_MESES_BETA = 24              # con menos historia la beta no es fiable
_cache: dict = {}


def _grafico(simbolo: str, desde: dt.date, hasta: dt.date, intervalo: str) -> dict:
    """Respuesta del servicio para un símbolo, entre dos fechas (incluidas)."""
    simbolo = simbolo.strip().upper().replace(".", "-")        # BRK.B -> BRK-B
    clave = (simbolo, desde, hasta, intervalo)
    if clave in _cache:
        return _cache[clave]

    def unix(fecha):
        return int(dt.datetime(fecha.year, fecha.month, fecha.day, tzinfo=dt.timezone.utc).timestamp())
    ruta = (f"/v8/finance/chart/{urllib.parse.quote(simbolo)}?period1={unix(desde)}"
            f"&period2={unix(hasta + dt.timedelta(days=1))}&interval={intervalo}&events=split")
    error = None
    for servidor in SERVIDORES:
        try:
            resultado = json.loads(red.obtener(f"https://{servidor}{ruta}"))["chart"]["result"][0]
            break
        except LookupError as e:
            raise LookupError(f"no se encontró el símbolo {simbolo}") from e
        except (RuntimeError, ValueError, TypeError) as e:
            error = e
    else:
        raise RuntimeError(f"no se pudo consultar el precio de {simbolo} ({error})")
    _cache[clave] = resultado
    return resultado


def _fechas(resultado: dict) -> list:
    """Fecha de cada dato en la hora local de la bolsa.

    El servicio informa un solo desfase horario, el actual.  Las dos horas de margen evitan que,
    con el cambio de horario de verano, la medianoche de un día caiga en el día (y mes) anterior.
    """
    desfase = dt.timedelta(seconds=int(resultado.get("meta", {}).get("gmtoffset") or 0), hours=2)
    return [(dt.datetime.fromtimestamp(m, dt.timezone.utc) + desfase).date() for m in resultado.get("timestamp") or []]


# --------------------------------------------------------------------------- precio en una fecha

def historial(simbolo: str, desde: dt.date, hasta: dt.date) -> list:
    """[(fecha, precio de cierre)] de los días con mercado entre las dos fechas, en orden."""
    resultado = _grafico(simbolo, desde, hasta, "1d")
    cierres = resultado["indicators"]["quote"][0].get("close") or []
    return sorted((f, round(float(c), 4)) for f, c in zip(_fechas(resultado), cierres, strict=False) if c is not None)


def precio_en(serie: list, fecha: dt.date, margen: int = 7):
    """(precio, fecha usada): el cierre de ese día o, si no hubo mercado, el del último día hábil anterior."""
    if not serie or fecha is None:
        return None, None
    k = bisect.bisect_right([f for f, _ in serie], fecha) - 1
    if k < 0 or (fecha - serie[k][0]).days > margen:
        return None, None
    return serie[k][1], serie[k][0]


def precios_para(simbolo: str, fechas: list) -> dict:
    """{fecha: (precio, fecha usada)} para las fechas pedidas, con una sola consulta."""
    fechas = sorted({f for f in fechas if f is not None})
    if not fechas or not simbolo:
        return {}
    serie = historial(simbolo, fechas[0] - dt.timedelta(days=12), min(fechas[-1], dt.date.today()))
    return {f: precio_en(serie, f) for f in fechas}


# --------------------------------------------------------------------------- divisiones de acciones

def divisiones(simbolo: str, desde: dt.date) -> list:
    """[(fecha, factor)] de las divisiones de acciones desde una fecha: (10/06/2024, 10.0) si fue 10 por 1."""
    eventos = (_grafico(simbolo, desde, dt.date.today(), "1mo").get("events") or {}).get("splits") or {}
    return sorted((dt.datetime.fromtimestamp(e["date"], dt.timezone.utc).date(), e["numerator"] / e["denominator"])
                  for e in eventos.values())


def factor_de_divisiones(lista: list, desde: dt.date) -> float:
    """Por cuánto se multiplicó una acción de `desde` hasta hoy."""
    factor = 1.0
    for fecha, f in lista:
        if fecha > desde:
            factor *= f
    return factor


# --------------------------------------------------------------------------- beta

def _rendimientos_mensuales(simbolo: str, desde: dt.date, hasta: dt.date) -> dict:
    """{(año, mes): rendimiento}, con dividendos incluidos."""
    resultado = _grafico(simbolo, desde, hasta, "1mo")
    ajustados = resultado["indicators"]["adjclose"][0]["adjclose"]
    precios = {(f.year, f.month): p for f, p in zip(_fechas(resultado), ajustados, strict=False) if p}
    meses = sorted(precios)
    return {b: precios[b] / precios[a] - 1 for a, b in pairwise(meses)
            if (b[0] - a[0]) * 12 + b[1] - a[1] == 1}


def _meses_antes(fecha: dt.date, n: int) -> tuple:
    anio, mes = divmod(fecha.year * 12 + fecha.month - 1 - n, 12)
    return anio, mes + 1


def betas(simbolo: str, fechas: list) -> dict:
    """{fecha: (beta, meses usados)}: cinco años de rendimientos mensuales frente al S&P 500.

    Beta = covarianza(acción, mercado) / varianza(mercado), con los 60 meses que terminan en la
    fecha.  None si hay menos de 24 meses de historia.
    """
    if not fechas:
        return {}
    hoy = dt.date.today()
    desde = dt.date(*_meses_antes(min(fechas), MESES_BETA + 1), 1)
    accion, mercado = (_rendimientos_mensuales(s, desde, hoy) for s in (simbolo, INDICE))
    salida = {}
    for fecha in fechas:
        # el mes en curso no ha terminado: solo se usa si ya cerró
        ultimo = _meses_antes(fecha, 0 if (fecha + dt.timedelta(days=7)).month != fecha.month else 1)
        primero = _meses_antes(dt.date(*ultimo, 1), MESES_BETA - 1)
        meses = [m for m in accion if primero <= m <= ultimo and m in mercado]
        if len(meses) < MIN_MESES_BETA:
            salida[fecha] = (None, len(meses))
            continue
        a, b = [accion[m] for m in meses], [mercado[m] for m in meses]
        salida[fecha] = (round(statistics.covariance(a, b) / statistics.variance(b), 3), len(meses))
    return salida
