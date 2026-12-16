"""Datos de mercado para el costo de capital, con su fuente y su fecha.

  * Tasa libre de riesgo: rendimiento del bono del Tesoro de EE. UU. a 10 años
    (home.treasury.gov), el último publicado a cada fecha.
  * Prima de riesgo del mercado: prima implícita del S&P 500 al cierre de cada
    año, que calcula y publica Aswath Damodaran (NYU Stern).
  * Precio, divisiones de acciones y beta: Yahoo Finance (ver precios.py).

Cada dato se pide por separado: si una fuente falla, ese dato queda vacío, se
avisa y el resto del análisis se genera igual.
"""
from __future__ import annotations

import csv
import datetime as dt
import html
import io
import re
from dataclasses import dataclass, field

from . import precios, red

URL_TESORO = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
              "{anio}/all?type=daily_treasury_yield_curve&field_tdr_date_value={anio}&page&_format=csv")
URL_PRIMA = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histimpl.html"
FUENTE_TESORO = "Departamento del Tesoro de EE. UU., bono a 10 años"
FUENTE_PRIMA = "Damodaran (NYU Stern), prima de riesgo implícita"
FUENTE_YAHOO = "Yahoo Finance"
MARGEN_PRIMA = 31        # un cierre de fin de diciembre usa los datos de ese mismo año
_cache: dict = {}


@dataclass
class Dato:
    """Un dato de mercado y de dónde salió."""
    valor: float | None = None
    fuente: str = ""


@dataclass
class Mercado:
    """Datos de mercado de una empresa a la fecha de cierre de un año fiscal."""
    tasa_libre: Dato = field(default_factory=Dato)
    prima: Dato = field(default_factory=Dato)
    beta: Dato = field(default_factory=Dato)
    precio: Dato = field(default_factory=Dato)
    divisiones: Dato = field(default_factory=Dato)


def _tasas_del_anio(anio: int) -> list:
    """[(fecha, rendimiento a 10 años)] de un año, en orden."""
    if anio not in _cache:
        texto = red.obtener(URL_TESORO.format(anio=anio)).decode("utf-8-sig")
        _cache[anio] = sorted((dt.datetime.strptime(f["Date"], "%m/%d/%Y").date(), round(float(f["10 Yr"]) / 100, 6))
                              for f in csv.DictReader(io.StringIO(texto)) if f.get("10 Yr"))
    return _cache[anio]


def tasa_libre_de_riesgo(fecha: dt.date) -> Dato:
    """Rendimiento del bono del Tesoro a 10 años en esa fecha o el último día hábil anterior."""
    previas = [t for t in _tasas_del_anio(fecha.year) if t[0] <= fecha] or _tasas_del_anio(fecha.year - 1)
    if not previas:
        raise LookupError(f"sin datos para {fecha:%d/%m/%Y}")
    dia, tasa = previas[-1]
    return Dato(tasa, f"{FUENTE_TESORO}, {dia:%d/%m/%Y}")


def _leer_primas(pagina: str) -> dict:
    """Tabla «Implied ERP» -> {año: prima}."""
    filas = [[re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
              for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", f, re.S | re.I)]
             for f in re.findall(r"<tr[^>]*>(.*?)</tr>", pagina, re.S | re.I)]
    titulos = next((f for f in filas if any(c.startswith("Implied ERP") for c in f)), None)
    if titulos is None:
        raise RuntimeError("la página de Damodaran cambió de formato")
    k = next(i for i, c in enumerate(titulos) if c.startswith("Implied ERP"))
    return {int(f[0]): round(float(f[k].rstrip("%")) / 100, 6) for f in filas
            if len(f) > k and re.fullmatch(r"(19|20)\d\d", f[0]) and re.fullmatch(r"[\d.]+%", f[k])}


def ultimo_anio_cerrado(fecha: dt.date) -> int:
    """Último año terminado a esa fecha, con un margen para los cierres de fines de diciembre."""
    limite = fecha + dt.timedelta(days=MARGEN_PRIMA)
    return limite.year if limite >= dt.date(limite.year, 12, 31) else limite.year - 1


def prima_de_riesgo(fecha: dt.date) -> Dato:
    """Prima implícita al cierre del último año terminado a esa fecha (nunca una posterior)."""
    if "primas" not in _cache:
        _cache["primas"] = _leer_primas(red.obtener(URL_PRIMA).decode("utf-8", errors="replace"))
    anios = [a for a in _cache["primas"] if a <= ultimo_anio_cerrado(fecha)]
    if not anios:
        raise LookupError(f"sin datos para {fecha:%d/%m/%Y}")
    return Dato(_cache["primas"][max(anios)], f"{FUENTE_PRIMA}, cierre de {max(anios)}")


def consultar(simbolo: str, cierres: dict):
    """Datos de mercado de una empresa.  Devuelve ({cierre: Mercado}, avisos).

    `cierres` es {fecha de cierre: fecha de presentación del informe}.  El número de acciones de
    un informe es el de su fecha de presentación, mientras que el precio viene ajustado por todas
    las divisiones posteriores: `divisiones` es el factor que pone ambos en la misma base.
    """
    datos, avisos = {c: Mercado() for c in cierres}, []

    def intentar(que: str, funcion):
        try:
            funcion()
        except Exception as e:  # noqa: BLE001  (el análisis se genera igual, con ese dato vacío)
            avisos.append(f"{simbolo}: no se pudo obtener {que} ({e}). Puedes escribirlo a mano en la hoja WACC.")

    def poner_tasas():
        for c, m in datos.items():
            m.tasa_libre = tasa_libre_de_riesgo(c)

    def poner_primas():
        for c, m in datos.items():
            m.prima = prima_de_riesgo(c)

    def poner_precios():
        for c, (precio, dia) in precios.precios_para(simbolo, list(datos)).items():
            if precio is not None:
                datos[c].precio = Dato(precio, f"{FUENTE_YAHOO}, cierre del {dia:%d/%m/%Y}, ajustado por splits")

    def poner_divisiones():
        lista = precios.divisiones(simbolo, min(cierres))
        for c, presentado in cierres.items():
            datos[c].divisiones = Dato(precios.factor_de_divisiones(lista, presentado or c),
                                       f"{FUENTE_YAHOO}, divisiones posteriores al informe")

    def poner_betas():
        for c, (beta, meses) in precios.betas(simbolo, list(datos)).items():
            datos[c].beta = Dato(beta, f"{meses} rendimientos mensuales frente al S&P 500 ({FUENTE_YAHOO})")

    intentar("la tasa libre de riesgo", poner_tasas)
    intentar("la prima de riesgo del mercado", poner_primas)
    intentar("el precio de la acción", poner_precios)
    intentar("las divisiones de acciones", poner_divisiones)
    intentar("la beta", poner_betas)
    return datos, avisos
