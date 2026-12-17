"""Verificación aritmética interna de los estados extraídos.

No necesita internet.  Comprueba que los números extraídos "cuadren" entre
sí, igual que lo haría un auditor al revisar sumas:

  * cada total es la suma de sus partidas;
  * activo = pasivo + patrimonio;
  * utilidad bruta, operativa y neta se derivan de las líneas anteriores;
  * efectivo inicial + variación = efectivo final;
  * la utilidad neta coincide entre estados.

Si un número se hubiera leído mal del PDF, alguna de estas igualdades falla.

Cada comprobación produce una `Prueba` con resultado:
  ok       cuadra;
  revisar  algo llama la atención, pero puede tener explicación;
  error    una cifra no cuadra.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from .estandar import FLUJOS
from .modelos import ESTADO_SEC, Documento, EstadoFinanciero, Fila, Prueba

TOLERANCIA = 1.01           # diferencia admitida por redondeo, en la unidad del estado
MAX_PARTIDAS = 60           # cuántas líneas hacia arriba se buscan las partidas de un total
MAX_INTERMEDIAS = 8         # líneas intercaladas que se prueban en una igualdad (2^8 combinaciones)
NOTA_LINEA_IMPRESA = "Línea tomada del informe impreso: los datos de la SEC no la incluyen en este estado"

# «Less: …» es una línea que se resta aunque figure en positivo (p. ej. la parte de la utilidad
# que corresponde a participaciones no controladoras)
_RE_RESTA = re.compile(r"^\(?\s*less\b", re.I)
# el efectivo del flujo puede abarcar más que la línea de efectivo del balance
_RE_EFECTIVO_AMPLIO = re.compile(
    r"restricted|held[ -]for[ -]sale|RestrictedCash|DisposalGroup|DiscontinuedOperations", re.I)


# --------------------------------------------------------------------------- utilidades

def _valor(fila: Fila | None, c: int):
    """Cifra de la columna `c`, o None si no hay fila o columna."""
    if fila is None or c >= len(fila.valores):
        return None
    return fila.valores[c]


def _cifra(v: float) -> str:
    """Número como texto contable: (1,234.5)."""
    t = f"{abs(v):,.2f}".rstrip("0").rstrip(".")
    return f"({t})" if v < 0 else t


def _etiqueta_periodo(est: EstadoFinanciero, c: int) -> str:
    return est.periodos[c].etiqueta if c < len(est.periodos) else f"Columna {c + 1}"


def _precision(est: EstadoFinanciero) -> float:
    """Unidad real de las cifras.

    Algunos estados vienen en dólares pero redondeados a millones: el redondeo admitido debe
    medirse en esa unidad y no en dólares.
    """
    valores = [abs(v) for f in est.filas_datos() if f.unidad == "monetario" for v in f.valores if v]
    if len(valores) < 4:
        return 1.0
    for unidad in (1e9, 1e6, 1e3):
        if all(v % unidad == 0 for v in valores):
            return unidad
    return 1.0


def _holgura_redondeo(sumandos: int) -> float:
    """Diferencia que puede producir el redondeo al sumar n cifras redondeadas, con tope de 3 unidades."""
    return min(3.0, 0.5 * (sumandos + 1)) + 0.01


# --------------------------------------------------------------------------- sumas de partidas

@dataclass
class _Grupo:
    """Líneas que, sumadas, dan un total en algunas o en todas las columnas."""
    cuadran: list               # columnas en las que la suma coincide con el total
    primera: int                # índice de la primera partida del grupo
    cantidad: int               # cuántas líneas se sumaron
    sumas: list                 # suma por columna
    partidas: list              # índices de las líneas sumadas
    resta_less: bool = False    # las líneas «Less: …» se restaron
    por_redondeo: bool = False  # cuadra admitiendo el redondeo de una suma larga
    con_desglose: bool = False  # incluye líneas desglosadas del final del estado


def _subtotales_implicitos(filas: list, ncol: int, tol: float) -> dict:
    """Líneas que son la suma de las 2-6 anteriores aunque no se llamen «Total» -> {índice: primera partida}."""
    hallados = {}
    for t, fila in enumerate(filas):
        if fila.es_total or fila.desglose or not any(fila.valores):
            continue
        columnas = range(min(ncol, len(fila.valores)))
        for k in range(2, min(6, t) + 1):
            partes = filas[t - k:t]
            if any(f.desglose for f in partes):
                break
            if sum(1 for f in partes if any(f.valores)) < 2:
                continue
            if all(abs(sum(_valor(f, c) or 0.0 for f in partes) - (fila.valores[c] or 0.0)) <= tol
                   for c in columnas):
                hallados[t] = t - k
                break
    return hallados


def _buscar_grupo(filas: list, t: int, cols: list, ncol: int, unidad: float, saltos: dict) -> _Grupo | None:
    """Busca hacia arriba el grupo de líneas que suma el total `filas[t]` en las columnas `cols`.

    Se lleva la suma de dos maneras a la vez: tal cual, y restando las líneas «Less: …».  Al llegar
    a un subtotal ya comprobado se salta a la línea anterior a su primera partida (`saltos`), para
    no contar dos veces las mismas cifras.  Si ningún grupo cuadra en todas las columnas, devuelve
    el que cuadra en más.
    """
    total = filas[t]
    tol = TOLERANCIA * unidad
    directa, con_resta = [0.0] * ncol, [0.0] * ncol
    mejor = redondeado = con_desglose = None
    partidas = []
    # En los datos de la SEC, las líneas desglosadas (por segmento, por clase de acción…) van al
    # final del estado y no encima de su total: p. ej. la deuda emitida por cada segmento dentro
    # del financiamiento, o las acciones preferentes dentro del patrimonio.
    desglosadas = [] if total.desglose else [f for f in filas if f.desglose]
    suma_desglose = [sum(_valor(f, c) or 0.0 for f in desglosadas) for c in range(ncol)]

    def cuadra(suma, c, margen):
        return abs(suma[c] - total.valores[c]) <= margen

    j = t - 1
    while j >= 0 and len(partidas) < MAX_PARTIDAS:
        resta = bool(_RE_RESTA.match(filas[j].etiqueta))
        for c in range(ncol):
            v = _valor(filas[j], c) or 0.0
            directa[c] += v
            con_resta[c] += -v if resta else v
        partidas.append(j)
        n = len(partidas)
        primera = saltos.get(j, j)
        if desglosadas and con_desglose is None:
            suma = [a + b for a, b in zip(directa, suma_desglose, strict=True)]
            if all(cuadra(suma, c, tol) for c in cols):
                con_desglose = _Grupo(list(cols), primera, n + len(desglosadas), suma, list(partidas),
                                      con_desglose=True)
        if n >= 2:
            for resta_less, suma in ((False, directa), (True, con_resta)):
                bien = [c for c in cols if cuadra(suma, c, tol)]
                if bien and (mejor is None or len(bien) > len(mejor.cuadran)):
                    mejor = _Grupo(bien, primera, n, list(suma), list(partidas), resta_less)
                if len(bien) == len(cols):
                    return mejor
                if redondeado is None and n >= 3 and 2 * len(bien) >= len(cols) and all(
                        cuadra(suma, c, _holgura_redondeo(n) * unidad) for c in cols):
                    redondeado = _Grupo(list(cols), primera, n, list(suma), list(partidas), resta_less,
                                        por_redondeo=True)
        j = primera - 1
    return con_desglose or redondeado or mejor


def _con_lineas_del_final(filas: list, t: int, cols: list, ncol: int, tol: float, saltos: dict) -> _Grupo | None:
    """Como `_buscar_grupo`, añadiendo una o dos líneas que la SEC coloca después del efectivo final.

    Lo hace con las que llevan un desglose: en el informe impreso sí están encima de su total.  Solo se
    admite si cuadra en todas las columnas.
    """
    ultimo = max((k for k, f in enumerate(filas) if f.estandar in FLUJOS), default=len(filas))
    finales = [(k, f) for k, f in enumerate(filas) if k > ultimo and any(f.valores)]
    agregados = [g for n in (1, 2) for g in combinations(finales, n)]
    suma, partidas, j = [0.0] * ncol, [], t - 1
    while j >= 0 and len(partidas) < MAX_PARTIDAS:
        for c in range(ncol):
            suma[c] += _valor(filas[j], c) or 0.0
        partidas.append(j)
        primera = saltos.get(j, j)
        for g in agregados if len(partidas) >= 3 else ():
            total = [suma[c] + sum(_valor(f, c) or 0.0 for _, f in g) for c in range(ncol)]
            if all(abs(total[c] - filas[t].valores[c]) <= tol for c in cols):
                return _Grupo(list(cols), primera, len(partidas) + len(g), total, partidas + [k for k, _ in g],
                              con_desglose=True)
        j = primera - 1
    return None


def _explicar_descuadre(filas: list, grupo: _Grupo, c: int, total: float, tol: float, de_pdf: bool) -> str:
    """Texto que ayuda a encontrar la cifra que impide que cuadre la columna `c`."""
    sobra = grupo.sumas[c] - total
    cambio_de_signo = []
    for k in grupo.partidas:
        v = _valor(filas[k], c)
        aporte = -v if (v and grupo.resta_less and _RE_RESTA.match(filas[k].etiqueta)) else v
        if v and abs(2 * aporte - sobra) <= tol:
            cambio_de_signo.append(filas[k])
    sin_cifra = [filas[k] for k in grupo.partidas if c < len(filas[k].valores) and filas[k].valores[c] is None]
    if len(cambio_de_signo) != 1 and len(sin_cifra) == 1:
        origen = "" if de_pdf else " en los datos de la SEC (la empresa no la etiquetó)"
        return (f"En esta columna la línea «{sin_cifra[0].etiqueta[:70]}» no trae cifra{origen}. "
                f"La suma cuadraría con {-sobra:,.0f}: si es la cifra del informe, escríbela con doble clic.")
    detalle = ("La suma cuadra en las otras columnas pero no en esta: revisa en el PDF las cifras de esta columna."
               if de_pdf else
               "La suma cuadra en las otras columnas pero no en esta: los datos de la SEC pueden traer un signo "
               "distinto al del informe impreso. Compáralo con el informe.")
    if len(cambio_de_signo) == 1:
        v = cambio_de_signo[0].valores[c]
        detalle += (f" Cuadraría si «{cambio_de_signo[0].etiqueta[:70]}» fuera {-v:,.0f} en lugar de {v:,.0f};"
                    " si así figura en el informe, corrígelo con doble clic.")
    return detalle


def _es_total(est: EstadoFinanciero, fila: Fila) -> bool:
    return fila.es_total or (est.tipo == "EFE" and fila.estandar in FLUJOS)


def comprobar_totales(est: EstadoFinanciero, de_pdf: bool = True) -> list:
    """Cada fila 'Total ...' debe ser la suma de las filas que la preceden.

    Si la suma coincide en unas columnas y no en otras, las que fallan se
    marcan: en un PDF suele ser una cifra mal leída (error); en datos de la
    SEC, un signo distinto al del informe impreso (revisar).  Si no se halla
    ningún grupo, en un PDF se avisa; en datos de la SEC solo para los tres
    flujos de efectivo, porque allí algunos totales no tienen sus partidas
    justo encima.
    """
    pruebas = []
    filas = [f for f in est.filas_datos() if f.unidad == "monetario"]
    ncol = len(est.periodos)
    unidad = _precision(est)
    tol = TOLERANCIA * unidad
    implicitos = _subtotales_implicitos(filas, ncol, tol)
    comprobados = {}                  # índice de cada total ya comprobado -> índice de su primera partida
    for t, fila in enumerate(filas):
        cols = [c for c in range(ncol) if _valor(fila, c) is not None]
        if not cols or not _es_total(est, fila):
            continue
        grupo = _buscar_grupo(filas, t, cols, ncol, unidad, comprobados)
        if implicitos and (grupo is None or len(grupo.cuadran) < len(cols) or grupo.por_redondeo):
            # segundo intento: saltando también los subtotales que no se llaman «Total»
            otro = _buscar_grupo(filas, t, cols, ncol, unidad, {**implicitos, **comprobados})
            if otro and len(otro.cuadran) == len(cols) and not otro.por_redondeo:
                grupo = otro
        if est.tipo == "EFE" and not de_pdf and len(cols) >= 2 and (
                grupo is None or 2 * len(grupo.cuadran) < len(cols)):
            grupo = _con_lineas_del_final(filas, t, cols, ncol, tol, comprobados) or grupo
        nombre = f"Suma de partidas = {fila.etiqueta}"
        # basta con que cuadre en la mitad de las columnas para saber que el grupo es el correcto
        if grupo and (len(grupo.cuadran) == len(cols) or (len(cols) >= 2 and 2 * len(grupo.cuadran) >= len(cols))):
            comprobados[t] = grupo.primera
            pruebas += [_prueba_de_total(est, filas, fila, grupo, c, nombre, unidad, de_pdf) for c in cols]
        elif de_pdf or (est.tipo == "EFE" and fila.estandar in FLUJOS):
            pruebas.append(Prueba(est.nombre, nombre, "Todas", None, None, "revisar",
                                  "No se encontró un grupo de líneas anteriores que sume este total; "
                                  "compáralo con el " + ("PDF." if de_pdf else "informe.")))
    return pruebas


def _prueba_de_total(est, filas, fila, grupo: _Grupo, c: int, nombre: str, unidad: float, de_pdf: bool) -> Prueba:
    total, suma = fila.valores[c], grupo.sumas[c]
    tol = TOLERANCIA * unidad
    if c not in grupo.cuadran:
        return Prueba(est.nombre, nombre, _etiqueta_periodo(est, c), total, round(suma, 4),
                      "error" if de_pdf else "revisar", _explicar_descuadre(filas, grupo, c, total, tol, de_pdf))
    if grupo.con_desglose:
        detalle = f"Suma de {grupo.cantidad} líneas: las anteriores más las desglosadas al final del estado"
    else:
        detalle = f"Suma de las {grupo.cantidad} líneas anteriores"
        if grupo.resta_less:
            detalle += " (las líneas «Less» se restan)"
    diferencia = abs(suma - total)
    if grupo.por_redondeo and diferencia > tol:
        detalle += f"; diferencia de {diferencia / unidad:,.0f} por redondeo de las partidas"
    return Prueba(est.nombre, nombre, _etiqueta_periodo(est, c), total, round(suma, 4), "ok", detalle)


# --------------------------------------------------------------------------- igualdades contables

@dataclass
class _Termino:
    """Sumando de una igualdad: signo * cuenta estándar."""
    signo: int
    cuenta: str
    opcional: bool = False


@dataclass
class _Ensayo:
    """Resultado de evaluar una igualdad con una lista concreta de términos."""
    totales: dict               # columna -> suma de los términos
    objetivo: Fila
    tol: float
    intermedias: list           # líneas intercaladas que hubo que sumar
    resta_less: bool = False    # las intercaladas «Less: …» se restaron

    @property
    def fallos(self) -> int:
        return sum(1 for c, v in self.totales.items() if abs(v - self.objetivo.valores[c]) > self.tol)


def _aporte(fila: Fila, c: int, resta_less: bool) -> float:
    v = _valor(fila, c) or 0.0
    return -v if resta_less and _RE_RESTA.match(fila.etiqueta) else v


def _lineas_intermedias(est: EstadoFinanciero, objetivo: Fila, terminos: list, totales: dict, tol: float,
                        resta_less: bool) -> list:
    """Líneas entre los términos y el resultado que explican la diferencia en todas las columnas a la vez.

    `terminos` es [(término, fila)].  Se prueban todas las combinaciones, de menos a más líneas.
    """
    datos = est.filas_datos()
    posicion = {id(f): k for k, f in enumerate(datos)}
    usadas = {id(f) for _, f in terminos} | {id(objetivo)}
    lugares = [posicion[i] for i in usadas]
    obligatorios = [posicion[id(f)] for t, f in terminos if not t.opcional]
    destino = posicion[id(objetivo)]

    def candidatas(desde, hasta):
        return [f for f in datos[desde:hasta] if id(f) not in usadas and f.unidad == "monetario"
                and not f.desglose and any(_valor(f, c) for c in totales)]

    entre = candidatas(min(lugares), max(lugares))
    if len(entre) > MAX_INTERMEDIAS and obligatorios and max(obligatorios) < destino:
        entre = candidatas(max(obligatorios), destino)        # solo lo que va tras el último término
    if not 0 < len(entre) <= MAX_INTERMEDIAS:
        return []
    for mascara in sorted(range(1, 2 ** len(entre)), key=int.bit_count):
        grupo = [f for k, f in enumerate(entre) if mascara >> k & 1]
        if all(abs(v + sum(_aporte(f, c, resta_less) for f in grupo) - objetivo.valores[c]) <= tol
               for c, v in totales.items()):
            return grupo
    return []


def _ensayar(est: EstadoFinanciero, objetivo: Fila, terminos: list, intermedias: bool, unidad: float) -> _Ensayo | None:
    """Evalúa la igualdad con esos términos; None si falta alguna cuenta obligatoria."""
    filas = [(t, est.buscar(t.cuenta)) for t in terminos]
    if any(f is None and not t.opcional for t, f in filas):
        return None
    filas = [(t, f) for t, f in filas if f is not None]
    # cada término está redondeado: se admite la diferencia de redondeo correspondiente
    tol = max(TOLERANCIA, _holgura_redondeo(len(filas))) * unidad
    totales = {}
    for c in range(len(est.periodos)):
        if _valor(objetivo, c) is None or any(_valor(f, c) is None and not t.opcional for t, f in filas):
            continue
        totales[c] = sum((t.signo * (_valor(f, c) or 0.0) for t, f in filas), 0.0)
    if not totales:
        return None
    ensayo = _Ensayo(totales, objetivo, tol, [])
    if intermedias and ensayo.fallos:
        for ensayo.resta_less in (False, True):
            ensayo.intermedias = _lineas_intermedias(est, objetivo, filas, totales, tol, ensayo.resta_less)
            if ensayo.intermedias:
                break
        for f in ensayo.intermedias:
            for c in totales:
                totales[c] += _aporte(f, c, ensayo.resta_less)
    return ensayo


def _igualdad(est: EstadoFinanciero, nombre: str, cuenta: str, *listas: list, grave: bool = True,
              intermedias: bool = False, estructural: bool = False) -> list:
    """Comprueba que `cuenta` sea la suma de los términos dados.

    `listas` son una o más listas de términos igualmente válidas (p. ej. el impuesto presentado en
    positivo o en negativo); se usa la que mejor cuadra.  Con `intermedias`, si la igualdad no
    cuadra se prueba a sumar líneas que el estado intercala entre los términos y el resultado
    (operaciones discontinuadas, efectivo reclasificado a activos mantenidos para la venta…).  Con
    `estructural`, si no cuadra en ninguna columna no se informa: el estado no sigue ese esquema
    (p. ej. no presenta utilidad bruta) y no hay nada que revisar.
    """
    objetivo = est.buscar(cuenta)
    if objetivo is None:
        return []
    unidad = _precision(est)
    mejor = None
    for terminos in listas:
        ensayo = _ensayar(est, objetivo, terminos, intermedias, unidad)
        if ensayo is not None and (mejor is None or ensayo.fallos < mejor.fallos):
            mejor = ensayo
        if mejor is not None and not mejor.fallos:
            break
    if mejor is None or (estructural and mejor.fallos == len(mejor.totales)):
        return []
    incluye = ("Incluye: " + "; ".join(f"«{f.etiqueta[:60]}»" for f in mejor.intermedias)) if mejor.intermedias else ""
    pruebas = []
    for c, total in mejor.totales.items():
        diferencia = abs(total - objetivo.valores[c])
        bien = diferencia <= mejor.tol
        detalle = incluye
        if bien and diferencia > TOLERANCIA * unidad:
            detalle = (incluye + " " if incluye else "") + f"Diferencia de {diferencia / unidad:,.0f} por redondeo."
        pruebas.append(Prueba(est.nombre, nombre, _etiqueta_periodo(est, c), objetivo.valores[c], round(total, 4),
                              "ok" if bien else ("error" if grave else "revisar"), detalle))
    return pruebas


def _comprobar_resultados(er: EstadoFinanciero, de_pdf: bool) -> list:
    antes, impuesto = _Termino(1, "Utilidad antes de impuestos"), "Impuesto a la renta"
    return (
        _igualdad(er, "Utilidad bruta = Ingresos − Costo de ventas", "Utilidad bruta",
                  [_Termino(1, "Ingresos totales"), _Termino(-1, "Costo de ventas")], estructural=not de_pdf)
        + _igualdad(er, "Utilidad operativa = Utilidad bruta − Gastos operativos", "Utilidad operativa",
                    [_Termino(1, "Utilidad bruta"), _Termino(-1, "Total gastos operativos")], estructural=not de_pdf)
        + _igualdad(er, "Utilidad neta = Utilidad antes de impuestos − Impuesto a la renta", "Utilidad neta",
                    [antes, _Termino(-1, impuesto)],
                    [antes, _Termino(1, impuesto)],     # algunas empresas presentan el impuesto ya en negativo
                    intermedias=True))


def _comprobar_resultado_integral(eri: EstadoFinanciero, de_pdf: bool) -> list:
    return _igualdad(eri, "Resultado integral total = Utilidad neta + Otro resultado integral",
                     "Resultado integral total",
                     [_Termino(1, "Utilidad neta"), _Termino(1, "Total otro resultado integral")],
                     grave=False, intermedias=True, estructural=not de_pdf)


def _comprobar_balance(esf: EstadoFinanciero) -> list:
    return _igualdad(esf, "Total activo = Total pasivo y patrimonio", "Total activo",
                     [_Termino(1, "Total pasivo y patrimonio")], intermedias=True)


def _comprobar_flujos(efe: EstadoFinanciero) -> list:
    inicial, final = "Efectivo al inicio del período", "Efectivo al final del período"
    variacion = "Aumento (disminución) neto de efectivo"
    flujos = [_Termino(1, f) for f in FLUJOS]
    pruebas = _igualdad(efe, "Efectivo final = Efectivo inicial + Variación neta", final,
                        [_Termino(1, inicial), _Termino(1, variacion)], intermedias=True)
    pruebas += _igualdad(efe, "Variación neta = Operación + Inversión + Financiamiento (+ tipo de cambio)", variacion,
                         [*flujos, _Termino(1, "Efecto de la variación del tipo de cambio", opcional=True)],
                         flujos,    # algunas empresas muestran la variación antes del efecto del tipo de cambio
                         intermedias=True)
    # el efectivo inicial de un año es el final del año anterior
    iniciales, finales = _por_periodo(efe, inicial), _por_periodo(efe, final)
    for (fecha, meses), v_ini in iniciales.items():
        if meses != 12:
            continue
        for (fecha_previa, meses_previos), v_fin in finales.items():
            if meses_previos == 12 and 350 <= (fecha - fecha_previa).days <= 380:
                pruebas.append(Prueba(efe.nombre, "Efectivo inicial = Efectivo final del año anterior",
                                      f"12M al {fecha.strftime('%d/%m/%Y')}", v_fin, v_ini,
                                      "ok" if abs(v_fin - v_ini) <= TOLERANCIA else "error"))
    return pruebas


# --------------------------------------------------------------------------- lectura del estado

def _comprobar_lectura(est: EstadoFinanciero, de_pdf: bool) -> list:
    """¿Se leyeron bien las columnas, las fechas y la moneda?"""
    pruebas = []

    def revisar(nombre, detalle):
        pruebas.append(Prueba(est.nombre, nombre, "Todas", None, None, "revisar", detalle))

    incompletas = [f.etiqueta for f in est.filas_datos()
                   if any(v is None for v in f.valores) and any(v is not None for v in f.valores)]
    if incompletas and de_pdf:
        revisar("Filas con celdas vacías",
                "Revisa estas líneas en el PDF: " + "; ".join(e[:40] for e in incompletas[:6]))
    if not est.periodos or any(p.fin is None for p in est.periodos):
        revisar("Fechas de las columnas", "No se pudo leer la fecha de alguna columna.")
    elif not de_pdf and est.tipo != "ESF" and any(p.meses is None for p in est.periodos):
        revisar("Duración de las columnas", "No se pudo leer si alguna columna es trimestral o acumulada.")
    claves = [p.clave() for p in est.periodos]
    if len(set(claves)) < len(claves):
        revisar("Columnas repetidas", "Dos columnas quedaron con el mismo período; revisa el encabezado.")
    if est.moneda != "USD":
        revisar("Moneda del informe", f"El informe está en {est.moneda}, no en dólares estadounidenses. Las cifras se "
                                      "conservan como figuran, pero el Excel las rotula como USD: tenlo en cuenta.")
    return pruebas


def _informar_ajustes(est: EstadoFinanciero) -> list:
    """Deja constancia de las cifras que se ajustaron al informe impreso (ver impreso.py)."""
    pruebas = []
    for f in est.filas_datos():
        if f.nota == NOTA_LINEA_IMPRESA:
            pruebas.append(Prueba(
                est.nombre, f"Línea añadida desde el informe impreso: {f.etiqueta}", "Todas", None, None, "ok",
                "El estado impreso incluye esta línea, pero los datos de la SEC no la traen en este estado. "
                "Se añadió con las cifras del informe; con ella cuadran las sumas."))
        for c, original in sorted(f.signo_sec.items()):
            v = _valor(f, c)
            if v is None or not original:
                continue
            if v == -original:
                pruebas.append(Prueba(
                    est.nombre, f"Signo según el informe impreso: {f.etiqueta}", _etiqueta_periodo(est, c), v, v, "ok",
                    f"Los datos de la SEC traen {_cifra(original)} y el informe impreso muestra {_cifra(v)}. "
                    "Se usa la cifra del informe impreso."))
            elif v == 0:
                pruebas.append(Prueba(
                    est.nombre, f"Cifra que no figura en el estado impreso: {f.etiqueta}", _etiqueta_periodo(est, c),
                    0.0, 0.0, "ok",
                    f"Los datos de la SEC traen {_cifra(original)} en esta línea, pero el estado impreso "
                    "muestra un guion (el dato proviene de una nota). Se deja en cero, como en el informe."))
    return pruebas


# --------------------------------------------------------------------------- entre estados

def _por_periodo(est: EstadoFinanciero | None, cuenta: str, sin_escala: bool = False) -> dict:
    """{(fin, meses): valor} de una cuenta estándar; con `sin_escala`, el importe completo."""
    f = est.buscar(cuenta) if est else None
    if f is None:
        return {}
    mult = f.multiplicador(est) if sin_escala else 1
    return {p.clave(): f.valores[c] * mult for c, p in enumerate(est.periodos)
            if p.fin and _valor(f, c) is not None}


def _comparar(nombre: str, periodo: str, est_a, v_a: float, est_b, v_b: float, grave=True, detalle="") -> Prueba:
    """Compara dos importes completos de estados que pueden venir en escalas distintas."""
    igual = abs(v_a - v_b) <= TOLERANCIA * max(est_a.escala, est_b.escala)
    return Prueba("Entre estados", nombre, periodo, v_a / est_a.escala, round(v_b / est_a.escala, 4),
                  "ok" if igual else ("error" if grave else "revisar"), "" if igual else detalle)


def _otras_utilidades(er: EstadoFinanciero, periodo) -> list:
    """Importes completos de todas las líneas de utilidad neta del estado de resultados en ese período."""
    return [f.valores[c] * f.multiplicador(er) for c, p in enumerate(er.periodos) if p.clave() == periodo
            for f in er.filas_datos() if not f.desglose and f.unidad == "monetario" and _valor(f, c) is not None
            and re.search(r"^(consolidated )?net (income|loss|earnings)\b", f.etiqueta, re.I)]


def _comprobar_utilidad_neta(er, otro) -> list:
    """La utilidad neta del estado de resultados es la misma que encabeza `otro` (flujos o integrales)."""
    if er is None or otro is None:
        return []
    cuenta = "Utilidad neta"
    base, fila = _por_periodo(er, cuenta, sin_escala=True), otro.buscar(cuenta)
    # si el otro estado parte del resultado de operaciones continuas, no es la misma cifra
    parcial = fila is not None and any("ContinuingOperations" in t for t in fila.etiqueta_xbrl)
    pruebas = []
    for (fecha, meses), v in _por_periodo(otro, cuenta, sin_escala=True).items():
        if (fecha, meses) not in base:
            continue
        propia = base[(fecha, meses)]
        if abs(propia - v) > TOLERANCIA * max(er.escala, otro.escala):
            # uno puede partir de la utilidad de los accionistas y el otro incluir la de los no controladores
            propia = next((u for u in _otras_utilidades(er, (fecha, meses))
                           if abs(u - v) <= TOLERANCIA * max(er.escala, otro.escala)), propia)
        prueba = _comparar(f"{cuenta}: {er.nombre} = {otro.nombre}", f"{meses}M al {fecha.strftime('%d/%m/%Y')}",
                           er, propia, otro, v)
        if prueba.resultado == "ok" or not parcial:
            pruebas.append(prueba)
    return pruebas


def _comprobar_efectivo(esf, efe) -> list:
    """El efectivo final del flujo es el efectivo del balance."""
    if esf is None or efe is None:
        return []
    cuenta = "Efectivo al final del período"
    fila = efe.buscar(cuenta)
    saldos = {fecha: v for (fecha, _), v in
              _por_periodo(esf, "Efectivo y equivalentes de efectivo", sin_escala=True).items()}
    pruebas = []
    for (fecha, _), v in _por_periodo(efe, cuenta, sin_escala=True).items():
        if fecha not in saldos:
            continue
        prueba = _comparar("Efectivo final del flujo = Efectivo del balance",
                           f"Saldo al {fecha.strftime('%d/%m/%Y')}", esf, saldos[fecha], efe, v,
                           grave=False, detalle="Puede deberse a efectivo restringido.")
        # si el flujo incluye efectivo restringido o de activos mantenidos para la venta, no tiene
        # por qué coincidir con la línea de efectivo del balance
        amplio = _RE_EFECTIVO_AMPLIO.search(fila.etiqueta + " " + " ".join(fila.etiqueta_xbrl))
        if prueba.resultado == "ok" or not amplio:
            pruebas.append(prueba)
    return pruebas


# --------------------------------------------------------------------------- documento completo

def verificar_documento(doc: Documento) -> list:
    """Rehace todas las pruebas internas del documento y conserva las de la SEC, si ya se hicieron."""
    de_pdf = doc.origen != "SEC"
    pruebas = []
    for est in doc.estados:
        pruebas += comprobar_totales(est, de_pdf) + _comprobar_lectura(est, de_pdf) + _informar_ajustes(est)
    faltan = doc.estados_que_faltan() if doc.estados else []
    if faltan:
        pruebas.append(Prueba("Documento", "Están los tres estados principales", "—", None, None, "revisar",
                              f"Falta: {', '.join(faltan)}. " +
                              ("Revisa el PDF." if de_pdf else "Vuelve a descargar el informe.")))
    elif doc.no_leidos:
        pruebas.append(Prueba("Documento", "Se leyeron todos los estados del informe", "—", None, None, "revisar",
                              f"Falta «{'», «'.join(doc.no_leidos)}». Quita el informe y vuelve a descargarlo."))
    er, eri, esf, efe = (doc.estado(t) for t in ("ER", "ERI", "ESF", "EFE"))
    if er:
        pruebas += _comprobar_resultados(er, de_pdf)
    if eri:
        pruebas += _comprobar_resultado_integral(eri, de_pdf)
    if esf:
        pruebas += _comprobar_balance(esf)
    if efe:
        pruebas += _comprobar_flujos(efe)
    pruebas += _comprobar_utilidad_neta(er, efe) + _comprobar_utilidad_neta(er, eri) + _comprobar_efectivo(esf, efe)
    doc.pruebas = pruebas + [p for p in doc.pruebas if p.estado == ESTADO_SEC]
    return doc.pruebas
