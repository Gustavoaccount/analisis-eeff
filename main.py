"""Punto de entrada del programa Extractor EEFF.

Sin argumentos abre la ventana.  Con --cli funciona sin ventana (ver extractor/cli.py).
"""
import sys

if __name__ == "__main__":
    if "--cli" in sys.argv:
        sys.argv.remove("--cli")
        from extractor.cli import main
    else:
        from extractor.ui.principal import main
    main()
