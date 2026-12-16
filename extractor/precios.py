"""Precio de cierre de la acción en fechas dadas.

Fuente: el servicio público de gráficos de Yahoo Finance.  No requiere clave,
pero NO es una fuente oficial ni garantizada: puede cambiar o dejar de
responder sin aviso.  Por eso todo fallo se informa y el reporte se genera
igual, con las columnas de precio vacías.

El precio es el de cierre ajustado por divisiones de acciones (splits), que
es el que permite comparar años distintos; no está ajustado por dividendos.
"""
from __future__ import annotations

import bisect
import datetime as dt
import http.client
import json
import socket
import urllib.parse

from .sec import contexto_ssl

SERVIDORES = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
AGENTE = "Mozilla/5.0"
_cache: dict = {}


class _ConexionIPv4(http.client.HTTPSConnection):
    """Conexión HTTPS que usa IPv4.

    En redes sin salida IPv6 la biblioteca estándar prueba primero cada dirección IPv6 y espera a
    que venza, lo que convierte una consulta de un segundo en casi un minuto.
    """

    def connect(self):
        ultimo = None
        for *_, destino in socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM):
            try:
                crudo = socket.create_connection(destino[:2], self.timeout)
                self.sock = self._context.wrap_socket(crudo, server_hostname=self.host)
                return
            except OSError as e:
                ultimo = e
        raise ultimo or OSError("sin dirección IPv4")


def _consultar(servidor: str, ruta: str, espera: int) -> dict:
    conexion = _ConexionIPv4(servidor, 443, timeout=espera, context=contexto_ssl())
    try:
        conexion.request("GET", ruta, headers={"User-Agent": AGENTE, "Accept": "application/json"})
        respuesta = conexion.getresponse()
        cuerpo = respuesta.read()
    finally:
        conexion.close()
    if respuesta.status == 404:
        raise LookupError("no se encontró ese símbolo")
    if respuesta.status == 429:
        raise RuntimeError("el servicio de precios pide esperar unos minutos")
    if respuesta.status != 200:
        raise RuntimeError(f"el servicio de precios respondió con error {respuesta.status}")
    return json.loads(cuerpo)


def historial(simbolo: str, desde: dt.date, hasta: dt.date, espera: int = 20) -> list:
    """[(fecha, precio de cierre)] de los días con mercado entre las dos fechas, en orden."""
    simbolo = simbolo.strip().upper().replace(".", "-")        # BRK.B -> BRK-B
    clave = (simbolo, desde, hasta)
    if clave in _cache:
        return _cache[clave]

    def unix(fecha):
        return int(dt.datetime(fecha.year, fecha.month, fecha.day, tzinfo=dt.timezone.utc).timestamp())
    ruta = (f"/v8/finance/chart/{urllib.parse.quote(simbolo)}?period1={unix(desde)}"
            f"&period2={unix(hasta + dt.timedelta(days=1))}&interval=1d&events=split")
    error = None
    for servidor in SERVIDORES:
        try:
            datos = _consultar(servidor, ruta, espera)
            break
        except LookupError:
            raise
        except Exception as e:  # noqa: BLE001
            error = e
    else:
        raise RuntimeError(f"no se pudo consultar el precio de {simbolo} ({error})")
    try:
        resultado = datos["chart"]["result"][0]
        cierres = resultado["indicators"]["quote"][0]["close"]
        marcas = resultado.get("timestamp") or []
        desfase = int(resultado.get("meta", {}).get("gmtoffset") or 0)
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"respuesta inesperada del servicio de precios para {simbolo}") from e
    serie = []
    for marca, cierre in zip(marcas, cierres, strict=False):
        if cierre is None:
            continue
        # la marca es la apertura del mercado; se pasa a la fecha local de la bolsa
        fecha = (dt.datetime.fromtimestamp(marca, dt.timezone.utc) + dt.timedelta(seconds=desfase)).date()
        serie.append((fecha, round(float(cierre), 4)))
    serie.sort()
    _cache[clave] = serie
    return serie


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
