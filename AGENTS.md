# Reglas del proyecto

Estas reglas se aplican a todo el repositorio.

- Limitar el trabajo a los cambios solicitados expresamente por el usuario.
- Los mensajes de corrección o redirección ajustan la tarea activa: conservar lo avanzado, incorporar la nueva dirección y continuar hasta completar el alcance acordado. No abandonar ni dar por terminada una tarea por recibir estos mensajes; sólo detenerla si el usuario lo pide o hay un impedimento concreto que se explique.
- No cambiar, sustituir ni rediseñar la interfaz si el usuario no lo pide.
- No reorganizar, mover, agrupar ni cambiar la dependencia entre módulos si el usuario no lo pide.
- Una solicitud de corrección, compilación, actualización o instalación no autoriza cambios adicionales de interfaz ni de organización de módulos.
- Si el cambio solicitado requiere alterar la interfaz o reorganizar módulos fuera del alcance autorizado, explicar la necesidad y obtener autorización explícita antes de hacerlo.

## Ejecución eficiente obligatoria

- El tiempo del usuario y la capacidad consumida forman parte de la calidad del trabajo. Resolver el alcance completo con el menor trabajo necesario.
- Reutilizar las autorizaciones ya dadas para la tarea activa, sin volver a pedir permiso por lo mismo. No extenderlas a tareas distintas ni a acciones fuera del alcance acordado.
- Antes de actuar, comprobar brevemente qué está hecho, qué queda pendiente y qué verificaciones siguen siendo válidas. Conservar el trabajo existente; no empezar de nuevo por un cambio de turno o contexto.
- No repetir comprobaciones que ya pasaron salvo que cambios posteriores, fallos o una duda concreta invaliden su resultado. Ejecutar las verificaciones necesarias y proporcionales al cambio; no ampliar la batería por rutina.
- Paralelizar búsquedas y tareas independientes cuando reduzca tiempo o mejore el resultado. Evitar agentes que dupliquen investigaciones y coordinar la edición para no pisar archivos.
- Informar pronto de un bloqueo concreto, su consecuencia y el siguiente paso útil. No encadenar investigaciones generales ni ampliar el alcance para resolver problemas ajenos a la tarea.
- Preguntar sólo por información indispensable que no pueda obtenerse del repositorio o las herramientas disponibles. Continuar mientras tanto el trabajo independiente de esa respuesta.
- Detener el trabajo al completar y verificar el resultado solicitado. Entregar un resumen breve de lo realizado y de cualquier limitación material; no añadir revisiones, refactorizaciones ni mejoras no solicitadas.

## Copia de releases en Drive

- Al publicar un release estable de SINCAL, mantener una copia de sus archivos publicados en [00_SINCAL-EXE](https://drive.google.com/drive/folders/18aMH5Hiv-MYxpfX_FETYJErvTSzXdotG), dentro de una subcarpeta con la versión.
- Copiar los instaladores, paquetes, manifiesto y sumas SHA-256 del release publicado en `drossull/sincal-updates`; comprobar integridad y verificar la carga en Drive antes de anunciarla como completada.
- Conservar el contenido y los permisos existentes. No subir fuentes, credenciales ni compilaciones de prueba; no eliminar versiones anteriores sin indicación del usuario.
- Esta copia forma parte de cada publicación; no implica una sincronización periódica automática.

## PONYTAIL obligatorio

Aplicar estas reglas en todas las tareas y transmitirlas a los agentes delegados. Adaptación de la [versión compacta oficial de Ponytail](https://github.com/DietrichGebert/ponytail/blob/main/AGENTS.md), de DietrichGebert, bajo [licencia MIT](docs/third-party/ponytail-LICENSE.txt). Complementan las reglas específicas del proyecto, sin sustituirlas.

- Resolver el problema completo con el mínimo código nuevo y legible.
- Antes de editar, revisar el código afectado, sus llamadores, pruebas, datos de prueba, configuración y exportaciones; identificar riesgos para los datos y usuarios.
- Elegir la primera solución suficiente: eliminar una necesidad no solicitada; reutilizar código y patrones del proyecto; usar biblioteca estándar o plataforma; aprovechar dependencias instaladas; finalmente escribir el mínimo código necesario.
- No añadir dependencias por unas pocas líneas, abstracciones, envoltorios, conversiones, opciones o código para necesidades futuras no solicitadas. Respetar componentes, capas y convenciones existentes.
- Corregir la causa compartida tras localizar sus llamadores. Completar los ajustes afectados; conservar validaciones y manejo de errores al mover o integrar código.
- Preferir claridad y corrección en casos límite. Comentar sólo razones no evidentes; documentar límites de atajos y cuándo sustituirlos.
- Verificar lógica nueva no trivial con una prueba pequeña y significativa. Los cambios triviales no necesitan pruebas nuevas.
- No recortar seguridad, accesibilidad, validación de entradas, protección contra pérdida de datos, calibración necesaria ni requisitos del usuario.
- Al entregar, indicar brevemente las limitaciones o comprobaciones relevantes pendientes, si existen.

## Flujo acordado del generador de armaduras

- Cargar el JSON de Proyecto Puentes, calcular las armaduras y elegir el elemento, instancia y vista que se insertará.
- Enviar una orden por vista a AutoCAD/ZWCAD: dos esquinas opuestas (superior izquierda e inferior derecha) para referencias rectangulares; tres esquinas consecutivas (superior izquierda, superior derecha e inferior derecha) para la planta esviada E-E de la zapata. Reconstruir la cuarta esquina del paralelogramo y validar dimensiones y esviaje contra el cálculo/JSON antes de insertar. Los puntos NO son una ventana que capture líneas u objetos, ni autorizan deformar los fierros para encajarlos.
- Los nombres de las capas NO identifican los moldajes ni son un requisito de entrada. No pedir crear o renombrar capas para usar el generador.
- Trabajar sobre la selección explícita de la vista; no recorrer el dibujo completo ni consultar AutoCAD en segundo plano para identificar los elementos.
- Conservar la interfaz web y la organización de módulos; adaptar únicamente los controles necesarios para este flujo solicitado.
- Un botón por vista (frontal, A-A, etc.) debe iniciar una secuencia guiada de selección de los elementos correspondientes; los opcionales se incluyen según el JSON.
- Sólo las armaduras de zapata tienen reglas definidas actualmente. El usuario aún debe definir la naturaleza y distribución de los fierros de las demás estructuras; no inventar esas reglas ni presentar esos generadores como terminados.
