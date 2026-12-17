"""Hoja «Gráficos»: el resultado del análisis explicado a quien no sabe de finanzas.

Cabe en una página.  Arriba, cinco respuestas con semáforo; debajo, seis
gráficos, cada uno con una pregunta y una frase que ya es la conclusión.  Las
frases, los colores y los gráficos salen de fórmulas que leen las demás hojas:
si cambia un supuesto, cambian.

Bajo la página impresa quedan los datos que alimentan los gráficos y los
criterios del semáforo, que se pueden modificar.
"""
from __future__ import annotations

from dataclasses import dataclass

from openpyxl.chart import BarChart, Reference, Series
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.chart.text import RichText
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import CharacterProperties, Font, Paragraph, ParagraphProperties
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Side
from openpyxl.styles import Font as LetraDeCelda
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from . import hojas

SUFIJO = "Gráficos"
COLOR = "C62828"
GRIS, AZUL, ROJO = "B7B7B7", hojas.AZUL, "C62828"
MAX_ANIOS = 10                         # con más, las columnas no se leen
IZQUIERDO, DERECHO = 2, 8              # primera columna de los gráficos de cada lado
ANCHO = 5                              # columnas que ocupa cada gráfico
FILAS_GRAFICO = 10
PRIMER_VALOR = 8                       # columna de los números en la zona de datos
FILA_SEMAFORO, FILA_PANELES = 5, 8
FILA_DATOS = FILA_PANELES + 3 * (FILAS_GRAFICO + 3) + 4

BILLONES = '"$"#,##0.0,;"−$"#,##0.0,;""'                  # de millones a miles de millones
MILLONES = '"$"#,##0;"−$"#,##0;""'
DOLARES, CENTAVOS = '"$"0;"−$"0;""', '"$"0.00;"−$"0.00;""'
GANANCIA = '[=0]"";[<0.5]"casi $0";"$"0'

# Criterios del semáforo: clave -> (qué se mide, verde desde, amarillo desde, formato, explicación)
CRITERIOS = {
    "ventas": ("Crecimiento de las ventas por año", 0.02, -0.02, "0.0%", ""),
    "ganancia": ("Ganancia por cada $100 vendidos", 5, 0, "0.00", ""),
    "pagos": ("Disponible por cada $1 que vence en el año", 1.2, 0.8, "0.00",
              "Entre $0.80 y $1 es habitual en empresas que cobran antes de pagar a sus proveedores"),
    "deuda": ("Años de ganancias (EBITDA) que debe, menos su efectivo", 3, 5, "0.0", "Aquí, cuanto menos, mejor"),
    "valor": ("Lo que rinde menos lo que cuesta, por cada $100", 1, -1, "0.00", ""),
}


# --------------------------------------------------------------------------- gráficos

def _texto(tamano: int = 9, color: str = hojas.GRIS_TEXTO, negrita: bool = False) -> RichText:
    letra = CharacterProperties(sz=tamano * 100, b=negrita, solidFill=color, latin=Font(typeface=hojas.FUENTE))
    return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=letra), endParaRPr=letra)])


def _etiquetas(serie: Series, color: str = "262626", posicion: str = "outEnd"):
    """Pone el valor en cada barra.  El formato del número es el de la celda de donde sale."""
    serie.dLbls = DataLabelList(showVal=True, showSerName=False, showCatName=False, showLegendKey=False,
                                showPercent=False, dLblPos=posicion)
    serie.dLbls.txPr = _texto(9, color, True)


def _grafico(ws, celda: str, tipo: str, categorias: Reference, series: list, agrupacion: str = "clustered",
             maximo: float | None = None):
    """Barras sin nada que distraiga.  `series` = [(referencia, color, ¿con etiquetas?)]; sin color, es
    una serie invisible que solo reserva espacio.

    Cada color es una serie y todas ocupan el mismo sitio: así el color depende de los datos y no
    se queda fijo cuando cambian.
    """
    g = BarChart()
    g.type, g.grouping, g.overlap, g.gapWidth = tipo, agrupacion, 100, 55
    apiladas = agrupacion == "stacked"
    for referencia, color, con_etiquetas in series:
        s = Series(referencia)
        s.graphicalProperties = GraphicalProperties(solidFill=color) if color else GraphicalProperties(noFill=True)
        s.graphicalProperties.line.noFill = True
        s.invertIfNegative = False
        if con_etiquetas and apiladas:
            _etiquetas(s, "FFFFFF" if color == AZUL else "262626", "ctr")
        elif con_etiquetas:
            _etiquetas(s)
        g.series.append(s)
    g.set_categories(categorias)
    g.legend = g.title = None
    g.x_axis.delete, g.y_axis.delete = apiladas, True
    g.y_axis.majorGridlines = None
    g.y_axis.scaling.min, g.y_axis.scaling.max = (0 if maximo else None), maximo
    g.x_axis.tickLblPos, g.x_axis.majorTickMark = "low", "none"
    g.x_axis.number_format, g.x_axis.txPr = "General", _texto()
    g.x_axis.graphicalProperties = GraphicalProperties(ln=LineProperties(solidFill=GRIS, w=9525))
    if tipo == "bar":
        g.x_axis.scaling.orientation = "maxMin"                    # de arriba abajo, como en la tabla
        if not apiladas:                                           # sitio para los nombres y para las etiquetas
            g.layout = Layout(manualLayout=ManualLayout(layoutTarget="inner", xMode="edge", yMode="edge",
                                                        x=0.44, y=0.04, w=0.38, h=0.92))
    g.graphical_properties = GraphicalProperties(noFill=True, ln=LineProperties(noFill=True))
    g.roundedCorners = False
    g.width, g.height = 10.9, 4.7
    ws.add_chart(g, celda)


# --------------------------------------------------------------------------- frases

def _numero(celda: str, decimales: int) -> str:
    """Número como texto.  FIXED usa los separadores del equipo; TEXT depende de su idioma."""
    return f"FIXED({celda},{decimales})"


def _cambio(g: str, verbo: str, desde: str, muy_bajo: str) -> str:
    """«vende 24% más que en 2021», según el crecimiento `g`."""
    return (f'IF({g}>=2,"Sí: {verbo} "&{_numero(f"1+{g}", 1)}&" veces lo de {desde}",'
            f'IF({g}>=0.005,"Sí: {verbo} "&{_numero(f"{g}*100", 0)}&"% más que en {desde}",'
            f'IF({g}>-0.005,"{verbo.capitalize()} casi lo mismo que en {desde}",'
            f'IF({g}>-0.95,"No: {verbo} "&{_numero(f"-{g}*100", 0)}&"% menos que en {desde}","{muy_bajo}"))))')


def _si_hay(celda: str, texto: str, vacio: str = "Sin datos suficientes") -> str:
    return f'=IF(ISNUMBER({celda}),{texto},"{vacio}")'


@dataclass
class _Semaforo:
    """Una respuesta del semáforo.  `mejor_bajo`: es mejor cuanto menor sea la medida."""
    medida: str                            # celda
    textos: tuple                          # (verde, amarillo, rojo)
    detalle: str                           # fórmula, sin «=»
    clave: str                             # su criterio
    mejor_bajo: bool = False


class _Hoja:
    """Escribe la hoja de una empresa.  `datos` es la hoja Datos y `eva` (hoja, fila del ROIC, fila del WACC)."""

    def __init__(self, ws, empresa, datos, eva: tuple | None):
        self.ws, self.empresa, self.datos, self.eva = ws, empresa, datos, eva
        total = len(empresa.anios)
        self.anios = list(range(max(0, total - MAX_ANIOS), total))
        self.ultimo = total - 1
        self.fila = FILA_DATOS
        self.panel = 0
        self.semaforos = []
        self.limites = {}                  # clave del criterio -> (celda del verde, celda del amarillo)

    # ---- zona de datos

    def _titulo_datos(self, texto: str, encabezados=()):
        self.fila += 2
        celda = self.ws.cell(row=self.fila, column=IZQUIERDO, value=texto)
        celda.font = hojas.fuente(bold=True, color=hojas.AZUL)
        for j, t in enumerate(encabezados, start=PRIMER_VALOR):
            c = self.ws.cell(row=self.fila, column=j, value=t)
            c.font, c.alignment = hojas.fuente(bold=True, color=hojas.AZUL), hojas.DERECHA

    def _dato(self, nombre: str, valores: list, formato: str = "#,##0.00", supuesto: bool = False) -> int:
        self.fila += 1
        self.ws.cell(row=self.fila, column=IZQUIERDO, value=nombre).font = hojas.fuente()
        for j, v in enumerate(valores, start=PRIMER_VALOR):
            c = self.ws.cell(row=self.fila, column=j, value=v)
            c.number_format, c.alignment = formato, hojas.DERECHA
            c.font = hojas.fuente(color="0000FF") if supuesto else hojas.fuente()
            if supuesto:
                c.fill = hojas.relleno("FFF9E5")
        return self.fila

    def _medida(self, nombre: str, expresion: str, anio: int | None = None, formato: str = "#,##0.00") -> str:
        """Escribe una medida del último año y devuelve su celda."""
        fila = self._dato(nombre, [self.datos.f(expresion, self.ultimo if anio is None else anio)], formato)
        return f"${get_column_letter(PRIMER_VALOR)}${fila}"

    def _rango(self, f0: int, f1: int, c0: int, c1: int) -> Reference:
        return Reference(self.ws, min_row=f0, max_row=f1, min_col=c0, max_col=c1)

    def criterios(self):
        """Tabla de criterios del semáforo: solo los que se aplican a esta empresa."""
        e = self.empresa
        aplican = {"ventas": self._hay("ventas"), "ganancia": self._hay("ventas", "neta"),
                   "pagos": not e.es_financiera and self._hay("activo_corriente", "pasivo_corriente"),
                   "deuda": not e.es_financiera and self._hay("depreciacion"), "valor": bool(self.eva)}
        self._titulo_datos("Criterios del semáforo: desde qué valor (se pueden cambiar)", ["Verde", "Amarillo"])
        for clave, (nombre, verde, amarillo, formato, explicacion) in CRITERIOS.items():
            if aplican[clave]:
                f = self._dato(nombre, [verde, amarillo], formato, supuesto=True)
                self.ws.cell(row=f, column=PRIMER_VALOR + 2, value=explicacion or None).font = hojas.fuente(
                    size=9, color=hojas.GRIS_TEXTO)
                self.limites[clave] = f"$H${f}", f"$I${f}"

    # ---- página

    def _panel(self, pregunta: str, frase: str, nota: str = "") -> str:
        """Prepara el sitio de un gráfico y devuelve la celda donde va."""
        fila = FILA_PANELES + self.panel // 2 * (FILAS_GRAFICO + 3)
        columna = DERECHO if self.panel % 2 else IZQUIERDO
        self.panel += 1
        textos = ((pregunta, hojas.fuente(size=9, color=hojas.GRIS_TEXTO)),
                  (frase, hojas.fuente(size=11, bold=True)))
        for k, (texto, letra) in enumerate(textos):
            c = self.ws.cell(row=fila + k, column=columna, value=texto)
            c.font, c.alignment = letra, hojas.IZQUIERDA
        ultima = fila + FILAS_GRAFICO + 1
        if nota:
            c = self.ws.cell(row=ultima, column=columna, value=nota)
            c.font = hojas.fuente(size=8, color=hojas.GRIS_TEXTO)
        fina = Side(style="thin", color="D9D9D9")
        for i in range(fila, ultima + 1):
            for j in range(columna, columna + ANCHO):
                self.ws.cell(row=i, column=j).border = Border(
                    top=fina if i == fila else None, bottom=fina if i == ultima else None,
                    left=fina if j == columna else None, right=fina if j == columna + ANCHO - 1 else None)
        return f"{get_column_letter(columna)}{fila + 2}"

    def _por_anios(self, clave: str, nombre: str, pregunta: str, frase: str):
        """Columnas por año: el último en azul, las pérdidas en rojo y los demás en gris."""
        # la misma unidad para las ventas y la ganancia: si no, parecerían cifras de distinto tamaño
        referencia = "ventas" if self._hay("ventas") else clave
        grande = max((abs(self._valor(referencia, n) or 0) for n in self.anios), default=0) >= 10_000
        formato = BILLONES if grande else MILLONES
        self._titulo_datos(f"{nombre} ({'miles de ' if grande else ''}millones de USD)",
                           [self.empresa.anios[n].anio for n in self.anios])
        cab = self.fila
        ultima = PRIMER_VALOR + len(self.anios) - 1
        primero, final = self.anios[0], self.anios[-1]
        reparto = (("Año inicial", lambda n: n == primero != final, GRIS, True),
                   ("Años intermedios", lambda n: n not in (primero, final), GRIS, False),
                   ("Último año", lambda n: n == final, AZUL, True))
        series = []
        for rotulo, le_toca, color, con_etiqueta in reparto:
            f = self._dato(rotulo, [f"=MAX(0,{self.datos.ref(clave, n)})" if le_toca(n) else 0 for n in self.anios],
                           formato)
            series.append((f, color, con_etiqueta))
        perdidas = [f"=MIN(0,{self.datos.ref(clave, n)})" for n in self.anios]
        series.append((self._dato("Pérdidas", perdidas, formato), ROJO, True))
        celda = self._panel(pregunta, frase, "Miles de millones de dólares" if grande else "Millones de dólares")
        _grafico(self.ws, celda, "col", self._rango(cab, cab, PRIMER_VALOR, ultima),
                 [(self._rango(f, f, PRIMER_VALOR, ultima), color, visible) for f, color, visible in series])

    def _valor(self, clave: str, anio: int) -> float | None:
        partidas = self.empresa.hallazgos[clave][anio].partidas
        return self.empresa.valor(partidas[0], anio) if partidas else None

    def _hay(self, *claves) -> bool:
        return all(self.empresa.hallazgos[c][self.ultimo].partidas for c in claves)

    def _barras(self, titulo: str, filas: list, formatos: tuple, pregunta: str, frase: str):
        """Barras horizontales.  `filas` = [(nombre, celda, ¿es la que importa?)]; la importante va en azul, o en
        rojo si es negativa, y las demás en gris."""
        self._titulo_datos(titulo, ["Contexto", "Importante", "Pérdida", "Espacio"])
        f0 = self.fila + 1
        mayor = ",".join(f"ABS(N({valor}))" for _, valor, _ in filas)
        for nombre, valor, importante in filas:
            fila = self._dato(nombre, [0, f"=MAX(0,{valor})", f"=MIN(0,{valor})",
                                       f"=IF(N({valor})<0,{valor}-0.4*MAX({mayor}),0)"] if importante
                              else [f"=N({valor})", 0, 0, 0])
            for j, formato in enumerate(formatos, start=PRIMER_VALOR):
                self.ws.cell(row=fila, column=j).number_format = formato
        f1 = self.fila
        celda = self._panel(pregunta, frase)
        _grafico(self.ws, celda, "bar", self._rango(f0, f1, IZQUIERDO, IZQUIERDO),
                 # la última deja sitio para la cifra de una pérdida, que si no taparía el nombre
                 [(self._rango(f0, f1, PRIMER_VALOR + k, PRIMER_VALOR + k), color, bool(color))
                  for k, color in enumerate((GRIS, AZUL, ROJO, None))])

    # ---- contenido

    def ventas(self):
        if not self._hay("ventas"):
            return
        inicio = self.anios[0]
        desde = str(self.empresa.anios[inicio].anio)
        anios = self.empresa.anios[self.ultimo].anio - self.empresa.anios[inicio].anio
        if anios <= 0 or self._valor("ventas", inicio) is None:
            frase = f"Sus ventas de {self.empresa.anios[self.ultimo].anio}"
        else:
            self._titulo_datos("Ventas")
            a, b = self.datos.ref("ventas", inicio), self.datos.ref("ventas", self.ultimo)
            g = f'$H${self._dato("Crecimiento total", [f"=IFERROR({b}/{a}-1,0)"], "0.0%")}'
            f = self._dato("Crecimiento por año", [f'=IFERROR(({b}/{a})^(1/{anios})-1,"")'], "0.0%")
            frase = _si_hay(g, _cambio(g, "vende", desde, "No: ya casi no vende"))
            self.semaforos.append(_Semaforo(
                f"$H${f}", ("Crece", "Se mantiene", "Decrece"),
                f'"Ventas: "&IF($H${f}>=0,"+","−")&{_numero(f"ABS($H${f})*100", 1)}&"% al año"',
                "ventas"))
        self._por_anios("ventas", "Ventas", "¿Vende más que antes?", frase)

    def reparto(self):
        if not self._hay("ventas", "neta"):
            return
        self._titulo_datos("De cada $100 que vende")
        m = self._medida("Ganancia", "{neta}/{ventas}*100")
        partes = []
        if self._hay("impuesto"):
            partes.append(("Impuestos", self._medida("Impuestos", "{impuesto}/{ventas}*100"), False))
        if self._hay("costo"):
            costo = self._medida("Costo de ventas", "{costo}/{ventas}*100")
            resto, nombre = [costo], "Operar el negocio y otros"
            partes.insert(0, ("Producir lo que vende", costo, False))
        else:
            resto, nombre = [], "Costos, gastos y otros"
        restas = "".join(f"-N({c})" for c in (*resto, *(p[1] for p in partes if p[0] == "Impuestos"), m))
        f = self._dato(nombre, [f"=100{restas}"])
        partes.insert(len(resto), (nombre, f"$H${f}", False))
        frase = _si_hay(m, f'IF({m}>=1,"De cada $100 que vende, gana $"&{_numero(m, 0)},'
                           f'IF({m}>=0,"De cada $100 que vende, gana menos de $1",'
                           f'IF({m}>-1,"Por cada $100 que vende, pierde menos de $1",'
                           f'"Por cada $100 que vende, pierde $"&{_numero(f"-{m}", 0)})))')
        self.semaforos.append(_Semaforo(
            m, ("Gana dinero", "Gana poco", "Pierde dinero"),
            f'IF({m}>=1,"$"&{_numero(m, 0)}&" de cada $100",IF({m}>=0,"Menos de $1 de cada $100",'
            f'"Pierde $"&{_numero(f"-{m}", 0)}&" por cada $100"))',
            "ganancia"))
        self._barras("Reparto de cada $100 de venta", [*partes, ("Ganancia", m, True)],
                     (DOLARES, GANANCIA, DOLARES), "¿En qué se va el dinero de las ventas?", frase)

    def ganancia(self):
        if not self._hay("neta"):
            return
        inicio, anio = self.anios[0], self.empresa.anios[self.ultimo].anio
        desde = str(self.empresa.anios[inicio].anio)
        a, b = self.datos.ref("neta", inicio), self.datos.ref("neta", self.ultimo)
        if inicio == self.ultimo or self._valor("neta", inicio) is None:
            frase = f'=IF({b}>=0,"Ganó dinero en {anio}","Perdió dinero en {anio}")'
        else:
            self._titulo_datos("Ganancia")
            g = f'$H${self._dato("Crecimiento total", [f"=IFERROR({b}/{a}-1,0)"], "0.0%")}'
            frase = (f'=IF({b}<0,"No: perdió dinero en {anio}",IF({a}<=0,"Sí: en {desde} perdía dinero y ahora gana",'
                     + _cambio(g, "gana", desde, "No: ya casi no gana dinero") + "))")
        self._por_anios("neta", "Ganancia (utilidad neta)", "¿Gana más que antes?", frase)

    def pagos(self):
        if "pagos" not in self.limites:
            return
        verde, amarillo = self.limites["pagos"]
        self._titulo_datos("Pagos del año")
        r = self._medida("Disponible en un año por cada $1 que vence", "{activo_corriente}/{pasivo_corriente}")
        uno = f'$H${self._dato("Lo que vence en el año", [1])}'
        frase = _si_hay(r, f'IF({r}>={verde},"Sí",IF({r}>={amarillo},"Va justa","No le alcanza"))&": tiene $"&'
                           f'{_numero(r, 2)}'
                           '&" por cada $1 que debe pagar"')
        self.semaforos.append(_Semaforo(
            r, ("Puede pagar", "Paga justo", "Le falta dinero"), f'"$"&{_numero(r, 2)}&" por cada $1"',
            "pagos"))
        self._barras("Disponible frente a lo que vence", [("Tiene disponible en un año", r, True),
                                                           ("Debe pagar en un año", uno, False)],
                     (CENTAVOS, CENTAVOS, CENTAVOS), "¿Puede pagar lo que vence este año?", frase)

    def deuda(self):
        """Solo semáforo."""
        if "deuda" not in self.limites:
            return
        self._titulo_datos("Deuda")
        neta = self._medida("Deuda menos efectivo (USD millones)", "{deuda}-{efectivo}-{inversiones}")
        genera = self._medida("Lo que genera al año (EBITDA, USD millones)", "{ebitda}")
        f = self._dato("Años de ganancias que debe", [
            f'=IF(COUNT({neta},{genera})<2,"",IF({neta}<=0,0,IF({genera}<=0,99,{neta}/{genera})))'])
        x = f"$H${f}"
        self.semaforos.append(_Semaforo(
            x, ("Deuda manejable", "Deuda alta", "Deuda muy alta"),
            f'IF({x}=0,"Más efectivo que deuda",IF({x}=99,"Hoy no genera para pagarla",'
            f'{_numero(x, 1)}&" años de ganancias"))',
            "deuda", mejor_bajo=True))

    def duenos(self):
        if not self._hay("activo", "patrimonio"):
            return
        self._titulo_datos("De cada $100 que tiene la empresa")
        d = self._medida("De los dueños", "{patrimonio}/{activo}*100")
        self._titulo_datos("Reparto", ["Dueños", "Prestado o por pagar"])
        f = self._dato("De cada $100", [f"=MAX(0,{d})", f"=100-N({d})"], DOLARES)
        frase = _si_hay(d, f'IF({d}>=0,"$"&{_numero(d, 0)}&" de cada $100 son de los dueños",'
                           f'"Debe más de lo que tiene: $"&{_numero(f"100-{d}", 0)}&" por cada $100")')
        celda = self._panel("¿De quién es lo que tiene la empresa?", frase,
                            "Azul: de los dueños.  Gris: " + (
                                "de clientes y otros (normal en su sector)" if self.empresa.es_financiera
                                else "prestado o por pagar"))
        negativo = (self._valor("patrimonio", self.ultimo) or 0) < 0
        _grafico(self.ws, celda, "bar", self._rango(f, f, IZQUIERDO, IZQUIERDO),
                 [(self._rango(f, f, PRIMER_VALOR + k, PRIMER_VALOR + k), color, True)
                  for k, color in enumerate((AZUL, GRIS))], "stacked", None if negativo else 100)

    def valor(self):
        if not self.eva:
            return
        hoja, f_roic, f_wacc = self.eva
        self._titulo_datos("Por cada $100 invertidos")
        celdas = []
        for nombre, f in (("Rinden (ROIC)", f_roic), ("Cuestan (WACC)", f_wacc)):
            origen = hoja.ref(f, self.ultimo)
            fila = self._dato(nombre, [f'=IF(ISNUMBER({origen}),{origen}*100,"")'])
            celdas.append(f"$H${fila}")
        r, c = celdas
        fila = self._dato("Diferencia", [f'=IF(COUNT({r},{c})<2,"",{r}-{c})'])
        dif = f"$H${fila}"
        verde, amarillo = self.limites["valor"]
        self.semaforos.append(_Semaforo(
            dif, ("Crea valor", "Apenas compensa", "Pierde valor"),
            f'"Rinde "&{_numero(r, 1)}&"% y cuesta "&{_numero(c, 1)}&"%"', "valor"))
        frase = _si_hay(dif, f'IF({dif}>={verde},"Sí: rinde más de lo que cuesta",IF({dif}>={amarillo},'
                             '"Apenas: rinde casi lo mismo que cuesta","No: rinde menos de lo que cuesta"))',
                        "No se puede medir con los datos disponibles")
        self._barras("Rendimiento frente a costo", [("Rinde cada $100 invertidos", r, True),
                                                    ("Cuesta conseguir esos $100", c, False)],
                     (CENTAVOS, CENTAVOS, CENTAVOS), "¿Vale la pena el dinero invertido?", frase)

    # ---- semáforo y página

    def poner_semaforo(self):
        # cinco cuadros sobre diez columnas, saltando la de separación
        tramos = ((2, 3), (4, 5), (6, 8), (9, 10), (11, 12))
        for s, (c0, c1) in zip(self.semaforos, tramos, strict=False):
            verde, amarillo = self.limites[s.clave]
            comparador = "<=" if s.mejor_bajo else ">="
            textos = s.textos
            titulo = (f'=IF(ISNUMBER({s.medida}),IF({s.medida}{comparador}{verde},"✔ {textos[0]}",'
                      f'IF({s.medida}{comparador}{amarillo},"⚠ {textos[1]}","✖ {textos[2]}")),"Sin datos")')
            for k, (formula, letra) in enumerate(((titulo, hojas.fuente(size=11, bold=True)),
                                                  (_si_hay(s.medida, s.detalle, "No se puede medir"),
                                                   hojas.fuente(size=9)))):
                fila = FILA_SEMAFORO + k
                self.ws.merge_cells(start_row=fila, end_row=fila, start_column=c0, end_column=c1)
                c = self.ws.cell(row=fila, column=c0, value=formula)
                c.font, c.alignment = letra, Alignment(horizontal="center", vertical="center", wrap_text=True)
            zona = f"{get_column_letter(c0)}{FILA_SEMAFORO}:{get_column_letter(c1)}{FILA_SEMAFORO + 1}"
            blanca = Side(style="thick", color="FFFFFF")           # separa los cuadros
            for fila in self.ws[zona]:
                fila[0].border, fila[-1].border = Border(left=blanca), Border(right=blanca)
            for signo, (fondo, tinta) in hojas.COLOR_RESULTADO.items():
                self.ws.conditional_formatting.add(zona, FormulaRule(
                    formula=[f'LEFT(${get_column_letter(c0)}${FILA_SEMAFORO},1)="{signo}"'],
                    fill=hojas.relleno(fondo), font=LetraDeCelda(color=tinta)))

    def terminar(self):
        ws, anio = self.ws, self.empresa.anios[self.ultimo].anio
        hojas.titulo(ws, "", [])
        ws["A1"] = None
        ws["B1"] = f"{self.empresa.serie.empresa} en gráficos"
        ws["B1"].font = hojas.fuente(size=16, bold=True, color=hojas.AZUL)
        ws["B2"] = f"Año fiscal {anio}. Cifras de sus informes anuales a la SEC (10-K)."
        ws["B3"] = ("«Crea valor» y el último gráfico son una estimación: dependen de los supuestos de la hoja WACC."
                    if self.eva else None)
        for celda in ("B2", "B3"):
            ws[celda].font = hojas.fuente(size=9, color=hojas.GRIS_TEXTO)
        for j in range(1, DERECHO + ANCHO):
            ws.column_dimensions[get_column_letter(j)].width = 2 if j in (1, DERECHO - 1) else 10.5
        for fila, alto in ((1, 24), (FILA_SEMAFORO, 24), (FILA_SEMAFORO + 1, 28)):
            ws.row_dimensions[fila].height = alto
        ultima = FILA_PANELES + (self.panel + 1) // 2 * (FILAS_GRAFICO + 3) - 1
        ws.print_area = f"A1:{get_column_letter(DERECHO + ANCHO - 1)}{ultima}"
        ws.page_setup.orientation, ws.page_setup.paperSize = "portrait", ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.5)


def escribir(ws, empresa, datos, eva: tuple | None):
    """Rellena la hoja `ws`.  Los gráficos para los que faltan datos no se ponen."""
    h = _Hoja(ws, empresa, datos, eva)
    h.criterios()
    h.ventas()
    h.reparto()
    h.ganancia()
    h.pagos()
    h.deuda()
    h.duenos()
    h.valor()
    h.poner_semaforo()
    h.terminar()
