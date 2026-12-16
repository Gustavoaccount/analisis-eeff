"""Crea un informe inventado en PDF.  Lo usan las pruebas y la comprobación del programa empaquetado.

    python pruebas/ejemplo.py informe.pdf
"""
import sys

import pymupdf

COLUMNAS = (400, 500)        # borde derecho de cada columna de cifras


def escribir(pagina, y, etiqueta, *celdas, x=72):
    pagina.insert_text((x, y), etiqueta, fontsize=9)
    for borde, texto in zip(COLUMNAS, celdas, strict=False):
        pagina.insert_text((borde - pymupdf.get_text_length(texto, fontsize=9), y), texto, fontsize=9)


def crear_pdf(ruta):
    doc = pymupdf.open()
    portada = doc.new_page()
    for n, texto in enumerate(("FORM 10-K", "For the fiscal year ended December 31, 2025", "ACME CORPORATION",
                               "(Exact name of registrant as specified in its charter)")):
        portada.insert_text((72, 100 + 30 * n), texto, fontsize=11)
    p = doc.new_page()
    escribir(p, 80, "CONSOLIDATED BALANCE SHEETS", x=220)
    escribir(p, 100, "(In millions)", "2025", "2024")
    filas = (("Current assets:",), ("Cash and cash equivalents", "$(1,200)", "900"), ("Inventories", "2,000", "1,100"),
             ("Other", "( 50 )", "-"), ("Total current assets", "750", "2,000"), ("Goodwill", "250", "500"),
             ("Total assets", "1,000", "2,500"))
    for n, (etiqueta, *celdas) in enumerate(filas):
        dentro = 0 < n < 4
        escribir(p, 125 + 18 * n, etiqueta, *celdas, x=84 if dentro else 72)
    p.insert_text((72, 300), "See accompanying notes to the financial statements of the company.", fontsize=9)
    doc.save(ruta)


if __name__ == "__main__":
    crear_pdf(sys.argv[1])
