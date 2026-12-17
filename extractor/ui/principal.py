"""Ventana principal: lista de documentos, sus estados, las pruebas y la vista previa."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import NOMBRE_APP, __version__, excel, hojas_analisis, resumen
from ..config import ajustes, correo, usar_sec
from ..modelos import Documento, EstadoFinanciero
from ..verificacion import verificar_documento
from .dialogo_resumen import DialogoResumen
from .dialogo_sec import DialogoSEC
from .dialogos import DialogoAnalisis, DialogoConfig, DialogoExportar
from .estilo import AZUL, COLORES, NOMBRES_CORTOS, TEXTO_SEMAFORO, aplicar_tema, etiqueta, icono_app, punto_de_color
from .tablas import TablaEstado, TablaPruebas
from .tareas import Procesador, Tarea
from .vista_pdf import VistaPDF

ESPERA_AL_CERRAR = 15_000        # milisegundos que se espera a que termine una descarga en curso
AVISO_REPETIDO = "Este informe ya está en la lista, cargado desde otra fuente: al exportar se usa solo el primero."

AYUDA = (
    "<b>1.</b> Agrega o arrastra informes 10-K o 10-Q en PDF, o pulsa <b>Buscar en la SEC</b> para "
    "descargarlos por ticker o nombre, eligiendo uno o varios años fiscales.<br>"
    "<b>2.</b> Revisa el semáforo de cada documento: verde = todas las pruebas correctas; "
    "ámbar = hay algo por revisar; rojo = alguna cifra no cuadra.<br>"
    "<b>3.</b> Selecciona una fila para verla resaltada en el PDF. Con doble clic puedes corregir una "
    "cifra o la cuenta estándar; las pruebas se recalculan al instante.<br>"
    "<b>4.</b> Exporta a Excel: un libro nuevo o tu Excel maestro acumulativo.<br><br>"
    "<b>Series por empresa</b><br>"
    "El Excel incluye, por cada empresa, una hoja <b>Trimestral</b> y otra <b>Anual</b> con una fila "
    "por informe y una columna por partida (resultados, situación financiera y flujo de efectivo), en "
    "USD millones. El cuarto trimestre se calcula restando al año los nueve meses. Cada encabezado "
    "lleva un comentario con el nombre en español. La hoja <b>Indicadores</b> trae márgenes, liquidez "
    "y endeudamiento con fórmulas, y <b>Diccionario</b> explica cada columna.<br><br>"
    "<b>Reporte resumen</b><br>"
    "Genera un Excel aparte solo con los informes y las partidas que elijas: una fila por informe y una "
    "columna por partida, con la fecha de cierre, la fecha de presentación ante la SEC, el precio de "
    "cierre de la acción en ambas fechas y un gráfico por partida. Puedes guardar tu selección de "
    "partidas para repetirla con otra empresa.<br><br>"
    "<b>Análisis financiero</b><br>"
    "Genera un Excel aparte con los informes anuales (10-K) cargados: una hoja de gráficos fácil de "
    "entender, ratios, DuPont, análisis vertical y horizontal, WACC, ROIC y EVA. Todo son fórmulas,"
    " y los supuestos del WACC se pueden cambiar: "
    "también si usa la beta de la industria (Damodaran) o la de la empresa.<br><br>"
    "<b>Verificaciones</b><br>"
    "• Internas: cada total es la suma de sus partidas, Activo = Pasivo + Patrimonio, el flujo de "
    "efectivo cuadra con el efectivo inicial y final, y la utilidad neta coincide entre estados.<br>"
    "• SEC: cada cifra se busca en los datos oficiales (XBRL) que la empresa presentó a la SEC. "
    "En la columna SEC: ✔ confirmada, ◐ confirmada en parte, · sin dato comparable, ✖ diferencia."
)


def clave_doc(doc: Documento) -> str:
    """Identidad de un documento en la lista: la ruta del PDF o la dirección del informe en la SEC."""
    return doc.ruta if doc.ruta.startswith("http") else os.path.abspath(doc.ruta)


def _chip(texto: str, color: str) -> str:
    return f"<span style='color:{color}; font-weight:600'>{texto}</span>"


class Ventana(QMainWindow):
    """Cada elemento de `docs` corresponde a la fila de la misma posición en `lista`."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{NOMBRE_APP} — Estados financieros de informes 10-K y 10-Q")
        self.setWindowIcon(icono_app())
        self.resize(1480, 900)
        self.setAcceptDrops(True)
        self.docs: list[Documento] = []
        self.hilos = []                  # tareas en curso: un QThread no debe destruirse antes de terminar
        self.pendientes = 0              # documentos que aún se están procesando
        self._rearmando = False          # True mientras se rehacen las pestañas: se ignoran sus señales
        self._poner_barra()
        centro = QSplitter(Qt.Horizontal)
        centro.setChildrenCollapsible(False)
        centro.setHandleWidth(8)
        for panel in (self._panel_lista(), self._panel_documento(), self._panel_vista()):
            centro.addWidget(panel)
        centro.setSizes([250, 760, 470])
        self.setCentralWidget(centro)
        self.statusBar().showMessage(f"{NOMBRE_APP} {__version__} · Listo")
        self._actualizar_acciones()

    # ---------------------------------------------------------------- interfaz
    def _poner_barra(self):
        barra = QToolBar()
        barra.setMovable(False)
        barra.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(barra)

        def accion(texto, funcion, destacada=False):
            a = QAction(texto, self, triggered=funcion)
            barra.addAction(a)
            if destacada:
                barra.widgetForAction(a).setObjectName("principal")
            return a

        accion("＋ Agregar PDF", self.elegir_pdf, True)
        accion("Buscar en la SEC", self.buscar_sec, True)
        self.ac_quitar = accion("Quitar", self.quitar)
        self.ac_reverificar = accion("Verificar de nuevo", self.reverificar)
        separador = QWidget()
        separador.setSizePolicy(separador.sizePolicy().horizontalPolicy().Expanding,
                                separador.sizePolicy().verticalPolicy())
        barra.addWidget(separador)
        accion("Configuración", self.configurar)
        accion("Ayuda", self.ayuda)
        self.ac_resumen = accion("Reporte resumen", self.reporte_resumen)
        self.ac_resumen.setToolTip("Excel con la evolución de las partidas que elijas, en los informes que elijas")
        self.ac_analisis = accion("Análisis financiero", self.analisis_financiero)
        self.ac_analisis.setToolTip("Excel con gráficos, ratios, DuPont, análisis vertical y horizontal, WACC, ROIC "
                                    "y EVA.\n"
                                    "Necesita al menos un informe anual (10-K)")
        self.ac_exportar = accion("Exportar a Excel", self.exportar, True)

    def _panel_lista(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(12, 12, 4, 12)
        v.addWidget(etiqueta("Documentos", "titulo"))
        self.lista = QListWidget()
        self.lista.currentRowChanged.connect(lambda _: self.mostrar_documento())
        v.addWidget(self.lista, 1)
        v.addWidget(etiqueta("Arrastra los PDF a la ventana, usa «Agregar PDF» o descarga los informes con "
                             "«Buscar en la SEC».", "sub"))
        return panel

    def _panel_documento(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(4, 12, 4, 12)
        self.tarjeta = QFrame()
        self.tarjeta.setObjectName("tarjeta")
        vt = QVBoxLayout(self.tarjeta)
        vt.setContentsMargins(14, 10, 14, 10)
        self.l_titulo = etiqueta("", "titulo")
        self.l_resumen = QLabel("")
        self.l_resumen.setTextFormat(Qt.RichText)
        self.l_resumen.setWordWrap(True)
        self.l_avisos = etiqueta("", "sub")
        for w in (self.l_titulo, self.l_resumen, self.l_avisos):
            vt.addWidget(w)
        v.addWidget(self.tarjeta)
        self.pestanas = QTabWidget()
        self.pestanas.currentChanged.connect(self._cambio_pestana)
        v.addWidget(self.pestanas, 1)
        self.vacio = etiqueta("Arrastra aquí tus informes 10-K o 10-Q en PDF,\n"
                              "o pulsa «Buscar en la SEC» para descargarlos por ticker o nombre\n\n"
                              "El programa extrae el estado de resultados, el de situación financiera,\n"
                              "el de flujos de efectivo y el de resultados integrales,\n"
                              "verifica que las cifras cuadren y las exporta a Excel.", "vacio")
        self.vacio.setAlignment(Qt.AlignCenter)
        v.addWidget(self.vacio, 1)
        return panel

    def _panel_vista(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(4, 12, 12, 12)
        self.l_pagina = etiqueta("Página del PDF", "titulo")
        v.addWidget(self.l_pagina)
        self.vista = VistaPDF()
        v.addWidget(self.vista, 1)
        v.addWidget(etiqueta("Selecciona una fila para verla resaltada en el PDF (si el informe viene de un PDF). "
                             "Doble clic en una cifra para corregirla.", "sub"))
        return panel

    def _actualizar_acciones(self):
        hay, con_datos = bool(self.docs), any(d.estados for d in self.docs)
        self.tarjeta.setVisible(hay)
        self.pestanas.setVisible(hay)
        self.vacio.setVisible(not hay)
        self.ac_quitar.setEnabled(hay)
        self.ac_reverificar.setEnabled(hay)
        self.ac_exportar.setEnabled(con_datos)
        self.ac_resumen.setEnabled(con_datos)
        self.ac_analisis.setEnabled(any(d.estados and d.formulario == "10-K" for d in self.docs))

    # ---------------------------------------------------------------- arrastrar y soltar
    @staticmethod
    def _pdf_de(evento) -> list:
        return [u.toLocalFile() for u in evento.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")]

    def dragEnterEvent(self, e):
        if self._pdf_de(e):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.agregar(self._pdf_de(e))

    # ---------------------------------------------------------------- carga
    def elegir_pdf(self):
        s = ajustes()
        rutas, _ = QFileDialog.getOpenFileNames(self, "Elegir informes 10-K / 10-Q",
                                                s.value("carpeta_pdf", os.path.expanduser("~"), type=str),
                                                "Documentos PDF (*.pdf)")
        if rutas:
            s.setValue("carpeta_pdf", os.path.dirname(rutas[0]))
            self.agregar(rutas)

    def buscar_sec(self):
        if not correo():
            QMessageBox.information(self, "Buscar en la SEC",
                                    "Para consultar la SEC hace falta el correo de contacto.\n"
                                    "Escríbelo en Configuración y vuelve a intentarlo.")
            if not DialogoConfig(self).exec() or not correo():
                return
        dlg = DialogoSEC(self)
        if dlg.exec() and dlg.seleccion:
            self.agregar_informes(dlg.seleccion, dlg.carpeta_copia)

    def agregar(self, rutas: list):
        """Lee los PDF que no estén ya en la lista."""
        cargados = {clave_doc(d) for d in self.docs}
        rutas = [r for r in rutas if os.path.abspath(r) not in cargados]
        self._procesar([Documento(ruta=r, archivo=os.path.basename(r)) for r in rutas], rutas=rutas)

    def agregar_informes(self, seleccion: list, carpeta_copia: str = ""):
        """Descarga de la SEC los informes que no estén ya en la lista."""
        cargados = {clave_doc(d) for d in self.docs}
        informes = [i for i in seleccion if i.url not in cargados]
        if not informes:
            self.statusBar().showMessage("Esos informes ya estaban cargados.")
            return
        self._procesar([Documento(ruta=i.url, archivo=i.identificador, origen="SEC") for i in informes],
                       informes=informes, carpeta_copia=carpeta_copia)

    def _procesar(self, provisionales: list, **trabajo):
        """Añade a la lista documentos provisionales y lanza el trabajo que los completará."""
        if not provisionales:
            return
        for doc in provisionales:
            doc.en_proceso = True
            self.docs.append(doc)
            self.lista.addItem(QListWidgetItem())
            self._pintar_item(len(self.docs) - 1)
        self._actualizar_acciones()
        self._lanzar(Procesador(usar_sec(), correo(), **trabajo))
        if self.lista.currentRow() < 0:
            self.lista.setCurrentRow(0)

    def _lanzar(self, hilo: Procesador):
        self.pendientes += hilo.total
        hilo.avance.connect(self.statusBar().showMessage)
        hilo.listo.connect(self._documento_listo)
        self._iniciar(hilo)

    def _iniciar(self, hilo):
        hilo.finished.connect(lambda: self.hilos.remove(hilo))
        self.hilos.append(hilo)
        hilo.start()

    def _documento_listo(self, doc: Documento):
        self.pendientes -= 1
        doc.en_proceso = False
        i = next((i for i, d in enumerate(self.docs) if clave_doc(d) == clave_doc(doc)), None)
        if i is not None:                # pudo quitarse de la lista mientras se verificaba
            self.docs[i] = doc
            repetido = any(d.estados and d.identificador == doc.identificador for d in self.docs if d is not doc)
            if doc.estados and repetido and AVISO_REPETIDO not in doc.avisos:
                doc.avisos.append(AVISO_REPETIDO)
            self._pintar_item(i)
            if self.lista.currentRow() == i:
                self.mostrar_documento()
        if not self.pendientes:
            con_error = sum(1 for d in self.docs if d.semaforo() == "error")
            self.statusBar().showMessage(f"Proceso terminado: {len(self.docs)} documento(s)"
                                         + (f", {con_error} con errores" if con_error else "") + ".")
        self._actualizar_acciones()

    def _pintar_item(self, i: int):
        """Texto y semáforo de un documento en la lista."""
        doc, item = self.docs[i], self.lista.item(i)
        estado = "proceso" if doc.en_proceso else doc.semaforo()
        if doc.en_proceso:
            texto = f"{doc.archivo}\n{TEXTO_SEMAFORO[estado]}"
        elif doc.error:
            texto = f"{doc.archivo}\nNo se pudo procesar"
        else:
            fiscal = f" · AF {doc.anio_fiscal} {doc.periodo_fiscal}" if doc.anio_fiscal else ""
            texto = (f"{doc.empresa} · {doc.formulario}{fiscal}\n"
                     f"Cierre {self._cierre(doc)} · {TEXTO_SEMAFORO[estado]}")
        item.setText(texto)
        item.setIcon(punto_de_color(COLORES[estado]))
        item.setToolTip(doc.ruta)

    @staticmethod
    def _cierre(doc: Documento) -> str:
        return doc.fin_periodo.strftime("%d/%m/%Y") if doc.fin_periodo else "sin fecha"

    # ---------------------------------------------------------------- documento seleccionado
    def doc_actual(self) -> Documento | None:
        i = self.lista.currentRow()
        return self.docs[i] if 0 <= i < len(self.docs) else None

    def mostrar_documento(self):
        """Muestra en las pestañas el documento seleccionado, conservando la pestaña abierta."""
        doc = self.doc_actual()
        pestana = self.pestanas.currentIndex()
        self._rearmando = True
        self.pestanas.clear()
        self.vista.limpiar()
        self.l_pagina.setText("Página del PDF")
        if doc is not None:
            self._pintar_resumen(doc)
            for est in doc.estados:
                tabla = TablaEstado(doc, est)
                tabla.corregida.connect(self._documento_corregido)
                tabla.currentCellChanged.connect(lambda fila, *_, t=tabla: self._fila_seleccionada(t, fila))
                self.pestanas.addTab(tabla, NOMBRES_CORTOS.get(est.tipo, est.nombre))
            if doc.pruebas:
                self.pestanas.addTab(TablaPruebas(doc), self._titulo_pruebas(doc))
            if 0 <= pestana < self.pestanas.count():
                self.pestanas.setCurrentIndex(pestana)
        self._rearmando = False
        self._cambio_pestana(self.pestanas.currentIndex())

    @staticmethod
    def _titulo_pruebas(doc: Documento) -> str:
        ok, rev, err = doc.resumen_pruebas()
        return f"Verificación ({ok} ✔" + (f" · {rev} ⚠" if rev else "") + (f" · {err} ✖" if err else "") + ")"

    def _pintar_resumen(self, doc: Documento):
        """Tarjeta superior: título, resultado de las verificaciones y avisos."""
        if doc.en_proceso or doc.error:
            self.l_titulo.setText(doc.archivo)
            self.l_resumen.setText("Procesando…" if doc.en_proceso else _chip(f"✖ {doc.error}", COLORES["error"]))
            self.l_avisos.setText("")
            return
        fiscal = f" · Año fiscal {doc.anio_fiscal} ({doc.periodo_fiscal})" if doc.anio_fiscal else ""
        ticker = f" ({doc.ticker})" if doc.ticker else ""
        self.l_titulo.setText(f"{doc.empresa}{ticker} · {doc.formulario} · Período cerrado el "
                              f"{self._cierre(doc)}{fiscal}")
        self.l_resumen.setText(" &nbsp;·&nbsp; ".join(self._resultados(doc)))
        avisos = doc.avisos + [f"{e.nombre}: {a}" for e in doc.estados for a in e.avisos]
        if doc.no_incluidos:
            avisos.append("No incluido en esta versión: " + ", ".join(doc.no_incluidos) + ".")
        self.l_avisos.setText("  ".join(avisos))
        self.l_avisos.setVisible(bool(avisos))

    @staticmethod
    def _resultados(doc: Documento) -> list:
        ok, rev, err = doc.resumen_pruebas()
        confirmadas, diferencias, _, total = doc.resumen_sec()
        chips = [_chip("Descargado de la SEC", AZUL)] if doc.origen == "SEC" else []
        chips.append(_chip(f"✔ {ok} pruebas correctas", COLORES["ok"]))
        if rev:
            chips.append(_chip(f"⚠ {rev} por revisar", COLORES["revisar"]))
        if err:
            chips.append(_chip(f"✖ {err} con error", COLORES["error"]))
        if doc.fuente_sec and total:
            texto = f"SEC: {confirmadas} de {total} cifras confirmadas ({confirmadas / total:.0%})"
            chips.append(_chip(texto + (f", {diferencias} con diferencia" if diferencias else ""),
                               COLORES["error" if diferencias else "ok"]))
        else:
            chips.append(_chip("SEC: sin consultar", COLORES["proceso"]))
        return chips

    def _documento_corregido(self):
        """El usuario cambió una cifra: se rehacen las pruebas y todo lo que depende de ellas."""
        doc = self.doc_actual()
        verificar_documento(doc)
        self._pintar_resumen(doc)
        self._pintar_item(self.lista.currentRow())
        self._rearmando = True
        ultima = self.pestanas.count() - 1
        if isinstance(self.pestanas.widget(ultima), TablaPruebas):
            self.pestanas.removeTab(ultima)
        self.pestanas.addTab(TablaPruebas(doc), self._titulo_pruebas(doc))
        self._rearmando = False

    # ---------------------------------------------------------------- vista previa
    def _cambio_pestana(self, i: int):
        doc = self.doc_actual()
        if self._rearmando or i < 0 or doc is None:
            return
        tabla = self.pestanas.widget(i)
        est = tabla.est if isinstance(tabla, TablaEstado) else None
        if doc.origen == "SEC" and doc.estados:
            self._mostrar_enlaces(doc, est)
        elif est is not None and tabla.currentRow() >= 0:
            self._fila_seleccionada(tabla, tabla.currentRow())
        elif est is not None and est.paginas:
            self._mostrar_pagina(doc, est.paginas[0])

    def _fila_seleccionada(self, tabla: TablaEstado, i: int):
        if 0 <= i < len(tabla.est.filas) and tabla.doc.origen != "SEC":
            fila = tabla.est.filas[i]
            self._mostrar_pagina(tabla.doc, fila.pagina, fila.caja)

    def _mostrar_pagina(self, doc: Documento, pagina: int, caja=None):
        self.vista.mostrar(doc.ruta, pagina, caja)
        self.l_pagina.setText(f"Página {pagina + 1} del PDF")

    def _mostrar_enlaces(self, doc: Documento, est: EstadoFinanciero | None):
        """Los informes descargados de la SEC no tienen página de PDF: se ofrecen enlaces para contrastar."""
        enlaces = [(est.url if est else "", "Ver este estado en sec.gov"),
                   (doc.url_sec, "Abrir el informe completo en sec.gov"),
                   (QUrl.fromLocalFile(doc.copia_local).toString() if doc.copia_local else "",
                    "Abrir la copia guardada en tu equipo")]
        self.l_pagina.setText("Informe en la SEC")
        self.vista.mensaje(
            "<div style='color:#1F2430; font-size:13px; padding:14px'>"
            "<p><b>Datos descargados directamente de la SEC</b></p>"
            "<p style='color:#5B6070'>Estas cifras vienen de los datos estructurados (XBRL) que la empresa "
            "presentó, por eso no hay una página de PDF que resaltar. Para contrastar con el informe:</p>"
            "<p>" + "<br><br>".join(f"<a href='{url}'>{texto}</a>" for url, texto in enlaces if url) + "</p></div>")

    # ---------------------------------------------------------------- acciones
    def quitar(self):
        i = self.lista.currentRow()
        if i < 0:
            return
        if self.docs[i].en_proceso:
            QMessageBox.information(self, "Quitar", "Espera a que termine de procesarse.")
            return
        # sin señales: Qt avisa del cambio de fila antes de quitar el elemento, cuando los índices aún no coinciden
        self.lista.blockSignals(True)
        self.lista.takeItem(i)
        self.lista.blockSignals(False)
        self.docs.pop(i)
        self.mostrar_documento()
        self._actualizar_acciones()

    def reverificar(self):
        docs = [d for d in self.docs if d.estados and not d.en_proceso]
        if docs and usar_sec():
            self._lanzar(Procesador(True, correo(), documentos=docs))
        elif docs:
            for d in docs:
                verificar_documento(d)
                self._pintar_item(self.docs.index(d))
            self.mostrar_documento()
            self.statusBar().showMessage("Verificación interna repetida (la consulta a la SEC está desactivada).")

    def configurar(self):
        if DialogoConfig(self).exec() and self.docs:
            r = QMessageBox.question(self, "Configuración",
                                     "¿Verificar de nuevo los documentos cargados con la nueva configuración?")
            if r == QMessageBox.Yes:
                self.reverificar()

    def _docs_para_exportar(self, titulo: str) -> list:
        """Documentos con datos, o ninguno si aún se están procesando o el usuario prefiere revisarlos."""
        if self.pendientes:
            QMessageBox.information(self, titulo, "Espera a que termine el proceso de los documentos.")
            return []
        docs = [d for d in self.docs if d.estados]
        malos = [d.archivo for d in docs if d.semaforo() == "error"]
        if malos:
            r = QMessageBox.question(
                self, "Hay verificaciones con error",
                "Estos documentos tienen pruebas con error:\n\n• " + "\n• ".join(malos) +
                "\n\nConviene revisarlos en la pestaña Verificación antes de exportar.\n¿Exportar de todos modos?")
            if r != QMessageBox.Yes:
                return []
        return docs

    @staticmethod
    def _carpeta_sugerida(docs: list) -> str:
        """La de los PDF cargados o, si todo viene de la SEC, la última que se usó."""
        return next((os.path.dirname(d.ruta) for d in docs if d.origen != "SEC"),
                    ajustes().value("carpeta_pdf", os.path.expanduser("~/Documents"), type=str))

    def exportar(self):
        docs = self._docs_para_exportar("Exportar")
        if not docs:
            return
        dlg = DialogoExportar(self, len(docs), self._carpeta_sugerida(docs))
        if dlg.exec():
            self._generar_excel(lambda: (excel.exportar(docs, dlg.ruta, maestro=dlg.maestro), []),
                                dlg.chk_abrir.isChecked())

    def reporte_resumen(self):
        docs = self._docs_para_exportar("Reporte resumen")
        if not docs:
            return
        dlg = DialogoResumen(self, docs, self._carpeta_sugerida(docs))
        if not dlg.exec():
            return
        opciones = {"elegidos": dlg.informes_elegidos(), "claves": dlg.claves_elegidas(), "modo": dlg.modo,
                    "con_precios": dlg.chk_precios.isChecked(), "con_graficos": dlg.chk_graficos.isChecked(),
                    "correo": correo()}
        self._generar_excel(lambda: resumen.exportar(docs, dlg.ruta, **opciones), dlg.chk_abrir.isChecked())

    def analisis_financiero(self):
        docs = self._docs_para_exportar("Análisis financiero")
        if not docs:
            return
        dlg = DialogoAnalisis(self, docs, self._carpeta_sugerida(docs))
        if dlg.exec():
            con_mercado, contacto = dlg.chk_mercado.isChecked(), correo()
            self._generar_excel(lambda: hojas_analisis.exportar(docs, dlg.ruta, con_mercado, contacto),
                                dlg.chk_abrir.isChecked())

    def _generar_excel(self, funcion, abrir: bool):
        """Genera un Excel en segundo plano.  `funcion` devuelve (ruta, avisos)."""
        def listo(resultado):
            ruta, avisos = resultado
            self._actualizar_acciones()
            self.statusBar().showMessage(f"Excel guardado en {ruta}")
            if avisos:
                QMessageBox.warning(self, "Excel generado con avisos", "\n\n".join(avisos))
            if abrir:
                QDesktopServices.openUrl(QUrl.fromLocalFile(ruta))
            elif not avisos:
                QMessageBox.information(self, "Excel generado", f"Excel guardado en:\n{ruta}")

        def fallo(error):
            self._actualizar_acciones()
            self.statusBar().clearMessage()
            mensaje = str(error)
            if isinstance(error, PermissionError):
                mensaje = ("El archivo está abierto en Excel o no hay permiso de escritura.\n"
                           "Ciérralo e inténtalo de nuevo.")
            QMessageBox.critical(self, "No se pudo generar el Excel", mensaje)

        tarea = Tarea(funcion)
        tarea.hecho.connect(listo)
        tarea.fallo.connect(fallo)
        self.ac_exportar.setEnabled(False)
        self.ac_resumen.setEnabled(False)
        self.ac_analisis.setEnabled(False)
        self.statusBar().showMessage("Generando el Excel…")
        self._iniciar(tarea)

    def ayuda(self):
        QMessageBox.information(self, "Ayuda", f"<b>{NOMBRE_APP} {__version__}</b><br><br>{AYUDA}")

    def closeEvent(self, e):
        for hilo in self.hilos:
            hilo.requestInterruption()       # deja de procesar los documentos que faltan
        for hilo in list(self.hilos):
            hilo.wait(ESPERA_AL_CERRAR)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(NOMBRE_APP)
    app.setApplicationDisplayName(NOMBRE_APP)
    app.setWindowIcon(icono_app())
    aplicar_tema(app)
    ventana = Ventana()
    ventana.show()
    ventana.agregar([a for a in sys.argv[1:] if a.lower().endswith(".pdf") and os.path.exists(a)])
    sys.exit(app.exec())
