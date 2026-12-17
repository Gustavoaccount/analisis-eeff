"""Excel «Análisis financiero»: ratios, DuPont, análisis vertical y horizontal, WACC, ROIC y EVA.

Por cada empresa con informes anuales (10-K) se escriben estas hojas, con un
año fiscal por columna, del más antiguo al más reciente:

  Gráficos    el resultado en una página, para quien no sabe de finanzas (hojas_graficos.py)
  Estados     las cifras de los 10-K, tal como las presenta la empresa
  Datos       las partidas clave, como fórmulas que leen Estados
  Ratios      liquidez, solvencia, rentabilidad, actividad y caja
  DuPont      el ROE descompuesto en 3 y en 5 factores, y qué explica su cambio
  Vertical    cada partida como porcentaje de las ventas o del activo
  Horizontal  variación de cada partida respecto del año anterior
  WACC        costo de capital, con supuestos editables y su fuente; la beta es la de la industria,
              apalancada con la deuda de la empresa, o la de la propia empresa
  EVA         NOPAT, capital invertido, ROIC y valor económico agregado

Al final van las tablas de betas por industria de Damodaran de los años usados, tal como las publica
(hojas_betas.py).

Solo son números escritos los de Estados y los supuestos del WACC (en azul);
todo lo demás son fórmulas, para poder seguir cada resultado hasta el informe
y cambiar cualquier supuesto.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import damodaran, edgar, hojas, hojas_graficos, mercado
from .analisis import (
    ACCIONES,
    MAGNITUDES,
    OPCIONALES,
    POR_ACCION,
    POR_CLAVE,
    Empresa,
    aviso_de_apalancamiento,
    avisos_de_datos,
    preparar,
)
from .hojas_betas import HojasBetas, nombre_de_hoja
from .modelos import ESTADOS
from .series import TIPOS

PORCENTAJE, VECES, DIAS, TASA = "0.0%", '0.00"x"', '#,##0" días"', "0.00%"
MILLONES = hojas.FMT_USD
AZUL_SUPUESTO = "0000FF"               # convención financiera: en azul, los números que se pueden cambiar
FONDO_SUPUESTO = "FFF9E5"
COLOR = {"Estados": hojas.AZUL, "Datos": hojas.AZUL, "Ratios": "2E7D32", "DuPont": "2E7D32", "Vertical": "00838F",
         "Horizontal": "00838F", "WACC": "8E5A00", "EVA": "8E5A00"}
CAB = 5                                # fila de los encabezados en todas las hojas
TASA_LEGAL, TASA_LEGAL_PREVIA = 0.21, 0.35     # impuesto federal a las empresas desde 2018, y antes
AJUSTE_BLUME = "0.67"


# --------------------------------------------------------------------------- escritura por años

@dataclass
class _Fila:
    """Una fila de una tabla por años.  `celdas` trae un valor o una fórmula por año."""
    nombre: str
    celdas: list
    formato: str
    nota: str = ""
    destacada: bool = False
    supuesto: bool = False                 # los números se pueden cambiar
    comentarios: tuple = ()                # uno por año, o ninguno


class _HojaAnual:
    """Hoja con conceptos en las filas y años fiscales en las columnas."""

    def __init__(self, wb, empresa: Empresa, nombre: str, notas: list, titulos: tuple = ("Concepto",),
                 anchos: tuple = (46,), titulo_nota: str = "Cómo se calcula"):
        self.empresa = empresa
        self.ws = hojas.nueva_hoja(wb, hojas.nombre_de_hoja(empresa.clave, nombre), color=COLOR[nombre])
        hojas.titulo(self.ws, f"{empresa.serie.empresa} — {nombre}", notas)
        self.fijas = len(titulos)
        self.c_nota = self.fijas + len(empresa.anios) + 1
        self.fila = CAB
        encabezados = [*titulos, *(f"AF {i.anio}\n{i.fin:%d/%m/%Y}" for i in empresa.anios), titulo_nota]
        anchos = (*anchos, *[17] * len(empresa.anios), 70)
        for j, (t, ancho) in enumerate(zip(encabezados, anchos, strict=True), start=1):
            self.ws.cell(row=CAB, column=j, value=t)
            self.ws.column_dimensions[get_column_letter(j)].width = ancho
        hojas.encabezado(self.ws, CAB, 1, self.c_nota)
        self.ws.row_dimensions[CAB].height = 34
        self.ws.freeze_panes = self.ws.cell(row=CAB + 1, column=self.fijas + 1).coordinate

    def letra(self, anio: int) -> str:
        return get_column_letter(self.fijas + 1 + anio)

    def ref(self, fila: int, anio: int, externa: bool = True) -> str:
        """Dirección de una celda; `externa` la escribe con el nombre de la hoja."""
        celda = f"{self.letra(anio)}{fila}"
        return f"'{self.ws.title}'!{celda}" if externa else celda

    def seccion(self, texto: str):
        self.fila += 1
        for j in range(1, self.c_nota + 1):
            celda = self.ws.cell(row=self.fila, column=j, value=texto if j == 1 else None)
            celda.font, celda.fill = hojas.fuente(bold=True, color=hojas.AZUL), hojas.relleno(hojas.AZUL_CLARO)

    def escribir(self, f: _Fila, *textos) -> int:
        """Añade una fila y devuelve su número.  `textos` van en las columnas fijas tras el nombre."""
        self.fila += 1
        for j, texto in enumerate((f.nombre, *textos), start=1):
            celda = hojas.escribir(self.ws, self.fila, j, texto or None)
            celda.font = hojas.fuente(bold=f.destacada)
            celda.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        for anio, valor in enumerate(f.celdas):
            celda = self.ws.cell(row=self.fila, column=self.fijas + 1 + anio, value=valor)
            celda.alignment, celda.number_format = hojas.DERECHA, f.formato
            celda.font = hojas.fuente(bold=f.destacada)
            if f.supuesto:
                celda.fill = hojas.relleno(FONDO_SUPUESTO)
                if not str(valor).startswith("="):
                    celda.font = hojas.fuente(color=AZUL_SUPUESTO)
            if f.comentarios and f.comentarios[anio]:
                celda.comment = hojas.comentario(f.comentarios[anio], 300, 70)
        nota = hojas.escribir(self.ws, self.fila, self.c_nota, f.nota or None)
        nota.font = hojas.fuente(color=hojas.GRIS_TEXTO)
        nota.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        return self.fila

    def terminar(self):
        hojas.enmarcar(self.ws, CAB + 1, self.fila, self.c_nota)


def _formula(expresion: str, obligatorias: list) -> str:
    """Fórmula que queda vacía si falta alguna de las celdas obligatorias o si se divide entre cero."""
    celdas = ",".join(dict.fromkeys(obligatorias))
    return f'=IF(COUNT({celdas})<{len(set(obligatorias))},"",IFERROR({expresion},""))'


# --------------------------------------------------------------------------- Estados y Datos

def _formato(unidad: str) -> str:
    return {POR_ACCION: hojas.FMT_USD2, ACCIONES: hojas.FMT_NUM}.get(unidad, MILLONES)


def _hoja_estados(wb, e: Empresa):
    """Devuelve (hoja, {índice de columna de la serie: fila})."""
    h = _HojaAnual(wb, e, "Estados", [
        "Cifras de cada 10-K, en USD millones (por acción en USD; número de acciones en millones). "
        "Celda vacía = el informe de ese año no presenta la partida."],
        ("Partida", "En español"), (52, 44), "Otros nombres usados en los informes")
    filas = {}
    for tipo in TIPOS:
        h.seccion(ESTADOS[tipo])
        for k, c in enumerate(e.serie.columnas):
            valores = [e.valor(k, n) for n in range(len(e.anios))]
            if c.tipo != tipo or all(v is None for v in valores):
                continue
            otros = "; ".join(n for n in c.nombres[:3] if n != c.etiqueta)
            filas[k] = h.escribir(_Fila(c.titulo, valores, _formato(c.unidad), otros), c.espanol)
    h.terminar()
    return h, filas


class _Datos:
    """Hoja Datos: una fila por partida clave.  Las demás hojas la leen con `ref` y `f`."""

    def __init__(self, wb, e: Empresa, estados: _HojaAnual, filas_estados: dict):
        self.empresa = e
        self.hoja = _HojaAnual(wb, e, "Datos", [
            "Partidas clave que usan todas las demás hojas. Cada cifra es una fórmula que lee la hoja Estados: "
            "si una no te convence, cámbiala aquí y todo se recalcula."], titulo_nota="De dónde sale")
        self.filas = {}
        for n, m in enumerate(MAGNITUDES):            # las fórmulas se refieren a filas que aún no existen
            self.filas[m.clave] = CAB + 1 + n
        for m in MAGNITUDES:
            celdas = [self._celda(m, anio, estados, filas_estados) for anio in range(len(e.anios))]
            self.hoja.escribir(_Fila(m.nombre, celdas, _formato(m.unidad), self._origen(m)))
        self.hoja.terminar()

    def _celda(self, m, anio: int, estados: _HojaAnual, filas_estados: dict):
        partidas = self.empresa.hallazgos[m.clave][anio].partidas
        if partidas:
            suma = "+".join(estados.ref(filas_estados[k], anio) for k in partidas)
            return f"=ABS({suma})" if m.absoluto else f"={suma}"
        if m.derivada:
            return self.f(self.empresa.como_se_calcula(m, anio)[0], anio, externa=False)
        return 0 if m.clave in OPCIONALES else None

    def _origen(self, m) -> str:
        e = self.empresa
        nombres = dict.fromkeys(" + ".join(e.serie.columnas[k].titulo for k in h.partidas)
                                for h in e.hallazgos[m.clave] if h.partidas)
        sin_dato = any(not h.partidas for h in e.hallazgos[m.clave])
        partes = list(nombres)
        if m.derivada and sin_dato:
            formas = dict.fromkeys(e.como_se_calcula(m, n)[1] for n, h in enumerate(e.hallazgos[m.clave])
                                   if not h.partidas)
            partes.append(("Donde no figura: " if partes else "Calculado: ") + "; ".join(formas))
        elif sin_dato:
            partes.append("los años en cero no la presentan" if partes and m.clave in OPCIONALES else
                          "No figura en los estados: se toma cero" if m.clave in OPCIONALES else
                          "" if partes else "No figura en los estados de la empresa")
        return "; ".join(filter(None, partes))

    def ref(self, clave: str, anio: int, externa: bool = True) -> str:
        return self.hoja.ref(self.filas[clave], anio, externa)

    def f(self, expresion: str, anio: int, externa: bool = True, **otras) -> str:
        """«{neta}/{ventas}» -> fórmula con las celdas de ese año.  `otras` añade celdas de otras hojas.

        Las partidas opcionales pueden faltar sin dejar la fórmula vacía.
        """
        claves = [c for c in POR_CLAVE if "{" + c + "}" in expresion]
        celdas = {c: self.ref(c, anio, externa) for c in claves} | otras
        obligatorias = [v for c, v in celdas.items() if c not in OPCIONALES]
        return _formula(expresion.format(**celdas), obligatorias or list(celdas.values()))


# --------------------------------------------------------------------------- Ratios

# (sección, [(nombre, fórmula, formato, explicación)])
_RATIOS = (
    ("Liquidez: ¿puede pagar lo que vence en un año?", (
        ("Liquidez corriente", "{activo_corriente}/{pasivo_corriente}", VECES, "Activo corriente ÷ Pasivo corriente"),
        ("Prueba ácida", "({activo_corriente}-{inventario})/{pasivo_corriente}", VECES,
         "(Activo corriente − Inventarios) ÷ Pasivo corriente"),
        ("Liquidez inmediata", "({efectivo}+{inversiones})/{pasivo_corriente}", VECES,
         "(Efectivo + Inversiones a corto plazo) ÷ Pasivo corriente"),
        ("Capital de trabajo", "{activo_corriente}-{pasivo_corriente}", MILLONES,
         "Activo corriente − Pasivo corriente (USD millones)"))),
    ("Solvencia: ¿cuánto depende de la deuda?", (
        ("Endeudamiento", "{pasivo}/{activo}", PORCENTAJE, "Pasivo total ÷ Activo total"),
        ("Deuda financiera ÷ Patrimonio", "{deuda}/{patrimonio}", VECES,
         "Deuda a corto y largo plazo ÷ Patrimonio total"),
        ("Deuda neta ÷ EBITDA", "({deuda}-{efectivo}-{inversiones})/{ebitda}", VECES,
         "(Deuda financiera − Efectivo − Inversiones a corto plazo) ÷ EBITDA. Negativo: tiene más efectivo que deuda"),
        ("Cobertura de intereses", "{ebit}/{intereses}", VECES, "EBIT ÷ Gastos por intereses"))),
    ("Rentabilidad: ¿cuánto gana por lo que vende y por lo que invierte?", (
        ("Margen bruto", "{bruta}/{ventas}", PORCENTAJE, "Utilidad bruta ÷ Ingresos"),
        ("Margen operativo", "{ebit}/{ventas}", PORCENTAJE, "EBIT ÷ Ingresos"),
        ("Margen EBITDA", "{ebitda}/{ventas}", PORCENTAJE, "EBITDA ÷ Ingresos"),
        ("Margen neto", "{neta}/{ventas}", PORCENTAJE, "Utilidad neta ÷ Ingresos"),
        ("ROA", "{neta}/{activo}", PORCENTAJE, "Utilidad neta ÷ Activo total"),
        ("ROE", "{neta}/{patrimonio}", PORCENTAJE,
         "Utilidad neta ÷ Patrimonio total. Con patrimonio muy bajo o negativo no es interpretable"))),
    ("Actividad: ¿con qué rapidez convierte sus recursos en ventas y en efectivo?", (
        ("Rotación del activo", "{ventas}/{activo}", VECES, "Ingresos ÷ Activo total"),
        ("Días de cobro", "{cobrar}/{ventas}*365", DIAS, "Cuentas por cobrar ÷ Ingresos × 365"),
        ("Días de inventario", "{inventario}/{costo}*365", DIAS, "Inventarios ÷ Costo de ventas × 365"),
        ("Días de pago", "{pagar}/{costo}*365", DIAS, "Cuentas por pagar ÷ Costo de ventas × 365"),
        ("Ciclo de conversión de efectivo",
         "{cobrar}/{ventas}*365+{inventario}/{costo}*365-{pagar}/{costo}*365", DIAS,
         "Días de cobro + Días de inventario − Días de pago. Negativo: los proveedores financian la operación"))),
    ("Caja: ¿la utilidad se convierte en efectivo?", (
        ("Flujo de caja libre", "{libre}", MILLONES, "Flujo de operación − CapEx (USD millones)"),
        ("Margen de flujo de caja libre", "{libre}/{ventas}", PORCENTAJE, "Flujo de caja libre ÷ Ingresos"),
        ("Calidad de la utilidad", "{operacion}/{neta}", VECES,
         "Flujo de operación ÷ Utilidad neta. No es interpretable si hay pérdida"),
        ("CapEx ÷ Depreciación", "{capex}/{depreciacion}", VECES,
         "Mayor que 1: invierte más de lo que se desgasta su activo fijo"),
        ("Dividendos ÷ Utilidad neta", "{dividendos}/{neta}", PORCENTAJE,
         "Parte de la utilidad que reparte. No es interpretable si hay pérdida"))),
)


def _hoja_ratios(wb, e: Empresa, datos: _Datos):
    h = _HojaAnual(wb, e, "Ratios", [
        "Con los saldos al cierre de cada año (no promedios), para que todos los años sean comparables.",
        "Celda vacía = la empresa no presenta alguna de las partidas que hacen falta."])
    for seccion, ratios in _RATIOS:
        h.seccion(seccion)
        for nombre, formula, formato, nota in ratios:
            h.escribir(_Fila(nombre, [datos.f(formula, n) for n in range(len(e.anios))], formato, nota))
    h.terminar()


# --------------------------------------------------------------------------- DuPont

_FACTORES = {
    "margen": ("Margen neto", "{neta}/{ventas}", PORCENTAJE, "Utilidad neta ÷ Ingresos"),
    "rotacion": ("Rotación del activo", "{ventas}/{activo}", VECES, "Ingresos ÷ Activo total"),
    "apalancamiento": ("Apalancamiento", "{activo}/{patrimonio}", VECES, "Activo total ÷ Patrimonio total"),
    "carga_fiscal": ("Carga fiscal", "{neta}/{antes_impuestos}", PORCENTAJE,
                     "Utilidad neta ÷ Utilidad antes de impuestos: lo que queda tras los impuestos"),
    "carga_financiera": ("Carga financiera", "{antes_impuestos}/{ebit}", PORCENTAJE,
                         "Utilidad antes de impuestos ÷ EBIT: lo que queda tras intereses y otros resultados"),
    "margen_ebit": ("Margen operativo", "{ebit}/{ventas}", PORCENTAJE, "EBIT ÷ Ingresos"),
}


def _hoja_dupont(wb, e: Empresa, datos: _Datos):
    h = _HojaAnual(wb, e, "DuPont", [
        "Descompone el ROE para ver de dónde viene: de vender con margen, de usar bien los activos o de la deuda.",
        "Con patrimonio muy bajo o negativo, el ROE y el apalancamiento no son interpretables."])
    anios = range(len(e.anios))

    def producto(titulo, claves):
        """Escribe los factores y su producto.  Devuelve {factor: fila}."""
        h.seccion(titulo)
        filas = {}
        for clave in claves:
            nombre, formula, formato, nota = _FACTORES[clave]
            filas[clave] = h.escribir(_Fila(nombre, [datos.f(formula, n) for n in anios], formato, nota))
        celdas = []
        for n in anios:
            refs = [h.ref(f, n, False) for f in filas.values()]
            celdas.append(_formula("*".join(refs), refs))
        filas["roe"] = h.escribir(_Fila("ROE = producto de los factores", celdas, PORCENTAJE,
                                        " × ".join(_FACTORES[c][0] for c in claves), destacada=True))
        return filas

    tres = producto("Tres factores", ("margen", "rotacion", "apalancamiento"))
    h.escribir(_Fila("Comprobación: Utilidad neta ÷ Patrimonio", [datos.f("{neta}/{patrimonio}", n) for n in anios],
                     PORCENTAJE, "Debe coincidir con el producto de los factores"))
    producto("Cinco factores", ("carga_fiscal", "carga_financiera", "margen_ebit", "rotacion", "apalancamiento"))

    h.seccion("Qué explica el cambio del ROE respecto del año anterior (en puntos porcentuales)")
    m, r, a = tres["margen"], tres["rotacion"], tres["apalancamiento"]
    # sustitución en cadena: se cambia un factor a la vez y los demás quedan como estaban
    pasos = (("Por el margen neto", "({m1}-{m0})*{r0}*{a0}"),
             ("Por la rotación del activo", "{m1}*({r1}-{r0})*{a0}"),
             ("Por el apalancamiento", "{m1}*{r1}*({a1}-{a0})"),
             ("Cambio total del ROE", "{m1}*{r1}*{a1}-{m0}*{r0}*{a0}"))
    for nombre, expresion in pasos:
        celdas = [None]
        for n in anios[1:]:
            refs = {f"{letra}{i}": h.ref(fila, n - 1 + i, False)
                    for letra, fila in (("m", m), ("r", r), ("a", a)) for i in (0, 1)}
            celdas.append(_formula(expresion.format(**refs), list(refs.values())))
        total = nombre.startswith("Cambio")
        h.escribir(_Fila(nombre, celdas, '+0.0%;-0.0%;0.0%', "Suma de los tres efectos" if total else
                         "Efecto de cambiar este factor, con los siguientes como estaban el año anterior",
                         destacada=total))
    h.terminar()


# --------------------------------------------------------------------------- Vertical y Horizontal

def _hoja_vertical(wb, e: Empresa, datos: _Datos, estados: _HojaAnual, filas: dict):
    h = _HojaAnual(wb, e, "Vertical", [
        "Cada partida del estado de resultados y del flujo de efectivo como porcentaje de los ingresos, "
        "y cada partida del balance como porcentaje del activo total."],
        ("Partida", "En español"), (52, 44), "Base")
    for tipo, base, texto in (("ER", "ventas", "% de los ingresos"), ("ESF", "activo", "% del activo total"),
                              ("EFE", "ventas", "% de los ingresos")):
        h.seccion(f"{ESTADOS[tipo]} ({texto})")
        for k, fila in filas.items():
            c = e.serie.columnas[k]
            if c.tipo != tipo or c.unidad != "monetario":
                continue
            celdas = []
            for n in range(len(e.anios)):
                partida, divisor = estados.ref(fila, n), datos.ref(base, n)
                celdas.append(_formula(f"{partida}/{divisor}", [partida, divisor]))
            h.escribir(_Fila(c.titulo, celdas, PORCENTAJE, texto), c.espanol)
    h.terminar()


def _hoja_horizontal(wb, e: Empresa, estados: _HojaAnual, filas: dict):
    h = _HojaAnual(wb, e, "Horizontal", [
        "Variación porcentual de cada partida respecto del año anterior, sobre el valor absoluto del año anterior. "
        "El primer año no tiene con qué compararse.",
        "La última columna es la tasa de crecimiento anual compuesta (TCAC) entre el primer y el último año; solo se "
        "calcula si ambos son positivos."],
        ("Partida", "En español"), (52, 44), "TCAC")
    ultimo = len(e.anios) - 1
    periodos = e.anios[ultimo].anio - e.anios[0].anio
    for tipo in TIPOS:
        h.seccion(ESTADOS[tipo])
        for k, fila in filas.items():
            c = e.serie.columnas[k]
            if c.tipo != tipo:
                continue
            celdas = [None]
            for n in range(1, ultimo + 1):
                hoy, antes = estados.ref(fila, n), estados.ref(fila, n - 1)
                celdas.append(_formula(f"({hoy}-{antes})/ABS({antes})", [hoy, antes]))
            i = h.escribir(_Fila(c.titulo, celdas, '+0.0%;-0.0%;0.0%'), c.espanol)
            if periodos > 0:
                a, b = estados.ref(fila, 0), estados.ref(fila, ultimo)
                celda = h.ws.cell(row=i, column=h.c_nota)
                celda.value = f'=IF(COUNT({a},{b})<2,"",IF(MIN({a},{b})<=0,"",({b}/{a})^(1/{periodos})-1))'
                celda.number_format, celda.alignment = '+0.0%;-0.0%;0.0%', hojas.DERECHA
                celda.font = hojas.fuente(bold=True)
    h.ws.column_dimensions[get_column_letter(h.c_nota)].width = 14
    h.terminar()


# --------------------------------------------------------------------------- WACC

@dataclass
class _Industria:
    """Industria de una empresa y la tabla de betas que le toca a cada año fiscal."""
    nombre: str = ""
    origen: str = ""                       # cómo figura la empresa en la lista de Damodaran
    tablas: tuple = ()                     # una damodaran.Tabla o None por año


def _hoja_wacc(wb, e: Empresa, datos: _Datos, mercados: list, industria: _Industria, betas: HojasBetas | None) -> tuple:
    """Devuelve (hoja, fila de la tasa de impuesto, fila del WACC)."""
    h = _HojaAnual(wb, e, "WACC", [
        "Costo promedio ponderado del capital a la fecha de cierre de cada año. En azul, los supuestos: cámbialos y "
        "todo se recalcula. Cada supuesto lleva un comentario con su fuente y su fecha.",
        "Es una estimación y depende de los supuestos, sobre todo de la beta y la prima de riesgo. No incluye "
        "arrendamientos operativos ni acciones preferentes."])
    anios = range(len(e.anios))

    def supuesto(nombre, atributo, formato, nota):
        lista = [getattr(m, atributo) for m in mercados]
        return h.escribir(_Fila(nombre, [d.valor for d in lista], formato, nota, supuesto=True,
                                comentarios=tuple(d.fuente for d in lista)))

    def calculo(nombre, expresion, formato, nota, destacada=False, **filas):
        """Fila de fórmulas.  `filas` son filas de esta hoja; el resto de nombres, partidas de Datos."""
        return h.escribir(_Fila(nombre, [datos.f(expresion, n, **{k: h.ref(f, n, False) for k, f in filas.items()})
                                         for n in anios], formato, nota, destacada))

    def validar(validacion, fila, *columnas):
        h.ws.add_data_validation(validacion)
        for n in columnas:
            validacion.add(h.ref(fila, n, False))

    h.seccion("Supuestos generales")
    libre = supuesto("Tasa libre de riesgo", "tasa_libre", TASA, mercado.FUENTE_TESORO)
    prima = supuesto("Prima de riesgo del mercado", "prima", TASA, mercado.FUENTE_PRIMA)
    impuesto = h.escribir(_Fila("Tasa de impuesto", [TASA_LEGAL if i.fin.year >= 2018 else TASA_LEGAL_PREVIA
                                                      for i in e.anios], PORCENTAJE,
                                "Tasa legal federal de EE. UU.: 21% desde 2018 y 35% antes", supuesto=True))
    h.escribir(_Fila("Tasa efectiva (referencia)", [datos.f("{impuesto}/{antes_impuestos}", n) for n in anios],
                     PORCENTAJE, "Impuesto a la renta ÷ Utilidad antes de impuestos. No se usa en el cálculo: los "
                                 "resultados extraordinarios la distorsionan"))

    h.seccion("Estructura de capital a valor de mercado (USD millones)")
    precio = supuesto("Precio de la acción al cierre (USD)", "precio", hojas.FMT_USD2,
                      f"{mercado.FUENTE_YAHOO}, ajustado por divisiones de acciones")
    divisiones = supuesto("Divisiones de acciones posteriores", "divisiones", "0.00",
                          "Por cuánto se multiplicó cada acción desde el informe: pone precio y acciones en la "
                          "misma base")
    capitalizacion = calculo("Capitalización bursátil", "{precio}*{acciones}*{div}", MILLONES,
                             "Precio × Acciones promedio diluidas × Divisiones", precio=precio, div=divisiones)
    deuda = h.escribir(_Fila("Deuda financiera", [datos.f("{deuda}", n) for n in anios], MILLONES,
                             "A valor en libros, como aproximación de su valor de mercado"))
    w_propio = calculo("Peso del capital propio", "{cap}/({cap}+{deu})", PORCENTAJE,
                       "Capitalización ÷ (Capitalización + Deuda)", cap=capitalizacion, deu=deuda)
    w_deuda = calculo("Peso de la deuda", "{deu}/({cap}+{deu})", PORCENTAJE,
                      "Deuda ÷ (Capitalización + Deuda)", cap=capitalizacion, deu=deuda)

    h.seccion("Beta de la industria, apalancada con la deuda de la empresa (Hamada)")
    grupo = h.escribir(_Fila("Industria", [t.nombres.get(industria.nombre) if t else None
                                           for t in industria.tablas], "@",
                             f"Se elige de la lista. Damodaran clasifica así a {industria.origen}" if industria.origen
                             else "Elígela de la lista desplegable", supuesto=True))
    h.ws.row_dimensions[grupo].height = 40
    for n in anios:
        h.ws[h.ref(grupo, n, False)].alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    sin_deuda = h.escribir(_Fila(
        "Beta desapalancada de la industria",
        [betas.formula(t.anio, h.ref(grupo, n, False)) if t else None for n, t in enumerate(industria.tablas)], "0.00",
        "«Unlevered beta corrected for cash» de la hoja Betas de ese año: sin deuda y sin efectivo. Es un promedio de "
        "la industria: no recoge negocios distintos dentro de la empresa",
        comentarios=tuple(f"Damodaran (NYU Stern), hoja {nombre_de_hoja(t.anio)}" if t else "Tabla no disponible"
                          for t in industria.tablas)))
    razon = calculo("D/E de la empresa", "{deu}/{cap}", PORCENTAJE, "Deuda financiera ÷ Capitalización bursátil",
                    deu=deuda, cap=capitalizacion)
    de_industria = calculo("Beta de la industria reapalancada", "{u}*(1+(1-{t})*{de})", "0.00",
                           "Hamada: Beta desapalancada × [1 + (1 − Tasa de impuesto) × D/E]", u=sin_deuda, t=impuesto,
                           de=razon)

    h.seccion("Beta propia, según el precio de su acción")
    observada = supuesto("Beta observada", "beta", "0.00", "Cinco años de rendimientos mensuales frente al S&P 500")
    peso = h.escribir(_Fila("¿Ajustar la beta? (1 = sí, 0 = no)", [1] * len(e.anios), "0",
                            "La beta ajustada (Blume) recoge que toda beta tiende a acercarse a 1. Solo afecta a la "
                            "beta de la empresa", supuesto=True))
    de_empresa = calculo("Beta de la empresa", f"IF({{peso}}=1,{AJUSTE_BLUME}*{{beta}}+(1-{AJUSTE_BLUME}),{{beta}})",
                         "0.00", f"{AJUSTE_BLUME} × Beta observada + {1 - float(AJUSTE_BLUME):.2f}, si se ajusta",
                         beta=observada, peso=peso)

    h.seccion("Costo del capital propio (CAPM)")
    elegida = h.escribir(_Fila("¿Qué beta usar? (1 = industria, 0 = empresa)",
                               [int(bool(t and t.betas.get(industria.nombre))) for t in industria.tablas], "0",
                               "Al cambiarlo se recalculan el WACC y el EVA de ese año", supuesto=True))
    usada = h.escribir(_Fila("Beta usada", [_formula(
        f"IF({h.ref(elegida, n, False)}=1,{h.ref(de_industria, n, False)},{h.ref(de_empresa, n, False)})",
        [h.ref(elegida, n, False)]) for n in anios], "0.00", "La que indica la fila anterior"))
    propio = calculo("Costo del capital propio", "{libre_}+{usada}*{prima}", TASA,
                     "Tasa libre de riesgo + Beta × Prima de riesgo", True, libre_=libre, usada=usada, prima=prima)

    h.seccion("Costo de la deuda")
    implicita = h.escribir(_Fila("Tasa implícita de la deuda", [datos.f("{intereses}/{deuda}", n) for n in anios], TASA,
                                 "Gastos por intereses ÷ Deuda financiera. Refleja deuda antigua, que puede ser más "
                                 "barata que endeudarse hoy"))
    antes = h.escribir(_Fila("Costo de la deuda antes de impuestos",
                             [f'=IF(COUNT({h.ref(libre, n, False)})=0,"",MAX({h.ref(implicita, n, False)},'
                              f'{h.ref(libre, n, False)}))' for n in anios], TASA,
                             "La mayor entre la tasa implícita y la libre de riesgo: ninguna empresa se endeuda "
                             "más barato que el Tesoro"))
    despues = calculo("Costo de la deuda después de impuestos", "{antes_}*(1-{tasa})", TASA,
                      "Los intereses reducen el impuesto", True, antes_=antes, tasa=impuesto)

    h.seccion("Costo promedio ponderado del capital")
    wacc = calculo("WACC", "{w1}*{k1}+{w2}*{k2}", TASA,
                   "Peso del capital propio × su costo + Peso de la deuda × su costo después de impuestos", True,
                   w1=w_propio, k1=propio, w2=w_deuda, k2=despues)
    for nombre, beta in (("Con la beta de la industria", de_industria), ("Con la beta de la empresa", de_empresa)):
        calculo(nombre, "{w1}*({libre_}+{beta}*{prima})+{w2}*{k2}", TASA,
                "Para comparar: no depende de la beta elegida",
                w1=w_propio, libre_=libre, beta=beta, prima=prima, w2=w_deuda, k2=despues)
    h.terminar()
    for n, t in enumerate(industria.tablas):                # cada año, con las industrias de su propia tabla
        if t:
            validar(betas.lista_desplegable(t.anio), grupo, n)
    for fila in (peso, elegida):
        validar(DataValidation(type="whole", operator="between", formula1="0", formula2="1",
                               errorTitle="Opción", error="Escribe 1 o 0."), fila, *anios)
    return h, impuesto, wacc


# --------------------------------------------------------------------------- EVA

def _hoja_eva(wb, e: Empresa, datos: _Datos, hoja_wacc: _HojaAnual, f_impuesto: int, f_wacc: int) -> tuple:
    """Devuelve (hoja, fila del ROIC, fila del WACC)."""
    h = _HojaAnual(wb, e, "EVA", [
        "¿Gana la empresa más de lo que cuesta el capital que usa? Si el ROIC supera al WACC, crea valor; si no, lo "
        "destruye, aunque tenga utilidades.",
        "El capital invertido es el saldo al cierre del año. Los resultados extraordinarios del año (deterioros, "
        "reestructuraciones) están incluidos en el EBIT."])
    anios = range(len(e.anios))

    def calculo(nombre, expresion, formato, nota, destacada=False, **filas):
        return h.escribir(_Fila(nombre, [datos.f(expresion, n, **{k: h.ref(f, n, False) for k, f in filas.items()})
                                         for n in anios], formato, nota, destacada))

    h.seccion("Utilidad operativa después de impuestos")
    ebit = calculo("EBIT", "{ebit}", MILLONES, "Utilidad operativa")
    tasa = h.escribir(_Fila("Tasa de impuesto", [f"={hoja_wacc.ref(f_impuesto, n)}" for n in anios], PORCENTAJE,
                            "La de la hoja WACC"))
    nopat = calculo("NOPAT", "{e}*(1-{t})", MILLONES, "EBIT × (1 − Tasa de impuesto)", True, e=ebit, t=tasa)

    h.seccion("Capital invertido")
    deuda = calculo("Deuda financiera", "{deuda}", MILLONES, "A corto y largo plazo")
    patrimonio = calculo("Patrimonio total", "{patrimonio}", MILLONES, "Incluye participaciones no controladoras")
    liquido = h.escribir(_Fila("Efectivo e inversiones a corto plazo",
                               [datos.f("{efectivo}+{inversiones}", n) for n in anios], MILLONES,
                               "No participa en la operación: sus rendimientos no están en el EBIT"))
    resta = h.escribir(_Fila("¿Restar el efectivo? (1 = sí, 0 = no)", [1] * len(e.anios), "0",
                             "Lo habitual es restarlo, porque el NOPAT no incluye lo que rinde", supuesto=True))
    capital = calculo("Capital invertido", "{d}+{p}-{l}*{r}", MILLONES, "Deuda + Patrimonio − Efectivo e inversiones",
                      True, d=deuda, p=patrimonio, l=liquido, r=resta)

    h.seccion("Creación de valor")
    roic = h.escribir(_Fila("ROIC", [_formula(f"IF({h.ref(capital, n, False)}<=0,\"\","
                                              f"{h.ref(nopat, n, False)}/{h.ref(capital, n, False)})",
                                              [h.ref(nopat, n, False), h.ref(capital, n, False)]) for n in anios],
                            PORCENTAJE, "NOPAT ÷ Capital invertido. Vacío si el capital invertido es negativo", True))
    wacc = h.escribir(_Fila("WACC", [f"={hoja_wacc.ref(f_wacc, n)}" for n in anios], PORCENTAJE, "Hoja WACC"))
    calculo("Diferencial (ROIC − WACC)", "{r}-{w}", '+0.0%;-0.0%;0.0%', "Positivo: crea valor", r=roic, w=wacc)
    calculo("EVA", "{n}-{k}*{w}", MILLONES, "NOPAT − Capital invertido × WACC (USD millones)", True,
            n=nopat, k=capital, w=wacc)
    h.terminar()
    if len(e.anios) > 1:
        _graficar_roic(h, roic, wacc)
    return h, roic, wacc


def _graficar_roic(h: _HojaAnual, roic: int, wacc: int):
    grafico = LineChart()
    grafico.title = "ROIC frente a WACC"
    grafico.title.overlay = False
    grafico.height, grafico.width = 8, 18
    ultima = h.fijas + len(h.empresa.anios)
    for fila, color in ((roic, hojas.AZUL), (wacc, "C62828")):
        # la primera columna da el nombre de la línea
        grafico.add_data(Reference(h.ws, min_col=h.fijas, max_col=ultima, min_row=fila), from_rows=True,
                         titles_from_data=True)
        linea = grafico.series[-1]
        linea.smooth = False
        linea.graphicalProperties.line.solidFill = color
        linea.graphicalProperties.line.width = 24000
    grafico.set_categories(Reference(h.ws, min_col=h.fijas + 1, max_col=ultima, min_row=CAB))
    grafico.x_axis.delete = grafico.y_axis.delete = False
    grafico.x_axis.tickLblPos = "low"
    grafico.y_axis.number_format = "0%"
    grafico.legend.position = "b"
    h.ws.add_chart(grafico, f"A{h.fila + 3}")


# --------------------------------------------------------------------------- libro

def _mercados(e: Empresa, correo: str, avisos: list) -> list:
    """Datos de mercado al cierre de cada año."""
    cierres = {}
    for inf in e.anios:
        try:
            cierres[inf.fin] = edgar.fecha_presentacion(e.documentos[inf.doc], correo)
        except Exception:  # noqa: BLE001  (se usa la fecha de cierre en su lugar)
            cierres[inf.fin] = None
    datos, problemas = mercado.consultar(e.clave, cierres)
    avisos += problemas
    return [datos[inf.fin] for inf in e.anios]


def _industrias(empresas: list, avisos: list) -> dict:
    """{clave de la empresa: _Industria}.  Lo que no se pueda obtener queda vacío y se avisa."""
    resultado, tablas, fallos = {}, {}, {}
    for fin in sorted({inf.fin for e in empresas for inf in e.anios}):
        try:
            tablas[fin] = damodaran.tabla_para(fin)
        except Exception as error:  # noqa: BLE001  (esos años usan la beta de la empresa)
            fallos.setdefault(str(error), []).append(f"{fin:%d/%m/%Y}")
    for error, cierres in fallos.items():
        avisos.append(f"No se pudo obtener la tabla de betas por industria para los cierres de {', '.join(cierres)} "
                      f"({error}). Esos años usan la beta de la empresa.")
    sin_lista = ""
    for e in empresas:
        i = _Industria(tablas=tuple(tablas.get(inf.fin) for inf in e.anios))
        resultado[e.clave] = i
        if not tablas or sin_lista:
            continue
        try:
            i.nombre, i.origen = damodaran.industria(e.documentos[e.anios[-1].doc].ticker, e.serie.empresa)
        except Exception as error:  # noqa: BLE001
            sin_lista = str(error)
            avisos.append(f"No se pudo obtener la industria de cada empresa ({error}). Elígela en la hoja WACC y pon 1 "
                          "en «¿Qué beta usar?»; mientras tanto se usa la beta de la empresa.")
            continue
        if not i.nombre:
            avisos.append(f"{e.clave} no figura en la lista de empresas de Damodaran. Elige su industria en la hoja "
                          "WACC y pon 1 en «¿Qué beta usar?»; mientras tanto se usa la beta de la empresa.")
            continue
        faltan = [str(inf.anio) for inf, t in zip(e.anios, i.tablas, strict=True) if t and not t.betas.get(i.nombre)]
        if faltan:
            avisos.append(f"{e.clave}: la tabla de Damodaran no tiene la industria «{i.nombre}» para "
                          f"{', '.join(faltan)}. Esos años usan la beta de la empresa.")
    return resultado


def _escribir_empresa(wb, e: Empresa, industria: _Industria | None, betas: HojasBetas | None, correo: str,
                      avisos: list):
    """`industria` es None si no se calcula el WACC."""
    graficos = hojas.nueva_hoja(wb, hojas.nombre_de_hoja(e.clave, hojas_graficos.SUFIJO), color=hojas_graficos.COLOR)
    eva = None
    estados, filas = _hoja_estados(wb, e)
    datos = _Datos(wb, e, estados, filas)
    avisos += avisos_de_datos(e)
    _hoja_ratios(wb, e, datos)
    _hoja_dupont(wb, e, datos)
    _hoja_vertical(wb, e, datos, estados, filas)
    _hoja_horizontal(wb, e, estados, filas)
    if e.es_financiera:
        avisos.append(f"{e.clave} es una entidad financiera: no se calculan WACC, ROIC ni EVA, porque en un banco o "
                      "una aseguradora la deuda es parte del negocio. Algunos ratios también quedan vacíos.")
    elif industria:
        mercados = _mercados(e, correo, avisos)
        avisos += filter(None, [aviso_de_apalancamiento(e, mercados)])
        hoja, impuesto, wacc = _hoja_wacc(wb, e, datos, mercados, industria, betas)
        eva = _hoja_eva(wb, e, datos, hoja, impuesto, wacc)
    hojas_graficos.escribir(graficos, e, datos, eva)
    if len(e.anios) == 1:
        avisos.append(f"{e.clave} solo tiene un informe anual: el análisis horizontal y los cambios quedan vacíos.")


def exportar(docs: list, ruta: str, con_mercado: bool = True, correo: str = ""):
    """Escribe el libro de análisis financiero.  Devuelve (ruta, avisos).

    Solo usa los informes anuales (10-K).  Con `con_mercado=False` no consulta internet y omite
    las hojas WACC, EVA y las de betas.
    """
    empresas = preparar(docs)
    if not empresas:
        raise ValueError("El análisis financiero necesita al menos un informe anual (10-K).")
    if not ruta.lower().endswith(".xlsx"):
        ruta += ".xlsx"
    wb, avisos = Workbook(), []
    del wb[wb.sheetnames[0]]
    industrias = _industrias([e for e in empresas if not e.es_financiera], avisos) if con_mercado else {}
    tablas = {t.anio: t for i in industrias.values() for t in i.tablas if t}
    betas = HojasBetas(wb, tablas) if tablas else None
    originales = list(wb.worksheets)       # se escriben primero, porque las demás las leen, y se dejan al final
    for e in empresas:
        _escribir_empresa(wb, e, industrias.get(e.clave), betas, correo, avisos)
    for ws in originales:
        wb.move_sheet(ws, len(wb.sheetnames))
    wb.active = wb.sheetnames.index(hojas.nombre_de_hoja(empresas[0].clave, hojas_graficos.SUFIJO))
    wb.properties.created = dt.datetime.now()
    hojas.guardar(wb, ruta)
    return ruta, avisos
