import pytest
from conftest import documento
from PySide6.QtCore import QSettings, QThread
from PySide6.QtWidgets import QApplication, QMessageBox

from extractor.ui import dialogo_resumen, dialogos, principal
from extractor.ui.tablas import leer_numero
from extractor.ui.tareas import Tarea
from extractor.verificacion import verificar_documento


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def ajustes_de_prueba(monkeypatch, tmp_path):
    """Las pruebas no leen ni cambian las preferencias del usuario."""
    def ajustes():
        return QSettings(str(tmp_path / "ajustes.ini"), QSettings.IniFormat)
    monkeypatch.setattr("extractor.config.ajustes", ajustes)
    for modulo in (principal, dialogos, dialogo_resumen):
        monkeypatch.setattr(modulo, "ajustes", ajustes)


@pytest.fixture
def ventana(app):
    v = principal.Ventana()
    for ticker in ("AAA", "BBB", "CCC"):
        doc = documento(ticker)
        v.docs.append(doc)
        v.lista.addItem("")
        v.pendientes += 1
        verificar_documento(doc)
        v._documento_listo(doc)
    return v


@pytest.mark.parametrize(("texto", "valor"), [
    ("(1,234)", -1234), ("-5", -5), ("1,234.50", 1234.5), ("—", 0), (" ", None)])
def test_leer_numero(texto, valor):
    assert leer_numero(texto) == valor


def test_al_quitar_se_muestra_el_documento_seleccionado(ventana):
    ventana.lista.setCurrentRow(0)
    ventana.quitar()
    assert ventana.doc_actual().ticker == "BBB"
    assert ventana.l_titulo.text().startswith("BBB Inc.")
    ventana.quitar()
    ventana.quitar()
    assert ventana.docs == [] and not ventana.ac_exportar.isEnabled()


def test_editar_una_cifra_rehace_las_pruebas(ventana):
    ventana.lista.setCurrentRow(1)
    tabla = ventana.pestanas.widget(0)
    tabla.item(0, tabla.C_VALORES).setText("999")
    doc = ventana.doc_actual()
    assert doc.estados[0].filas[0].valores == [999] and doc.estados[0].filas[0].editadas == {0}
    assert doc.semaforo() == "error" and "✖" in ventana.pestanas.tabText(ventana.pestanas.count() - 1)
    tabla.item(0, tabla.C_VALORES).setText("100")
    assert doc.semaforo() == "ok"


def test_un_texto_que_no_es_numero_se_rechaza(ventana, monkeypatch):
    avisos = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: avisos.append(a))
    ventana.lista.setCurrentRow(0)
    tabla = ventana.pestanas.widget(0)
    tabla.item(0, tabla.C_VALORES).setText("abc")
    assert len(avisos) == 1 and tabla.item(0, tabla.C_VALORES).text() == "100"


def test_avisa_si_el_informe_ya_estaba_cargado(ventana):
    repetido = documento("AAA", ruta="/otra/copia.pdf")
    ventana.docs.append(repetido)
    ventana.lista.addItem("")
    ventana.pendientes += 1
    ventana._documento_listo(repetido)
    assert principal.AVISO_REPETIDO in repetido.avisos


def test_la_seleccion_de_partidas_del_resumen(ventana):
    dlg = dialogo_resumen.DialogoResumen(ventana, ventana.docs, "/tmp")
    assert len(dlg.informes_elegidos()) == 3 and not dlg.b_ok.isEnabled()
    dlg.marcadas = {"ER|Ingresos totales"}
    dlg._llenar_arbol()
    assert dlg.claves_elegidas() == ["ER|Ingresos totales"] and dlg.b_ok.isEnabled()
    dlg._marcar_informes(("10-Q",))
    assert dlg.informes_elegidos() == [] and not dlg.b_ok.isEnabled()


def test_el_boton_de_analisis_exige_un_informe_anual(ventana):
    assert ventana.ac_analisis.isEnabled()
    dlg = dialogos.DialogoAnalisis(ventana, ventana.docs, "/tmp")
    assert dlg.ruta.endswith("Análisis financiero AAA-BBB-CCC.xlsx")
    for doc in ventana.docs:
        doc.formulario = "10-Q"
    ventana._actualizar_acciones()
    assert not ventana.ac_analisis.isEnabled() and ventana.ac_exportar.isEnabled()


def test_las_tareas_responden_en_el_hilo_de_la_ventana(app):
    hilos, tarea = [], Tarea(lambda: 7)
    tarea.hecho.connect(lambda r: hilos.append((r, QThread.currentThread() is app.thread())))
    tarea.start()
    tarea.wait(5000)
    app.processEvents()
    assert hilos == [(7, True)]
