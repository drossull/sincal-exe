# Prefijo de los bloques de nivel

`NIVEL` (geometría en metros) y `NIVEL_MM` (geometría en milímetros)
incluyen el atributo editable `PREFIJO`, con un espacio inicialmente.
Por ejemplo: `PREFIJO = S.F.` y `BASE = -3`.

Con un desplazamiento vertical de −20 m (`NIVEL`) o −20000 mm (`NIVEL_MM`),
la etiqueta muestra `S.F. -23,000`. `BASE` se sigue ingresando en metros.

Editar `PREFIJO` mediante el editor de atributos; también admite `REF.` u otro
texto. Para omitirlo, escribir un espacio: un atributo completamente vacío
se muestra como `----` al referenciarlo desde un campo de AutoCAD. Mantener
`BASE` numérico y no reemplazar el campo calculado de `NIVEL`. Después de
editar, ejecutar `REGEN` o `UPDATEFIELD` si el CAD no refresca el campo.

El prefijo se almacena en un atributo invisible y se muestra mediante un campo
dentro de la etiqueta `NIVEL`. Así comparte su estilo, alineación, escala
anotativa y acciones dinámicas, sin un segundo texto que pueda separarse.
Cada inserción y copia tiene su propio prefijo.

La etiqueta usa justificación `Middle` (centro geométrico). Así los flips
mantienen el texto legible y reflejan su centro sin depender del ancho del
prefijo ni de la cota evaluada. Conserva el campo de texto de una sola línea.
Para corregir inserciones que ya tienen `PREFIJO`, ejecutar `UPDATEBLOCK` y
después `ATTSYNC` para `NIVEL` o `NIVEL_MM`; finalmente, `REGEN`.

Actualizar los recursos CAD de SINCAL e importar/redefinir el bloque desde el
master actualizado. Las inserciones nuevas incluyen el atributo. Las existentes
conservan sus valores y campos al usar `UPDATEBLOCK`: no reciben automáticamente
la nueva composición de la etiqueta. Para utilizarlas con prefijo, sustituirlas
por inserciones nuevas conservando su base, posición y parámetros.

`UPDATEBLOCK` conserva los vínculos de `BASE` y `PREFIJO` en las futuras
redefiniciones de ambos bloques.

Prueba nativa: `tools/cad/test_nivel_prefix_native.py`, con `--progid`
`AutoCAD.Application.25` o `ZWCAD.Application.2026`. Usa copias temporales y
un proceso propio, sin capturas ni acceso a documentos abiertos del usuario.
