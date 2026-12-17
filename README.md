# Extractor EEFF

Programa local que lee informes **10-K** y **10-Q** en PDF, extrae los estados
financieros, verifica que las cifras sean correctas y las exporta a Excel en
formato de contabilidad.

También genera un **análisis financiero** en Excel: ratios, DuPont, análisis
vertical y horizontal, WACC, ROIC y EVA, todo con fórmulas.

El programa no usa inteligencia artificial ni servicios de pago. Los PDF no
salen de tu equipo. Por internet solo viajan las consultas a la SEC (con el
correo de contacto que ella exige) y, si pides datos de mercado, el ticker de
la empresa a Yahoo Finance.

Hay dos formas de cargar un informe:

- **Desde un PDF** que ya tengas (arrastrándolo o con *Agregar PDF*).
- **Directamente desde la SEC** (*Buscar en la SEC*): escribes el ticker o el
  nombre de la empresa, eliges uno o varios años fiscales y el programa
  descarga los estados financieros sin necesidad de PDF.

## Qué extrae

| Estado | Abreviatura en las hojas |
|---|---|
| Estado de resultados | ER |
| Estado de resultados integrales | ERI |
| Estado de situación financiera | ESF |
| Estado de flujos de efectivo | EFE |

El estado de cambios en el patrimonio y las tablas de las notas no se extraen
en esta versión (el programa avisa cuando los encuentra).

## Cómo abrirlo

**Windows:** descarga `Extractor-EEFF-Windows.exe` de la
[última versión publicada](https://github.com/Gustavoaccount/analisis-eeff/releases/latest)
y ábrelo; no hace falta instalar nada más. El archivo no lleva firma digital,
así que Windows puede mostrar un aviso de «editor desconocido» la primera vez.

**Mac:** la aplicación se genera en tu equipo. Instala Python 3.10 o posterior
desde <https://www.python.org/downloads/>, descarga el código (botón *Code* →
*Download ZIP*) y haz doble clic en `construir_mac.command`. El programa queda
en `dist/Extractor EEFF.app` y puedes arrastrarlo a Aplicaciones.

En Windows también puedes generarlo tú mismo con `construir_windows.bat`.

## Cómo usarlo

1. Carga los informes de una de estas dos formas:
   - arrastra los PDF a la ventana o usa **Agregar PDF**;
   - pulsa **Buscar en la SEC** (ver la sección siguiente).
2. Mira el semáforo de cada documento:
   - verde: todas las pruebas son correctas;
   - ámbar: hay algo por revisar;
   - rojo: alguna cifra no cuadra.
3. Selecciona una fila para verla resaltada en la página del PDF. Con doble
   clic puedes corregir una cifra o la cuenta estándar; las pruebas se
   recalculan al instante.
4. **Exportar a Excel** ofrece dos modos:
   - *Excel nuevo*: un libro solo con los documentos cargados.
   - *Excel maestro*: agrega los informes a un libro acumulativo, sin duplicar
     datos, y guarda antes una copia «(respaldo)».

El programa toma la empresa, el tipo de informe y el período del contenido del
PDF, no del nombre del archivo.

## Buscar en la SEC

1. Escribe el ticker (`AAPL`) o parte del nombre (`coca cola`) y pulsa
   **Buscar**. Si varias empresas coinciden, elige la correcta en la lista.
2. Marca uno o varios **años fiscales**. Cada año selecciona su 10-K y sus
   tres 10-Q; con las casillas *10-K* y *10-Q* limitas el tipo, y en la tabla
   puedes marcar o desmarcar informes sueltos.
3. Decide en cada descarga si quieres **guardar una copia del informe
   original** (archivo `.htm`, que se abre en el navegador y desde ahí se puede
   imprimir a PDF) y en qué carpeta.
4. Pulsa **Descargar**. Los informes aparecen en la lista como cualquier otro.

Detalles a tener en cuenta:

- El año fiscal usa el nombre que le da la propia empresa en sus informes
  anuales. Por ejemplo, el año fiscal 2025 de Apple cierra en septiembre de
  2025 y el de Walmart en enero de 2025.
- Cada informe trimestral se asigna al año fiscal por sus fechas: pertenece al
  año del 10-K que lo cierra. No se usa la etiqueta de año que la empresa pone
  en cada trimestral, porque a veces está equivocada (NVIDIA rotuló como 2020
  dos trimestres de su año fiscal 2021). Si pasas el ratón por un informe
  corregido, la tabla muestra cómo lo había rotulado la empresa.
- Hace falta internet y el correo de contacto en *Configuración*.
- Solo aparecen informes con datos estructurados (XBRL), que existen desde
  2009–2011 según la empresa. Las empresas extranjeras que presentan 20-F o
  40-F no están cubiertas.
- Las cifras son las de los datos estructurados de la SEC. Los desgloses por
  producto o segmento aparecen al final de cada estado, bajo el nombre del
  desglose, y no arriba como en el informe impreso.
- Los datos estructurados no siempre coinciden con el informe impreso. Por
  eso el programa descarga también el informe original y deja cada estado
  como aparece impreso:
  - **Signos**: un pago puede venir como 1,118 aunque el informe muestre
    (1,118). Se aplica el signo del informe.
  - **Cifras que el estado no muestra**: a veces la SEC coloca en el estado
    un dato que proviene de una nota y que el informe muestra con un guion.
    Se deja en cero.
  - **Líneas omitidas**: a veces falta en los datos una línea que sí está en
    el estado impreso. Se añade con las cifras del informe.

  Los dos últimos ajustes solo se conservan si con ellos cuadran sumas que
  antes no cuadraban. Todos quedan anotados en la pestaña Verificación y en
  la columna Nota de la Base de datos.
- Si aun así una suma no cuadra, el documento queda en ámbar y se indica qué
  fila habría que cambiar; se corrige con doble clic.
- Con el 10-K y los tres 10-Q de un año, la hoja Base de datos incluye los
  cuatro trimestres aislados (los que faltan se calculan por resta).

## Verificaciones

**Internas (sin internet)**

- Cada total es la suma de sus partidas. Las líneas «Less: …» se restan
  (por ejemplo, la parte que corresponde a participaciones no controladoras).
- Total activo = Total pasivo y patrimonio.
- Utilidad bruta, operativa y neta se derivan de las líneas anteriores.
- Efectivo inicial + variación neta = efectivo final, y la variación es la
  suma de operación, inversión y financiamiento.
- Estas igualdades admiten las líneas que algunas empresas intercalan
  (operaciones discontinuadas, efectivo reclasificado a activos mantenidos
  para la venta) y el impuesto presentado en negativo; la prueba indica qué
  líneas incluyó.
- En sumas largas se admite la diferencia de redondeo de las partidas (hasta
  3 unidades) y se anota.
- La utilidad neta coincide entre el estado de resultados, el de flujos de
  efectivo y el de resultados integrales.

En los informes descargados de la SEC, cada cifra leída se comprueba además
contra el archivo de datos del propio informe, lo que confirma que la lectura
(escala, signo y período) es correcta.

**Contra la SEC (con internet)**

Cada cifra se busca, para el mismo período, en los datos oficiales (XBRL) que
la empresa presentó a la SEC. Funciona cuando el PDF se imprimió desde la
página de la SEC, porque el pie de página trae la dirección del informe.

- Sin correo en *Configuración*: usa la consulta pública, que confirma totales
  y cuentas principales pero no los desgloses por producto o segmento.
- Con correo: descarga el archivo de datos completo del informe. La SEC exige
  ese correo de contacto para identificar a los programas; solo se envía a
  sec.gov.

## El Excel

| Hoja | Contenido |
|---|---|
| Documentos | Un renglón por informe, con su semáforo y un enlace a sus hojas. |
| Base de datos | Una fila por dato, como tabla de Excel (`BaseDatos`). |
| Verificación | El detalle de cada prueba. |
| `INTC Trimestral` | Serie de tiempo: una fila por trimestre y una columna por partida. |
| `INTC Anual` | La misma serie con una fila por año fiscal (10-K). |
| `INTC Indicadores` | Márgenes, liquidez, endeudamiento y variaciones, con fórmulas. |
| Diccionario | Qué es cada columna de las series. |
| `AAPL 10-K 2026-09-26 ER`, … | Cada estado tal como se presenta en el informe. |

### Series de tiempo por empresa

Sirven para analizar la evolución de cada partida. Las tres primeras columnas
son la fecha de cierre, el informe (`10-K 2025`, `10-Q 2025`) y el año
fiscal; después va una columna por cada partida del estado de resultados,
del estado de situación financiera y del flujo de efectivo.

- **Encabezados en inglés**, tal como salen en el informe. Cada uno lleva un
  comentario con su nombre en español (pasa el ratón por la esquina roja).
  Si un nombre se repite en dos estados, Excel exige distinguirlo y se le
  añade el estado: `Net income (Cash flow)`.
- **Una sola unidad**: USD millones, aunque el informe venga en miles o en
  dólares. La utilidad por acción queda en USD y las acciones en millones.
- **Una columna por partida** aunque cambie de nombre entre informes
  (`Net income` y `Net income (loss)`).
- **Vacío no es cero**: la celda queda vacía si el informe no presenta la
  partida; cero solo cuando muestra un guion.
- **Trimestre aislado**: en la hoja Trimestral, resultados y flujos muestran
  solo el trimestre. Lo que el informe da acumulado se obtiene por resta y
  se escribe en cursiva; el cuarto trimestre es el año menos los nueve
  meses. La columna *Cifras calculadas* indica qué se calculó en cada fila.
  La utilidad por acción y el número de acciones no se pueden restar: en el
  cuarto trimestre quedan vacíos.
- **Solo cifras del propio informe**: no se rellenan períodos con los
  comparativos de otros informes. Si un informe posterior cambió una cifra
  (reexpresión), la celda conserva la original y lleva un comentario con la
  nueva.
- **Verificación**: cada fila muestra el semáforo de su informe.

Para calcular un trimestre hace falta el informe anterior del mismo año: sin
el 10-Q del tercer trimestre no se puede obtener el cuarto, y la fila lo
indica.

La hoja **Indicadores** contiene fórmulas que leen las series; puedes verlas,
cambiarlas o añadir las tuyas. El **Diccionario** lista cada columna con su
estado, nombre en español, etiqueta oficial y unidad.

El nombre en español proviene de la cuenta estándar o de un glosario de
referencia (`extractor/estandar.py`, sección *glosario*). Las partidas muy
propias de una empresa pueden no tener traducción.

### Reporte resumen

El botón **Reporte resumen** genera un Excel aparte, solo con los informes y
las partidas que elijas, para ver su evolución y cruzarla con datos de
mercado.

1. Marca los **informes** (botones *Todos*, *Solo 10-K*, *Solo 10-Q*).
2. Marca las **partidas**. Puedes buscarlas en inglés o en español y marcar un
   estado completo. *Guardar selección* recuerda tus partidas con un nombre
   para repetirlas con otra empresa o al agregar un trimestre.
3. Elige cómo quieres los resultados y flujos de los 10-Q: el acumulado del
   año fiscal (3, 6 y 9 meses) o solo el trimestre cuando el informe lo
   presenta. El flujo de efectivo casi siempre viene acumulado.

Cada empresa tiene su hoja `Resumen`, con una fila por informe, del más
antiguo al más reciente:

- **Fecha de cierre**, **Informe** (10-K o 10-Q), **Año fiscal** y
  **Trimestre**.
- **Fecha de presentación**: el día en que el informe llegó a la SEC, es
  decir, cuando el mercado conoció las cifras.
- **Meses de resultados** y **Meses de flujo de efectivo**: cuántos meses
  cubre la cifra de cada fila. Cada cifra figura tal como la presenta su
  informe; no se calcula nada.
- Las partidas elegidas, con el encabezado en inglés y el nombre en español
  como comentario, en USD millones.
- **Precio de cierre de la acción** en la fecha de cierre y en la de
  presentación (opcional).

La hoja `Gráficos` trae un gráfico de evolución por partida y `Notas` explica
cada columna y lista los informes con su verificación y su enlace en la SEC.

Sobre el precio de la acción:

- Proviene de Yahoo Finance, que no es una fuente oficial ni garantizada. Si
  no responde, el reporte se genera igual con esas columnas vacías y un aviso.
  Contrasta las cifras que vayas a publicar.
- Es el cierre ajustado por divisiones de acciones (splits), no por
  dividendos.
- Si en la fecha no hubo mercado, se usa el último día hábil anterior y la
  celda lo indica en un comentario.

### Análisis financiero

El botón **Análisis financiero** genera un Excel aparte con los informes
anuales (10-K) cargados. Cada empresa tiene estas hojas, con un año fiscal por
columna:

| Hoja | Contenido |
|---|---|
| `Gráficos` | El resultado en una página, para quien no sabe de finanzas |
| `Estados` | Las cifras de los 10-K, en USD millones |
| `Datos` | Las partidas clave (ventas, EBIT, deuda…) y de dónde sale cada una |
| `Ratios` | Liquidez, solvencia, rentabilidad, actividad y caja |
| `DuPont` | El ROE en 3 y en 5 factores, y qué factor explica su cambio |
| `Vertical` | Cada partida como porcentaje de los ingresos o del activo |
| `Horizontal` | Variación anual de cada partida y crecimiento compuesto |
| `WACC` | Costo de capital, con supuestos editables |
| `EVA` | NOPAT, capital invertido, ROIC y valor económico agregado |
| `Betas 2021`… | Las tablas de betas por industria de Damodaran, tal como las publica: una hoja por cada año usado, para todas las empresas |
| `Explanations & FAQ` | Su explicación de cada variable (en inglés), la del año más reciente |

Solo están escritos los números de `Estados` y los supuestos (en azul). Lo
demás son fórmulas: puedes seguir cualquier resultado hasta el informe, y si
cambias un supuesto todo se recalcula.

**Hoja `Gráficos`.** Cinco respuestas con semáforo (si crece, si gana, si puede
pagar, si su deuda es manejable y si crea valor) y seis gráficos, cada uno con
una pregunta y su conclusión. Las frases, los colores y los gráficos salen de
fórmulas. Debajo de la página están los datos que usan y los criterios del
semáforo, que se pueden cambiar:

| Respuesta | Verde | Amarillo | Rojo |
|---|---|---|---|
| Ventas por año | crecen 2% o más | entre −2% y 2% | caen más de 2% |
| Ganancia por cada $100 vendidos | $5 o más | de $0 a $5 | pérdida |
| Disponible por cada $1 que vence en el año | $1.20 o más | de $0.80 a $1.20 | menos de $0.80 |
| Deuda menos efectivo, en años de EBITDA | hasta 3 | hasta 5 | más de 5 |
| Rendimiento menos costo, por cada $100 | $1 o más | de −$1 a $1 | menos de −$1 |

En bancos y aseguradoras solo aparecen los gráficos que tienen sentido.

Cómo se obtiene el WACC de cada año, a su fecha de cierre:

| Supuesto | Fuente |
|---|---|
| Tasa libre de riesgo | Bono del Tesoro de EE. UU. a 10 años ([Treasury](https://home.treasury.gov)) |
| Prima de riesgo | Prima implícita del S&P 500 ([Damodaran, NYU Stern](https://pages.stern.nyu.edu/~adamodar/)) |
| Beta | La de su industria, apalancada con la deuda de la empresa; o la de la propia empresa |
| Costo de la deuda | Intereses ÷ deuda; como mínimo, la tasa libre de riesgo |
| Impuesto | Tasa legal de EE. UU.: 21% desde 2018 y 35% antes. La efectiva se muestra como referencia |
| Pesos | Capitalización bursátil y deuda en libros |

**Beta de la industria (la que se usa al generar el Excel).** Parte de la beta
desapalancada y corregida por efectivo de la tabla
[Levered and Unlevered Betas by Industry](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/Betas.html)
de Damodaran, la del último año terminado a cada cierre, y la apalanca con la
fórmula de Hamada: beta desapalancada × [1 + (1 − impuesto) × D/E], con la
deuda y la capitalización bursátil de la empresa. La industria es la que
Damodaran asigna a la empresa; se puede cambiar en una lista desplegable.

**Beta de la empresa.** 60 rendimientos mensuales frente al S&P 500, con ajuste
de Blume (se puede quitar).

Las hojas `Betas` son copias de los archivos de Damodaran, con su formato y sus
fórmulas, y el WACC lee directamente de ellas. Arriba, en amarillo, él deja
elegir si desapalanca con la tasa marginal o con la efectiva: al cambiarlo se
recalculan también el WACC y el EVA de ese año. En algunas tablas (2018, 2020,
2024 y las anteriores a 2017) publicó la beta corregida como número, sin
fórmula: en esas, el cambio no llega al WACC.

En la hoja `WACC`, la fila «¿Qué beta usar?» elige entre las dos (1 = industria,
0 = empresa) y recalcula el WACC y el EVA. Al final se ven ambos WACC.

Ten en cuenta:

- La beta de una industria es un promedio: no recoge negocios distintos dentro
  de una empresa (Amazon figura como comercio minorista).
- Hay tablas comparables desde el cierre de 2013. Si falta la de un año, o la
  industria, ese año usa la beta de la empresa y el programa avisa.
- La lista de empresas e industrias pesa 8 MB. Se descarga la primera vez y se
  renueva cada 90 días.
- La deuda de Damodaran incluye arrendamientos; la de este análisis, no.
- Los ratios usan saldos al cierre, no promedios.
- La deuda no incluye arrendamientos operativos.
- Si la empresa no publica sus intereses (Apple no los separa), se usa la tasa
  libre de riesgo como costo de su deuda.
- En bancos y aseguradoras no se calculan WACC, ROIC ni EVA.
- El WACC es una estimación: cambia bastante con la beta y la prima de riesgo.
- Si una fuente de internet no responde, ese supuesto queda vacío y puedes
  escribirlo a mano.

Columnas útiles de **Base de datos**:

- **Cuenta (original)**: la etiqueta en inglés del informe.
- **Cuenta estándar**: nombre unificado en español, igual para todas las
  empresas (por ejemplo, «Ingresos totales»). Queda vacía si no hay regla.
- **Valor reportado** y **Unidad**: la cifra tal como aparece (por ejemplo, en
  USD millones).
- **Valor completo (sin escala)**: la misma cifra multiplicada por su escala,
  para comparar empresas que reportan en unidades distintas.
- **Origen**: «Extraído» (de un PDF), «Descargado de la SEC» o «Calculado». Los calculados son trimestres aislados
  obtenidos por resta (12M − 9M, 9M − 6M, 6M − 3M) cuando están cargados los
  dos informes necesarios.
- **Verificación SEC** y **Etiqueta XBRL**: resultado de la comparación y
  nombre oficial del concepto, que sirve como clave para cruzar con otras
  fuentes.
- **Nota**: avisa si un dato difiere del mismo dato en otro informe (posible
  reexpresión).

Los importes son números reales con formato de contabilidad. Un guion en el
informe se guarda como cero.

En el Excel maestro, las hojas Documentos, Base de datos, Verificación,
Diccionario y las series de cada empresa se regeneran en cada exportación:
haz tus análisis en otras hojas o en otro libro.

## Límites conocidos

- Necesita PDF con texto seleccionable. Un PDF escaneado debe pasar antes por
  un OCR.
- La lectura se apoya en la disposición habitual de los informes de la SEC. En
  empresas con formatos poco comunes puede fallar la lectura de alguna fila o
  fecha; el semáforo y la vista previa sirven para detectarlo y corregirlo.
- Las reglas de la cuenta estándar están en `extractor/estandar.py` y se pueden
  ampliar.
- El programa rotula todo en dólares estadounidenses. Si un informe está en
  otra moneda (Canadian Pacific presenta en dólares canadienses), conserva las
  cifras y lo avisa en ámbar.
- Los informes corregidos (10-K/A y 10-Q/A) se pueden leer desde un PDF, pero no
  entran en las series ni en el reporte resumen.
- Si cargas el mismo informe desde un PDF y desde la SEC, el programa lo avisa y
  al exportar usa solo el primero.

## Uso sin ventana (opcional)

```bash
.venv/bin/python probar.py "informe.pdf" --sec --detalle --excel salida.xlsx
```

```bash
.venv/bin/python probar.py --empresa AAPL --anios 2025,2024 --excel salida.xlsx
```

```bash
.venv/bin/python probar.py --empresa AAPL --anios 2025,2024 --resumen resumen.xlsx --partidas "Ingresos totales; Inventarios"
```

```bash
.venv/bin/python probar.py --empresa AAPL --anios 2025,2024,2023 --analisis analisis.xlsx
```

`python probar.py --help` muestra todas las opciones.

## Para programadores

El código está en español, como los informes que produce. Cada módulo explica
al comienzo qué hace y por qué.

```
PDF ──► pdf_extraccion ─┐
                        ├─► Documento ─► verificacion ─► sec ─► excel / resumen
SEC ──► edgar ──────────┘   (modelos)    (sumas)       (XBRL)   / hojas_analisis
        ├ paginas_r   lee las páginas de datos de la SEC
        └ impreso     ajusta los signos al informe original
```

| Módulo | Qué hace |
|---|---|
| `modelos.py` | Estructuras de datos: `Documento`, `EstadoFinanciero`, `Fila`, `Prueba` |
| `textos.py` | Números, meses y títulos en inglés |
| `pdf_extraccion.py` | Lee los estados de un PDF por la posición de cada palabra |
| `edgar.py` | Busca empresas, lista sus informes y los descarga |
| `paginas_r.py` | Convierte las páginas de datos de la SEC en estados financieros |
| `impreso.py` | Deja cada cifra con el signo del informe impreso |
| `estandar.py`, `glosario.py` | Nombres en español de las cuentas |
| `verificacion.py` | Comprueba sumas e igualdades contables |
| `sec.py` | Consulta la SEC y compara cada cifra con los datos oficiales |
| `series.py` | Reúne cada partida de todos los informes en una serie de tiempo |
| `hojas.py`, `hojas_series.py`, `excel.py`, `resumen.py` | Escriben los libros de Excel |
| `analisis.py`, `hojas_analisis.py` | Localizan las partidas clave y escriben el análisis financiero |
| `damodaran.py`, `hojas_betas.py` | Betas por industria, industria de cada empresa y sus hojas de Excel |
| `hojas_graficos.py` | La hoja `Gráficos`: semáforo, frases y gráficos |
| `copia_xls.py` | Copia hojas de un `.xls` antiguo con su formato y sus fórmulas |
| `mercado.py`, `precios.py` | Tasa libre de riesgo, prima de riesgo, precio, divisiones y beta |
| `red.py` | Consultas a sitios distintos de la SEC |
| `ui/` | La ventana (PySide6) |
| `cli.py` | El uso sin ventana |

Para preparar el entorno, pasar las pruebas y revisar el estilo:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```

```bash
.venv/bin/ruff check .
```

Las pruebas usan datos inventados y no necesitan internet. Requiere Python 3.10
o posterior.

Cada cambio que se sube a GitHub pasa estas pruebas en Windows y en Mac. Al
publicar una etiqueta de versión (`v1.4.1`), GitHub compila el ejecutable de
Windows, lo prueba y lo adjunta a esa versión.

## Fuentes y responsabilidad

Las cifras provienen de los informes que las empresas presentan a la SEC
(EDGAR). Los precios de las acciones vienen de Yahoo Finance, que no es una
fuente oficial; la prima de riesgo y las betas por industria las calcula y
publica Aswath Damodaran. Este programa no está afiliado a ninguno de ellos ni
a las empresas que menciona. Sus resultados sirven para estudiar y analizar; no
son una recomendación de inversión. Contrasta las cifras con el informe
original antes de publicarlas o de tomar una decisión.

## Licencia

[GNU AGPL v3](LICENSE). Puedes usar, estudiar y modificar el programa. Si
distribuyes una versión modificada, o la ofreces como servicio en internet,
tienes que compartir su código con la misma licencia. Usa
[PyMuPDF](https://pymupdf.readthedocs.io) (AGPL v3),
[PySide6](https://doc.qt.io/qtforpython-6/) (LGPL v3) y
[openpyxl](https://openpyxl.readthedocs.io) (MIT).
