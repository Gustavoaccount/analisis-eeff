"""Partidas clave para el análisis financiero anual de una empresa.

Cada empresa presenta sus cuentas a su manera.  Este módulo localiza, en las
partidas de sus 10-K, las magnitudes que necesitan los ratios (ventas, deuda,
patrimonio…) por su cuenta estándar o por su etiqueta oficial de la SEC, y dice
cómo calcular las que la empresa no presenta (la utilidad bruta, por ejemplo,
como ventas menos costo).

Aquí no se calcula ninguna cifra: las hojas de Excel (hojas_analisis.py) lo
hacen con fórmulas, para que todo se pueda seguir y modificar.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import excel, series
from .modelos import Documento, EstadoFinanciero, Fila
from .series import Columna, Serie

ACCIONES, POR_ACCION = "acciones", "por_accion"
# Conceptos propios de bancos, aseguradoras y financieras: en ellas la deuda es la materia prima del
# negocio, no hay activo corriente y el WACC, el ROIC y el EVA habituales no tienen sentido.
_CONCEPTOS_FINANCIEROS = {"InterestIncomeExpenseNet", "NoninterestIncome", "Deposits", "PremiumsEarnedNet",
                          "InterestAndDividendIncomeOperating", "LiabilityForFuturePolicyBenefits"}


@dataclass(frozen=True)
class Magnitud:
    """Una cifra clave y dónde encontrarla.

    `opciones` son grupos de nombres, del más al menos fiable: cuentas estándar o etiquetas XBRL.
    Cada año se usa el primer grupo del que la empresa presente algo, sumando todas sus partidas.
    `derivada` es (fórmula, explicación) si se puede calcular a partir de otras: los nombres entre
    llaves son las claves de esas magnitudes.
    """
    clave: str
    nombre: str
    estado: str                            # ER | ESF | EFE, o "" si siempre se calcula
    opciones: tuple = ()
    derivada: tuple | None = None
    unidad: str = "monetario"
    absoluto: bool = False                 # se toma sin signo: unas empresas presentan el gasto en negativo
    mayor: bool = False                    # si hay varias partidas, vale la mayor (el total) y no la suma


MAGNITUDES = (
    # ---- resultados
    Magnitud("ventas", "Ingresos totales", "ER",
             (("Ingresos totales", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"),), mayor=True),
    Magnitud("costo", "Costo de ventas", "ER",
             (("Costo de ventas",), ("CostOfRevenue",), ("CostOfGoodsAndServicesSold",)), absoluto=True, mayor=True),
    Magnitud("bruta", "Utilidad bruta", "ER", (("Utilidad bruta",), ("GrossProfit",)),
             ("{ventas}-{costo}", "Ingresos − Costo de ventas")),
    Magnitud("ebit", "Utilidad operativa (EBIT)", "ER", (("Utilidad operativa",), ("OperatingIncomeLoss",)),
             ("{antes_impuestos}+{intereses}", "Utilidad antes de impuestos + Intereses")),
    Magnitud("intereses", "Gastos por intereses", "ER",
             (("Gastos por intereses",), ("InterestExpense", "InterestExpenseNonoperating", "FinancingInterestExpense"),
              ("InterestExpenseDebt", "FinanceLeaseAndFinancingObligationInterestExpense"),
              ("InterestExpenseOperating", "InterestExpenseNonOperating"),
              ("Intereses pagados",), ("InterestPaidNet",), ("InterestPaid",)), absoluto=True),
    Magnitud("antes_impuestos", "Utilidad antes de impuestos", "ER",
             (("Utilidad antes de impuestos",),
              ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",),
              ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethod"
               "Investments",))),
    Magnitud("impuesto", "Impuesto a la renta", "ER", (("Impuesto a la renta",), ("IncomeTaxExpenseBenefit",))),
    Magnitud("neta", "Utilidad neta", "ER", (("Utilidad neta",), ("ProfitLoss",), ("NetIncomeLoss",))),
    Magnitud("upa", "Utilidad por acción diluida", "ER",
             (("EarningsPerShareDiluted",), ("Utilidad por acción diluida",)), unidad=POR_ACCION),
    Magnitud("acciones", "Acciones promedio diluidas (millones)", "ER",
             (("Acciones promedio ponderadas diluidas",), ("WeightedAverageNumberOfDilutedSharesOutstanding",),
              ("Acciones promedio ponderadas básicas",), ("WeightedAverageNumberOfSharesOutstandingBasic",),
              ("WeightedAverageNumberOfShareOutstandingBasicAndDiluted",)),
             ("{neta}/{upa}", "Utilidad neta ÷ Utilidad por acción diluida"), unidad=ACCIONES, mayor=True),
    # ---- balance
    Magnitud("efectivo", "Efectivo y equivalentes", "ESF",
             (("Efectivo y equivalentes de efectivo",), ("CashAndCashEquivalentsAtCarryingValue",),
              ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",))),
    Magnitud("inversiones", "Inversiones a corto plazo", "ESF",
             (("Inversiones negociables corrientes", "ShortTermInvestments", "MarketableSecuritiesCurrent",
               "AvailableForSaleSecuritiesDebtSecuritiesCurrent", "MarketableSecurities"),)),
    Magnitud("cobrar", "Cuentas por cobrar", "ESF",
             (("Cuentas por cobrar comerciales, neto",), ("AccountsReceivableNetCurrent",), ("ReceivablesNetCurrent",),
              ("AccountsNotesAndLoansReceivableNetCurrent",))),
    Magnitud("inventario", "Inventarios", "ESF", (("Inventarios",), ("InventoryNet",))),
    Magnitud("activo_corriente", "Activo corriente", "ESF", (("Total activo corriente",), ("AssetsCurrent",))),
    Magnitud("activo", "Activo total", "ESF", (("Total activo",), ("Assets",))),
    Magnitud("pagar", "Cuentas por pagar", "ESF",
             (("Cuentas por pagar comerciales",), ("AccountsPayableCurrent",), ("AccountsPayableTradeCurrent",),
              ("AccountsPayableAndAccruedLiabilitiesCurrent",))),
    Magnitud("pasivo_corriente", "Pasivo corriente", "ESF", (("Total pasivo corriente",), ("LiabilitiesCurrent",))),
    Magnitud("deuda_corta", "Deuda financiera a corto plazo", "ESF",
             (("DebtCurrent",),
              ("Deuda a corto plazo (porción corriente)", "Papeles comerciales", "ShortTermBorrowings",
               "OtherShortTermBorrowings", "ShortTermBankLoansAndNotesPayable", "CommercialPaper",
               "NotesAndLoansPayable", "NotesPayableCurrent", "LoansPayableCurrent", "LongTermDebtCurrent",
               "LongTermDebtAndCapitalLeaseObligationsCurrent", "ConvertibleNotesPayableCurrent",
               "FinanceLeaseLiabilityCurrent", "CapitalLeaseObligationsCurrent"))),
    Magnitud("deuda_larga", "Deuda financiera a largo plazo", "ESF",
             (("Deuda a largo plazo", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
               "LongTermNotesPayable", "ConvertibleLongTermNotesPayable", "SeniorLongTermNotes",
               "UnsecuredLongTermDebt", "OtherLongTermDebtNoncurrent", "LongTermLoansPayable",
               "FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligationsNoncurrent"), ("LongTermDebt",))),
    Magnitud("deuda", "Deuda financiera total", "", (),
             ("SUM({deuda_corta},{deuda_larga})", "Deuda a corto + a largo plazo (sin arrendamientos operativos)")),
    Magnitud("patrimonio", "Patrimonio total", "ESF",
             (("Total patrimonio",), ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
              ("Total patrimonio atribuible a accionistas",), ("StockholdersEquity",))),
    Magnitud("pasivo", "Pasivo total", "", (),
             ("{activo}-{patrimonio}", "Activo − Patrimonio")),
    # ---- flujos
    Magnitud("depreciacion", "Depreciación y amortización", "EFE",
             (("Depreciación y amortización",), ("DepreciationDepletionAndAmortization",),
              ("DepreciationAndAmortization",), ("Depreciation",)), absoluto=True),
    Magnitud("operacion", "Flujo de operación", "EFE", (("Flujo de efectivo de actividades de operación",),)),
    Magnitud("capex", "Inversión en activo fijo (CapEx)", "EFE",
             (("Inversiones en propiedades, planta y equipo (CapEx)",),
              ("PaymentsToAcquirePropertyPlantAndEquipment",), ("PaymentsToAcquireProductiveAssets",),
              ("PaymentsToAcquireOtherPropertyPlantAndEquipment",)), absoluto=True, mayor=True),
    Magnitud("dividendos", "Dividendos pagados", "EFE",
             (("Dividendos pagados",), ("PaymentsOfDividends",), ("PaymentsOfDividendsCommonStock",),
              ("PaymentsOfOrdinaryDividends",)), absoluto=True, mayor=True),
    Magnitud("ebitda", "EBITDA", "", (), ("{ebit}+{depreciacion}", "EBIT + Depreciación y amortización")),
    Magnitud("libre", "Flujo de caja libre", "", (), ("{operacion}-{capex}", "Flujo de operación − CapEx")),
)
POR_CLAVE = {m.clave: m for m in MAGNITUDES}
# Magnitudes que una empresa puede no tener (Microsoft casi no tiene inventario, Tesla no paga
# dividendos): si faltan, valen cero y no impiden calcular lo demás.
OPCIONALES = {"inversiones", "inventario", "deuda_corta", "deuda_larga", "dividendos"}


# Partidas que, si la empresa solo las presenta divididas (Caterpillar separa la deuda de su división
# industrial y la de su financiera), se suman para obtener el total
_SUMABLES = {t for clave in ("deuda_corta", "deuda_larga", "intereses") for g in POR_CLAVE[clave].opciones for t in g}


@dataclass
class Hallazgo:
    """De qué partidas sale una magnitud en un año: índices de columna de la serie."""
    magnitud: Magnitud
    partidas: list = field(default_factory=list)


@dataclass
class Empresa:
    """Una empresa y sus años fiscales, del más antiguo al más reciente."""
    serie: Serie
    hallazgos: dict                        # clave de magnitud -> [Hallazgo por año]
    documentos: dict                       # identificador -> Documento

    @property
    def clave(self) -> str:
        return self.serie.clave

    @property
    def anios(self) -> list:
        """Informes 10-K, uno por año."""
        return [f.informe for f in self.serie.anual]

    def valor(self, columna: int, anio: int) -> float | None:
        return self.serie.anual[anio].celdas[columna].valor

    @property
    def es_financiera(self) -> bool:
        conceptos = {t for c in self.serie.columnas for t in c.etiquetas_xbrl}
        sin_corriente = all(not h.partidas for h in self.hallazgos["activo_corriente"])
        return sin_corriente and bool(conceptos & _CONCEPTOS_FINANCIEROS)


def _coincide(col: Columna, grupo: tuple) -> bool:
    return col.estandar in grupo or any(t in grupo for t in col.etiquetas_xbrl)


def _buscar(serie: Serie, magnitud: Magnitud, anio: int) -> Hallazgo:
    """Partidas de las que sale la magnitud en ese año; ninguna si la empresa no la presenta."""
    celdas = serie.anual[anio].celdas
    for grupo in magnitud.opciones:
        halladas = [k for k, c in enumerate(serie.columnas)
                    if c.unidad == magnitud.unidad and celdas[k].valor is not None and _coincide(c, grupo)
                    and (c.tipo == magnitud.estado or (magnitud.clave == "intereses" and c.tipo == "EFE"))]
        if halladas:
            if magnitud.mayor:
                halladas = [max(halladas, key=lambda k: abs(celdas[k].valor))]
            elif magnitud.clave not in ("deuda_corta", "deuda_larga", "inversiones", "intereses"):
                halladas = halladas[:1]
            return Hallazgo(magnitud, halladas)
    return Hallazgo(magnitud)


def _sumar_desgloses(est: EstadoFinanciero) -> EstadoFinanciero:
    """Copia del estado con un total para cada partida sumable que solo aparece desglosada."""
    con_total = {t for f in est.filas_datos() if not f.desglose for t in f.etiqueta_xbrl}
    grupos = {}
    for f in est.filas_datos():
        concepto = f.etiqueta_xbrl[0] if f.etiqueta_xbrl else ""
        if f.desglose and concepto in _SUMABLES - con_total:
            grupos.setdefault(concepto, []).append(f)
    totales = [Fila(filas[0].etiqueta + (" (suma de divisiones)" if len(filas) > 1 else ""), unidad="monetario",
                    valores=[sum(v for v in columna if v is not None) if any(v is not None for v in columna) else None
                             for columna in zip(*(f.valores for f in filas), strict=True)],
                    sec=[""] * len(est.periodos), etiqueta_xbrl=[concepto] * len(est.periodos))
               for concepto, filas in grupos.items()]
    return replace(est, filas=est.filas + totales) if totales else est


def avisos_de_datos(e: Empresa) -> list[str]:
    """Incoherencias entre partidas que delatan que alguna se tomó de la línea equivocada."""
    avisos = []
    for n, inf in enumerate(e.anios):
        cifras = [e.hallazgos[c][n].partidas for c in ("neta", "acciones", "upa")]
        if not all(cifras):
            continue
        neta, acciones, upa = (e.valor(p[0], n) for p in cifras)
        # las participaciones no controladoras y las acciones preferentes explican diferencias pequeñas
        if acciones and abs(neta / acciones - upa) > max(0.5, 0.2 * abs(upa)):
            avisos.append(f"{e.clave} {inf.anio}: la utilidad neta entre el número de acciones da "
                          f"{neta / acciones:,.2f} y la empresa declara {upa:,.2f} por acción. Revisa ambas en la "
                          "hoja Datos.")
    return avisos


def preparar(docs: list[Documento]) -> list[Empresa]:
    """Empresas que tienen al menos un 10-K entre los documentos."""
    docs = [replace(d, estados=[_sumar_desgloses(e) for e in d.estados])
            for d in excel.sin_repetidos(docs) if d.formulario == "10-K"]
    if not docs:
        return []
    bd = excel.combinar([], [r for d in docs for r in excel.registros_de_documento(d)])
    empresas = []
    for serie in series.construir(bd, [excel.registro_de_documento(d) for d in docs]):
        hallazgos = {m.clave: [_buscar(serie, m, n) for n in range(len(serie.anual))] for m in MAGNITUDES}
        empresas.append(Empresa(serie, hallazgos, {d.identificador: d for d in docs}))
    return empresas
