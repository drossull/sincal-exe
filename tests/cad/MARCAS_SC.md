# Pruebas de MARCAS-SC

Ejecutar en AutoCAD completo para Windows, en un documento desechable. Estas
pruebas usan ActiveX: AcCoreConsole no expone el documento COM necesario.
No ejecutar sobre un plano de producción. No requieren editar el master DWG.

1. Cargar `lisps/MARCAS-SC.lsp`.
2. Cargar `tests/cad/marcas_sc_regression.lsp`.
3. Confirmar `MARCAS_SC_TEST_FAILURES=0`.
4. Para probar UNDO/cancelación, establecer `SINCAL_TEST_ROOT` al repositorio y
   ejecutar `SCRIPT` con `tests/cad/marcas_sc_workflow.scr` en ese dibujo.
5. Confirmar `MARCAS_SC_UNDO_FAILURES=0`. Cerrar sin guardar.

La regresión crea una tabla y rótulos, verifica campos reales y sus evaluaciones,
edita diámetro, renumera, inserta/elimina filas, detecta duplicados, modifica un
atributo manualmente y elimina la tabla. No es una simulación de AutoLISP.

## Descubrimiento de marcas y coste en planos sin marcas

`SCM:Managed` filtra referencias `INSERT` con XData `SINCAL_MARCA_V1` antes de
consultar sus atributos mediante ActiveX. No guarda una caché: cada consulta
refleja copias, inserciones, borrados, restauraciones y cambios de metadatos.
Los callbacks de sincronización y su protección del editor de bloques se
mantienen sin cambios.

`marcas_sc_discovery.lsp` separa las pruebas del filtro nativo de las que
requieren ActiveX. No usa portapapeles ni guarda el dibujo.
Cargar `MARCAS-SC.lsp` y después ese archivo. Definir
`SINCAL_MARCAS_REPORT` como ruta absoluta del informe de texto.

- `SCMF-FILTER` funciona sin ActiveX en Core Console. Requiere una copia en
  `%TEMP%`, `SINCAL_MARCAS_FIXTURE=1` y `SINCAL_TEST_DWG` igual a su ruta exacta.
  Prueba referencias de ambos tipos, Model/papel, capas apagadas, congeladas y
  bloqueadas; exclusión de objetos sin XData y de otros tipos; referencias
  añadidas, borradas/restauradas y retirada/reposición de XData. Compara el
  resultado con un recorrido nativo sin filtro. Si el plano no tiene APPID,
  prueba también la salida inmediata de `SCM:Managed`. Esperar `DONE failures=0`.
- `SCMF-BENCHMARK` requiere AutoCAD completo: compara tres pasadas de un recorrido de todas las entidades
  principales con tres consultas filtradas y verifica los mismos handles. Es
  de solo lectura; mide el descubrimiento, no la duración completa del evento.
- `SCMF-DISCOVERY` requiere AutoCAD completo, `SINCAL_MARCAS_FIXTURE=1` y `SINCAL_TEST_DWG` igual
  a la ruta completa del DWG abierto dentro de `%TEMP%`. Crea referencias de
  vista/despiece, Model y papel, capas apagadas/congeladas y casos de XData
  ausente o inválida. Comprueba copia, borrado/restauración, retirada/reposición
  de XData y exclusión de referencias anidadas. Esperar `DONE failures=0`.

Core Console no ofrece los wrappers ActiveX necesarios para verificar
`SCM:Metadata`, `SCM:MarkP` y los callbacks con marcas reales: el test nativo no
afirma cubrirlos ni medir el tiempo del recorrido COM anterior.
La restauración mediante `entdel` prueba la nueva consulta de entidades
recuperadas. No sustituye las pruebas existentes de `UNDO/REDO`, campos reales
y portapapeles en AutoCAD completo descritas más abajo.

## Plantilla dinámica V2

`MARCA-SC`, Enter en la selección del modelo, importa
`masters/SINCAL_MARCA_SC_V2.dwg`. Define altura en papel (2.5 por defecto).
La plantilla usa RomanD del plano de referencia, círculo ACI 1, flip lateral y
estados SIN_CANTIDAD / CON_CANTIDAD. Ambos atributos de descripción son MText
con máscara de fondo, DXF 90=3 y margen DXF 45=1.2. XX es el número editable;
MARCA y MARCA_CANT contienen campos nativos administrados.

El importador establece explícitamente AcadAnnotative en la definición antes
de insertar referencias, porque la exportación/importación de la definición
dinámica no siempre conserva ese dato. OBJECTSCALE permite añadir escalas.
Seleccionar un modelo antiguo copia ese modelo; no lo convierte a la plantilla.

Ejecutar `python tools/cad/test_marcas_native.py` en Windows con AutoCAD 2025 y
pywin32. Crea una instancia separada y cierra sin guardar; `--keep-open` deja
el dibujo desechable para inspección. La prueba usa el portapapeles para probar
COPYBASE/PASTECLIP (reemplaza su contenido). Confirma `DONE failures=0`.
Comprueba campos, máscaras, RomanD, color, propiedades dinámicas, copia y edición
automática, marca inexistente y escalas 1:1 / 1:2. No usa el dibujo del usuario.

Para regenerar la geometría, cargar `tools/cad/build_marca_sc.lsp` en una COPIA
desechable que tenga RomanD y ejecutar `(SCMB:Build)`. Exportar exclusivamente
SINCAL_MARCA_SC_V2 mediante -WBLOCK. No guardar el plano fuente.

Revisión visual: probar las cuatro combinaciones de flip/visibilidad; poner una
línea detrás del texto para comprobar la máscara; comprobar lectura normal a
ambos lados. Cambiar la escala con las representaciones añadidas al bloque.

Los datos de identidad se guardan en CustomData de la celda A y XData del bloque.
Mover una fila completa debe conservar sus metadatos; pegar solamente valores
no constituye una migración de identidad. Las referencias nativas se reparan al
ejecutar ACTUALIZAR-MARCAS. Los reactores reparan campos al finalizar comandos
o evaluaciones LISP; la notificación de objeto únicamente marca trabajo pendiente.
Se requiere cargar MARCAS-SC.lsp en cada documento. Para herramientas que no
finalicen un comando, REGEN procesa los cambios. No se escribe en callbacks de
modificación, ni se usan comandos interactivos en callbacks. UNDO/REDO no dispara
una reparación que anule la operación del usuario. Capas bloqueadas se omiten.

Al editar XX se busca una marca única en la tabla registrada. Si no existe, se
borra la descripción anterior y se muestra [SIN VINCULO]. Copiar a otro dibujo
sin la tabla no autoriza a elegir otra por coincidencia: usar REASIGNAR-MARCA.
El XRecord SINCAL_MARCA_DOCUMENT_V1 identifica el dibujo. El bloque conserva un
respaldo de su handle de tabla y de esa identidad: permite recuperar COPYCLIP
cuando AutoCAD sustituye por cero un handle 1005 no incluido en la selección.
Ese respaldo no se utiliza si la identidad del documento no coincide.
Se admiten marcas formadas por dígitos y un sufijo opcional de letras A-Z:
`5`, `5a`, `5b`, `12AB`. Se conserva la escritura de la tabla, pero la búsqueda
y los duplicados no distinguen mayúsculas/minúsculas: `5a` y `5A` son la misma
marca. Se rechazan espacios internos, signos y fórmulas. La regresión verifica
renombrado, vinculación a una fila insertada, edición de XX y duplicados mixtos.
Se requiere cantidad entera positiva y diámetro/separación positivos; el sistema
no calcula cantidades a partir del número de rótulos. Los ID existentes no cambian.

Los campos de diámetro y separación muestran como máximo un decimal, sin ceros
finales (`7.500000` se muestra como `7.5`, `20` como `20`). La cantidad no muestra
decimales. Solo se redondea la presentación, sin modificar valores de la tabla.
ACTUALIZAR-MARCAS reconstruye también los campos antiguos sin este formato.

## MARCA-DE: despiece

### Presentación superior/inferior y suple

Las nuevas inserciones utilizan SC V3 y DE V2. En Propiedades > Personalizado,
seleccionar la visibilidad: SC combina SIN_CANTIDAD/CON_CANTIDAD con SUP/INF
y SUPLE; DE ofrece NORMAL, SUP, INF y sus variantes terminadas en _SUPLE.
Ejemplos: `CON_CANTIDAD_SUP_SUPLE` → `S. 163 ø8@20 (SUP.)`;
`SUP_SUPLE` en despiece → `S. 172 ø12 L=368 (SUP.)`.
Sin cantidad, S. precede al diámetro. Cambiar de estado conserva valores y campos.
En DE, editar CANT_TOTAL y LARGO desde Propiedades; los adornos se regeneran
al confirmar. La longitud base sigue incluyendo L=. Requiere MARCAS-SC cargado
para regenerar la descripción al cambiar visibilidad (REGEN fuerza sincronización).

Las definiciones antiguas se conservan: no se redefinen ni se usa ATTSYNC.
Para obtener los estados nuevos, insertar con MARCA-SC/MARCA-DE y pulsar Enter
en la selección de modelo; copiar un modelo antiguo conserva sus estados antiguos.
Los nuevos masters deben estar instalados. Ejecutables antiguos con lista cerrada
de masters requieren un release actualizado o seleccionar el nuevo DWG manualmente.
Regresión: `python tools/cad/test_marcas_native.py --workflow presentation`.

`MARCA-DE` utiliza la variante `masters/SINCAL_MARCA_DE_V2.dwg`, derivada del
mismo diseño: círculo rojo, RomanD, máscara del diámetro y flip nativo, bloque anotativo.
Siempre muestra cantidad y largo; la visibilidad elige posición y suple. Sus atributos
son XX (marca vinculada), MARCA (solo diámetro vinculado), CANT_TOTAL y LARGO
(manuales). Actualizar, reasignar, copiar y editar XX no sobrescribe los manuales.
LARGO incluye el prefijo en su texto (por ejemplo `L=368`); conservarlo al editar
el atributo. Así permanece unido al valor incluso al invertir el bloque.
Cantidad total y largo son atributos de una línea para editarlos directamente
en Ctrl+1 > Atributos. No tienen máscara propia. MARCA sigue siendo multilínea
con máscara. ACTUALIZAR-MARCAS convierte referencias DE antiguas sin ATTSYNC y
conserva sus valores; deseleccionar y volver a seleccionar refresca Propiedades.
La regresión verifica la migración de atributos multilínea y su persistencia
después de cambiar flip, copiar, actualizar y cambiar la marca.
Solo requiere marca única y diámetro positivo de la tabla; B y D son opcionales
para despiece, no para vista. El largo se conserva como se escribe, sin convertir
unidades. La disposición reserva espacios fijos para los atributos; comprobar
visualmente valores excepcionalmente largos antes de imprimir.

Ejecutar `python tools/cad/test_marcas_native.py --workflow detail` para comprobar
la inserción real por comando, atributos manuales, campos, copia, edición
automática de XX, cambio de filas, flip y anotatividad en una sesión desechable.
La prueba sustituye únicamente la selección gráfica de la tabla por su fixture.
También ejecuta la regresión de vista. No usa ni guarda dibujos del usuario.

Para regenerar la plantilla DE en una copia desechable con RomanD, cargar
`tools/cad/build_marca_sc.lsp` y `tools/cad/build_marca_de.lsp`, ejecutar
`(SCMDB:Build)` y exportar solo SINCAL_MARCA_DE_V1 con -WBLOCK. La opción de
autoría `--workflow build_detail` realiza esto y escribe el master del repositorio;
usar únicamente cuando no exista el archivo destino (no sobrescribe en silencio).

La nueva plantilla está autorizada en `sincal/runtime.py` y en `version.json`.
Las versiones antiguas del ejecutable cuya lista de recursos no incluya este
DWG requieren actualizar SINCAL o seleccionar el master manualmente en el
diálogo de MARCA-DE; actualizar solo el LISP no instala un master ausente.

## Migración de referencias existentes: MARCA-UP

`MARCA-UP` ofrece Seleccion (incluida preselección) o Todas, para referencias
directas de modelo y layouts. Migra exclusivamente SC V2 → V3 y DE V1 → V2;
las versiones vigentes se dejan intactas. Solicita confirmación, por defecto No.
No redefine ni purga bloques. La referencia nueva se verifica antes de borrar
la antigua: tabla/fila, Fields, valores manuales, geometría de cada contexto
anotativo y propiedades dinámicas. Conserva apariencia del bloque y ubicación.
La sustitución cambia el handle: referencias externas a ese handle no se migran.
No utilizar en bloques con dependencias externas no controladas por SINCAL.

Omite capas bloqueadas, vínculos no válidos, XX pendiente de sincronización,
atributos extra, Fields manuales, XData de terceros, escalas negativas, normales
3D y representaciones anotativas desplazadas individualmente. No migra bloques
anidados/Xrefs ni diseños personalizados con otro nombre. Las personalizaciones
internas de una definición con el nombre oficial se sustituyen por el maestro.
No guarda el DWG. Un error revierte el grupo completo; U restaura los originales.

Prueba nativa: `python tools/cad/test_marcas_native.py --workflow upgrade`.
Comprueba ambos maestros antiguos, marcas alfanuméricas, dos escalas, flip,
rotación, valores manuales, vínculos y UNDO en una instancia desechable.

La variante `--workflow upgrade_metric` prueba una escala con 1000 unidades de
papel y 25 de dibujo, además de una segunda representación 1:2 y el caso en
papel. La migración calcula los factores de inserción en papel usando la razón
real de la escala, no su nombre ni el factor del bloque ya escalado. Evita
aplicar dos veces la anotatividad. Las verificaciones finales distinguen
vínculos, maestro, lista de escalas, geometría anotativa y punto de inserción.

## Configuración única por dibujo

MARCA-SC y MARCA-DE guardan configuraciones separadas en XRecords del DWG,
solo después de una inserción exitosa. Se reutilizan tabla y modelo/altura;
en DE también cantidad total y largo iniciales. Las siguientes inserciones
piden únicamente marca y punto. Los manuales del despiece deben revisarse por
pieza en Propiedades, no son cantidades calculadas. Guardar el dibujo conserva
los ajustes entre sesiones. Una tabla/modelo eliminado invalida los ajustes.
Un modelo de otro espacio requiere MARCA-CONFIG o volver a su espacio.

MARCA-CONFIG reinicia Vista, Despiece o Ambas; no cambia referencias existentes.
Prueba: `python tools/cad/test_marcas_native.py --workflow settings`, que verifica
los prompts reducidos, independencia de los tipos, valores manuales, recarga
del LISP, reinicio selectivo e invalidación al borrar la tabla.
