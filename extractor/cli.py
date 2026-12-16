"""Uso sin ventana (línea de comandos).

Lee informes en PDF o los descarga de la SEC, los verifica y, si se pide, los
exporta a Excel.  Ejemplos:

    python probar.py informe.pdf --sec --detalle --excel salida.xlsx
    python probar.py --empresa AAPL --anios 2025,2024 --excel salida.xlsx
    python probar.py --empresa AAPL --anios 2025 --resumen resumen.xlsx \\
                     --partidas "Ingresos totales; Inventarios"
"""
import argparse
import sys

from . import config, edgar, excel, hojas_analisis, resumen
from .pdf_extraccion import extraer_documento
from .sec import verificar_con_sec
from .verificacion import verificar_documento

PARTIDAS_HABITUALES = ("Ingresos totales", "Utilidad neta", "Inventarios", "Propiedades, planta y equipo, neto",
                       "Total activo")


def _lista_de_anios(texto: str) -> set:
    try:
        return {int(a) for a in texto.split(",")}
    except ValueError as e:
        raise argparse.ArgumentTypeError("escribe los años separados por comas: 2025,2024") from e


def _lista_de_partidas(texto: str) -> list:
    return [p.strip() for p in texto.split(";") if p.strip()]


def _argumentos() -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="probar.py", description="Extrae, verifica y exporta estados financieros.")
    p.add_argument("pdf", nargs="*", help="informes 10-K o 10-Q en PDF")
    p.add_argument("--empresa", metavar="TICKER", help="descarga los informes de esta empresa desde la SEC")
    p.add_argument("--anios", type=_lista_de_anios, metavar="2025,2024", help="años fiscales (por defecto, todos)")
    p.add_argument("--copia", default="", metavar="CARPETA", help="guarda ahí una copia de cada informe original")
    p.add_argument("--sec", action="store_true", help="compara los PDF con los datos oficiales de la SEC")
    p.add_argument("--detalle", action="store_true", help="muestra todas las cifras y todas las pruebas")
    p.add_argument("--excel", metavar="SALIDA.xlsx", help="exporta los estados a Excel")
    p.add_argument("--maestro", action="store_true", help="con --excel: agrega a un libro existente")
    p.add_argument("--resumen", metavar="SALIDA.xlsx", help="genera el reporte resumen")
    p.add_argument("--analisis", metavar="SALIDA.xlsx", help="genera el análisis financiero de los 10-K")
    p.add_argument("--partidas", type=_lista_de_partidas, default=PARTIDAS_HABITUALES, metavar="A; B",
                   help="con --resumen: partidas en español o en inglés, separadas por punto y coma")
    p.add_argument("--trimestre", action="store_true", help="con --resumen: el trimestre en lugar del acumulado")
    p.add_argument("--sin-precios", action="store_true",
                   help="no consulta datos de mercado en internet (en --analisis, omite WACC y EVA)")
    args = p.parse_args()
    if not args.pdf and not args.empresa:
        p.error("indica al menos un PDF o --empresa")
    return args


def _descargar(args: argparse.Namespace, correo: str) -> list:
    empresas = edgar.buscar_empresas(args.empresa, correo)
    if not empresas:
        raise SystemExit(f"No se encontró la empresa: {args.empresa}")
    informes = [i for i in edgar.listar_informes(empresas[0], correo) if not args.anios or i.anio_fiscal in args.anios]
    print(f"{empresas[0].texto}: {len(informes)} informe(s)")
    return [edgar.descargar_informe(i, correo, args.copia) for i in informes]


def _mostrar(d, detalle: bool):
    print("=" * 100)
    print(f"{d.archivo}: {d.empresa} | {d.ticker} | {d.formulario} | fin {d.fin_periodo} | {d.url_sec}")
    if d.error:
        print("  ERROR:", d.error)
    for a in d.avisos:
        print("  aviso:", a)
    print("  no incluidos:", d.no_incluidos, "| fuente SEC:", d.fuente_sec)
    for est in d.estados:
        _mostrar_estado(est, detalle)
    ok, rev, err = d.resumen_pruebas()
    print(f"  Pruebas: {ok} correctas, {rev} por revisar, {err} con error | SEC: {d.resumen_sec()}")
    for p in d.pruebas:
        if p.resultado != "ok" or detalle:
            print(f"    [{p.resultado}] {p.estado} | {p.nombre} | {p.periodo} | "
                  f"esp {p.esperado} obt {p.obtenido} | {p.detalle}")


def _mostrar_estado(est, detalle: bool):
    print(f"--- {est.tipo} «{est.titulo}» págs {[p + 1 for p in est.paginas]} escala {est.escala} "
          f"acciones {est.escala_acciones} | {[p.etiqueta for p in est.periodos]}")
    for a in est.avisos:
        print("    aviso:", a)
    for f in est.filas if detalle else ():
        if f.es_seccion:
            print(f"    [{f.etiqueta}]")
            continue
        valores = " ".join("      ·" if v is None else f"{v:>12,.2f}" for v in f.valores)
        marcas = "".join({"coincide": "✓", "diferencia": "✗"}.get(s, "·") for s in f.sec)
        print(f"    {'  ' * f.nivel}{f.etiqueta[:48]:<50}{valores}  {marcas} "
              f"<{f.unidad[:3]}> {f.estandar} | sec: {f.seccion[:25]}")


def _exportar_resumen(args: argparse.Namespace, docs: list, correo: str):
    disponibles = resumen.partidas_disponibles(resumen.preparar(docs))
    pedidas = {p.lower() for p in args.partidas}
    elegidas = [p for p in disponibles if {p.espanol.lower(), p.titulo.lower()} & pedidas]
    faltan = pedidas - {n for p in elegidas for n in (p.espanol.lower(), p.titulo.lower())}
    if faltan:
        print("Partidas que no figuran en estos informes:", "; ".join(sorted(faltan)))
    ruta, avisos = resumen.exportar(docs, args.resumen, [d.identificador for d in docs], [p.clave for p in elegidas],
                                    modo="trimestre" if args.trimestre else "acumulado",
                                    con_precios=not args.sin_precios, correo=correo)
    print("Reporte resumen:", ruta, "| partidas:", len(elegidas), "| avisos:", avisos)


def main():
    if sys.stdout is not None:               # el programa compilado para Windows no tiene consola
        sys.stdout.reconfigure(errors="replace")      # consolas que no conocen «✓» o «−»
    args = _argumentos()
    correo = config.correo()
    descargados = _descargar(args, correo) if args.empresa else []
    docs = descargados + [extraer_documento(ruta) for ruta in args.pdf]
    for d in docs:
        if not d.error:
            verificar_documento(d)
            if args.sec or d.origen == "SEC":
                verificar_con_sec(d, correo)
        _mostrar(d, args.detalle)
    utiles = [d for d in docs if d.estados]
    if args.excel:
        print("Excel:", excel.exportar(utiles, args.excel, maestro=args.maestro))
    if args.analisis:
        ruta, avisos = hojas_analisis.exportar(utiles, args.analisis, not args.sin_precios, correo)
        print("Análisis financiero:", ruta, "| avisos:", avisos)
    if args.resumen:
        _exportar_resumen(args, utiles, correo)


if __name__ == "__main__":
    main()
