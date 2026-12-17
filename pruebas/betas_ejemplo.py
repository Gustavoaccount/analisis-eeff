"""Archivo .xls inventado con la forma de las tablas de betas de Damodaran."""
import datetime as dt
import io

import xlwt

from extractor import damodaran


def archivo(anio: int, betas: dict, corregida_con_formula: bool = True) -> bytes:
    """`betas` es {industria: beta apalancada, o None}.  D/E de 50%, tasa marginal de 20% y efectivo de 10%."""
    libro = xlwt.Workbook()
    texto = libro.add_sheet("Explanations & FAQ")
    texto.write_rich_text(0, 0, ("Beta ", ("sin deuda", xlwt.easyfont("bold on"))))
    ws = libro.add_sheet("Industry Averages")
    ws.write(0, 0, "Date updated:")
    ws.write_merge(0, 0, 1, 3, dt.date(anio + 1, 1, 5), xlwt.easyxf("font: name Verdana, italic on", "D-MMM-YY"))
    ws.write(1, 0, "Do you want to use marginal or effective tax rates in unlevering betas?")
    ws.write(1, 5, "Marginal", xlwt.easyxf("pattern: pattern solid, fore_colour yellow; borders: left thick"))
    ws.write(2, 5, 0.2, xlwt.easyxf(num_format_str="0.00%"))
    for j, t in enumerate(("Industry  Name", "Number of firms", "Beta ", "D/E Ratio", "Effective Tax rate",
                           "Unlevered beta", "Cash/Firm value", "Unlevered beta corrected for cash", "Average")):
        ws.write(3, j, t)
    for n, (industria, beta) in enumerate(betas.items(), start=5):
        for j, v in enumerate((industria, 10, "NA" if beta is None else beta, 0.5, 0.0)):
            ws.write(n - 1, j, v)
        ws.write(n - 1, 5, xlwt.Formula(f'IF($F$2="Effective",C{n}/(1+(1-E{n})*D{n}),C{n}/(1+(1-$F$3)*D{n}))'))
        ws.write(n - 1, 6, 0.1)
        ws.write(n - 1, 7, xlwt.Formula(f"F{n}/(1-G{n})") if corregida_con_formula else (beta or 0) / 1.4 / 0.9)
        ws.write(n - 1, 8, xlwt.Formula(f"AVERAGE(C{n}:$D{n})"))
    ws.col(0).width = 40 * 256
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def tabla(anio: int, betas: dict, **opciones) -> damodaran.Tabla:
    """La misma tabla ya leída.  xlwt no guarda el resultado de las fórmulas: se añade aquí."""
    t = damodaran._leer_tabla(archivo(anio, betas, **opciones))
    t.betas = {n: None if b is None else b / 1.4 / 0.9 for n, b in betas.items()}
    return t
