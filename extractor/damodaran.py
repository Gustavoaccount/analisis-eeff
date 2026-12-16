"""Betas por industria de Aswath Damodaran (NYU Stern).

Cada enero publica una tabla, «Levered and Unlevered Betas by Industry», con
los datos al cierre del año anterior, y la lista de empresas que forman cada
industria.  De aquí salen:

  * `tabla_para(fecha)`: la tabla del último año terminado a esa fecha;
  * `industria(ticker, nombre)`: en qué industria clasifica a una empresa.

La lista de empresas pesa 8 MB: se descarga una vez y se guarda en la carpeta
de archivos temporales del usuario solo lo necesario (ticker, nombre e
industria de las empresas que cotizan en EE. UU.).
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
from dataclasses import dataclass
from itertools import pairwise

import xlrd
from openpyxl import load_workbook

from . import config, red
from .mercado import ultimo_anio_cerrado

SITIO = "https://pages.stern.nyu.edu/~adamodar/"
URL_PAGINA = SITIO + "New_Home_Page/datafile/Betas.html"
URL_ARCHIVO = SITIO + "pc/archives/betas{anio:02}.xls"
URL_ACTUAL = SITIO + "pc/datasets/betas.xls"
URL_EMPRESAS = SITIO + "pc/datasets/indname.xlsx"
PRIMER_ANIO = 2013                     # antes, las industrias y el formato eran otros
VIGENCIA = 90                          # días que vale la copia local de la lista de empresas

INDUSTRIA, CORREGIDA = "Industry Name", "Unlevered beta corrected for cash"
# Columnas de la tabla, con el título que usa Damodaran hoy
COLUMNAS = ("Number of firms", "Beta", "D/E Ratio", "Effective Tax rate", "Unlevered beta", "Cash/Firm value",
            CORREGIDA, "HiLo Risk", "Standard deviation of equity",
            "Standard deviation in operating income (last 10 years)")
_TITULOS_ANTERIORES = {"tax rate": "effective tax rate"}
_ERRATAS = {"Publshing & Newspapers": "Publishing & Newspapers"}
_SIN_VALOR_EN_EL_NOMBRE = {"INC", "CORP", "CORPORATION", "CO", "COMPANY", "COMPANIES", "LTD", "LIMITED", "PLC", "LLC",
                           "LP", "NV", "SA", "THE", "DE", "NEW"}
_tablas: dict = {}


@dataclass
class Tabla:
    """Betas por industria con datos al cierre de `anio`."""
    anio: int
    actualizada: dt.date
    industrias: dict                   # {industria: {columna: valor}}, en el orden de Damodaran

    def beta(self, industria: str) -> float | None:
        """Beta desapalancada corregida por efectivo."""
        return self.industrias.get(industria, {}).get(CORREGIDA)


# --------------------------------------------------------------------------- tablas de betas

def _limpio(valor) -> str:
    return " ".join(str(valor).split())


def _leer_tabla(contenido: bytes) -> Tabla:
    libro = xlrd.open_workbook(file_contents=contenido)
    for hoja in libro.sheets():
        filas = [hoja.row_values(i) for i in range(hoja.nrows)]
        cab = next((i for i, f in enumerate(filas) if len(f) > 1 and _limpio(f[1]).lower() == "number of firms"), None)
        if cab is not None:
            break
    else:
        raise RuntimeError("la tabla de betas de Damodaran cambió de formato")
    fecha = next((v for f in filas[:cab] for rotulo, v in pairwise(f)
                  if _limpio(rotulo).lower().startswith("date updated") and isinstance(v, float)), None)
    titulos = [_limpio(t).lower() for t in filas[cab]]
    titulos = [_TITULOS_ANTERIORES.get(t, t) for t in titulos]
    posiciones = {c: titulos.index(c.lower()) for c in COLUMNAS if c.lower() in titulos}
    if fecha is None or CORREGIDA not in posiciones:
        raise RuntimeError("la tabla de betas de Damodaran cambió de formato")
    actualizada = xlrd.xldate_as_datetime(fecha, libro.datemode).date()
    industrias = {}
    for f in filas[cab + 1:]:
        nombre = _limpio(f[0])
        if nombre:
            industrias[_ERRATAS.get(nombre, nombre)] = {c: f[k] if isinstance(f[k], float) else None
                                                        for c, k in posiciones.items()}
    return Tabla(actualizada.year - 1, actualizada, industrias)


def _tabla(anio: int) -> Tabla:
    """Tabla con datos al cierre de `anio`.  Lanza LookupError si no está publicada."""
    if anio not in _tablas:
        if anio < PRIMER_ANIO:
            raise LookupError(f"Damodaran no publica una tabla comparable antes de {PRIMER_ANIO}")
        # la del último año puede estar aún solo en la página principal, y no en el archivo histórico
        for url in (URL_ARCHIVO.format(anio=anio % 100), URL_ACTUAL):
            try:
                tabla = _leer_tabla(red.obtener(url))
            except LookupError:
                continue
            if tabla.anio == anio:
                _tablas[anio] = tabla
                break
        else:
            raise LookupError(f"Damodaran todavía no publica la tabla de {anio}")
    return _tablas[anio]


def tabla_para(fecha: dt.date) -> Tabla:
    """Tabla del último año terminado a esa fecha o, si aún no se publica, la del anterior."""
    anio = ultimo_anio_cerrado(fecha)
    try:
        return _tabla(anio)
    except LookupError:
        if anio <= PRIMER_ANIO:
            raise
        return _tabla(anio - 1)


# --------------------------------------------------------------------------- industria de cada empresa

def _nombre_simple(nombre: str) -> str:
    """«The Coca-Cola Company (NYSE:KO)» -> «COCA COLA»."""
    palabras = re.sub(r"[^A-Z0-9]+", " ", re.sub(r"\([^()]*\)\s*$|/.*$", "", nombre).upper()).split()
    return " ".join(p for p in palabras if p not in _SIN_VALOR_EN_EL_NOMBRE)


def _leer_empresas(contenido: bytes) -> list:
    """[[ticker, nombre, industria]] de lo que cotiza en EE. UU., con Nasdaq y NYSE primero.

    El orden importa: un mismo ticker puede ser de otra empresa en otra bolsa («CL» es
    Colgate-Palmolive en Nueva York y Cresco Labs en Canadá).
    """
    hoja = load_workbook(io.BytesIO(contenido), read_only=True).worksheets[0]
    filas = hoja.iter_rows(values_only=True)
    titulos = [_limpio(t) for t in next(filas)]
    try:
        nombre, simbolo, industria, pais = (titulos.index(t) for t in (
            "Company Name", "Exchange:Ticker", "Industry Group", "Country"))
    except ValueError as e:
        raise RuntimeError("la lista de empresas de Damodaran cambió de formato") from e
    principales, otras = [], []
    for f in filas:
        bolsa, _, ticker = str(f[simbolo] or "").partition(":")
        if not ticker or not f[industria]:
            continue
        if bolsa.startswith(("Nasdaq", "NYSE")):
            principales.append([ticker, str(f[nombre]), _limpio(f[industria])])
        elif f[pais] == "United States":
            otras.append([ticker, str(f[nombre]), _limpio(f[industria])])
    return principales + otras


def _empresas() -> list:
    """Lista de empresas, de la copia local si es reciente.  Sin conexión vale una copia antigua."""
    ruta = os.path.join(config.carpeta_temporal(), "industrias_damodaran.json")
    try:
        with open(ruta, encoding="utf-8") as f:
            copia = json.load(f)
        edad = (dt.date.today() - dt.date.fromisoformat(copia["fecha"])).days
        empresas = copia["empresas"]
    except (OSError, ValueError, KeyError, TypeError):
        empresas, edad = [], VIGENCIA
    if empresas and 0 <= edad < VIGENCIA:
        return empresas
    try:
        nuevas = _leer_empresas(red.obtener(URL_EMPRESAS, 120))
    except (RuntimeError, LookupError):
        if empresas:
            return empresas
        raise
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta + ".nuevo", "w", encoding="utf-8") as f:
            json.dump({"fecha": dt.date.today().isoformat(), "empresas": nuevas}, f, ensure_ascii=False)
        os.replace(ruta + ".nuevo", ruta)
    except OSError:
        pass                           # sin copia local solo se vuelve a descargar la próxima vez
    return nuevas


def industria(ticker: str, nombre: str = "") -> tuple:
    """(industria, empresa según Damodaran), o ("", "") si no figura en su lista."""
    empresas = _empresas()
    ticker = ticker.upper().replace("-", ".")                     # la SEC escribe BRK-B y Damodaran, BRK.A
    if ticker:
        for simbolo, empresa, grupo in empresas:
            if simbolo == ticker:
                return grupo, empresa
        base, punto, _ = ticker.partition(".")
        if punto:
            for simbolo, empresa, grupo in empresas:
                if simbolo.partition(".")[0] == base:
                    return grupo, empresa
    buscado = _nombre_simple(nombre)
    iguales = [(grupo, empresa) for _, empresa, grupo in empresas if buscado and _nombre_simple(empresa) == buscado]
    return iguales[0] if len({grupo for grupo, _ in iguales}) == 1 else ("", "")
