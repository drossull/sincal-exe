# Bloque PENDIENTE

El master de formatos anotativos incluye el bloque anotativo `PENDIENTE`.

1. Actualizar los recursos CAD desde SINCAL Suite.
2. Ejecutar `SINCAL` en el dibujo para importar la definición.
3. Insertar `PENDIENTE`; su punto de inserción coincide con la punta de la flecha.
4. Seleccionar el bloque y editar `PORCENTAJE` en Propiedades (por ejemplo, `3%` o `2,5%`, incluyendo el signo %).

El prefijo `i=` es fijo. Ambos textos usan Consolas, altura 2,5 y factor de anchura 0,85, color C3 y máscara del color de fondo con margen 1,1. La flecha roja C1 es un MLeader nativo del estilo `GSG_MLEADER` del master, de tamaño 3, con línea horizontal de 18 unidades. No requiere reactores ni un LISP cargado para editar el porcentaje.

El master conserva una muestra insertada para que la importación de `SINCAL` incluya la definición. Cambiar la escala anotativa del dibujo controla el tamaño de representación.

## Autoría y comprobación

`tools/cad/build_pendiente.lsp` crea la definición y su muestra mediante `(SCP:Build)`. Se debe ejecutar en AutoCAD únicamente sobre una copia de trabajo del master que aún no contenga el bloque; no guarda el archivo automáticamente.

`tools/cad/test_pendiente_native.py` comprueba el master guardado y una importación nueva mediante el mismo procedimiento de inserción/explosión de SINCAL, incluyendo máscara, fuente, origen, flecha, edición y copia independiente del atributo. Crea y cierra su propio proceso CAD, sin capturas de pantalla ni acceso a documentos abiertos por el usuario.
