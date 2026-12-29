"""Single paper-space scene for preview and native CAD stratigraphic columns."""
import math
import re
import uuid

from sincal.prospecciones import number
from sincal.cad.prospecciones import lisp_string
from sincal.stratigraphy_hatches import HATCHES


def drawing_label(value):
    """Drawing typography only: never change the official report/session text."""
    return ''.join(part if part in ('m', 'm/s') else part.upper()
                   for part in re.split(r'(\bm(?:/s)?\b)', str(value)))


def mtext_label(value):
    # Sanitize documentary text before adding our own trusted MTEXT formatting.
    safe = value.replace('\\', '/').replace('{', '(').replace('}', ')')
    return re.sub(r'\bNSPT\b', lambda _: r'N{\H0.7x;\S^SPT;}', safe).replace('\n', '\\P')


def annotation_scale_value(value):
    """CAD paper/model ratio; names such as 1:200 (m) are not parsed."""
    if isinstance(value, bool):
        raise ValueError('La escala anotativa no es válida.')
    try:
        value = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError('No se pudo leer la escala anotativa de CAD.') from error
    if not math.isfinite(value) or value <= 0:
        raise ValueError('La escala anotativa debe ser positiva y finita.')
    return value


def output_mode_value(value):
    if type(value) is not str or value not in ('full', 'isometric-cylinder'):
        raise ValueError('Selecciona el formato completo o solo cilindro isométrico.')
    return value


def stratigraphy_scene(hole, include_table=False, annotation_scale=10.0, *, output_mode='full', preview=False):
    output_mode = output_mode_value(output_mode)
    annotation_scale = annotation_scale_value(annotation_scale)
    errors = hole.errors()
    if preview and hole.source_format == 'geotecnia-chile-v1':
        # Unassigned hatch may be shown as an empty outline in previews only.
        errors = [e for e in errors if not re.fullmatch(r'Horizonte \d+: confirma el material y su hatch\.', e)]
    if errors:
        raise ValueError('\n'.join(errors))
    if output_mode == 'isometric-cylinder':
        from sincal.cad.stratigraphy_cylinder import cylinder_scene
        return cylinder_scene(hole, annotation_scale)
    if hole.drawing_format == 'cdi-spt-v1':
        from sincal.cad.stratigraphy_cdi import cdi_scene
        return cdi_scene(hole, include_table, annotation_scale)
    if hole.drawing_format == 'octay-intervals-v1':
        from sincal.cad.stratigraphy_octay import interval_scene
        return interval_scene(hole, include_table, annotation_scale)
    geotecnia = hole.drawing_format == 'geotecnia-chile-v1'
    if hole.drawing_format not in ('visan-summary-v1', 'geotecnia-chile-v1'):
        raise ValueError('Formato de dibujo no reconocido. Vuelve a cargar el informe.')
    scene = []
    def line(a, b, color=8):
        scene.append(dict(kind='line', points=[a, b], color=color))
    def text(x, y, label, anchor='center'):
        scene.append(dict(kind='text', point=[x, y], text=drawing_label(label), anchor=anchor, color=3, height=2.5))
    strata, recovery_rows = hole.strata, hole.recovery_rows
    soil_depth = max(number(r.end) for r in strata)
    drilled_depth = max(soil_depth, max((number(r.end) for r in recovery_rows), default=0))
    depth = max(drilled_depth, max((number(b.end) for b in hole.vs_bands), default=0))
    # Paper coordinates: dividing by the CAD ratio restores real model metres.
    height = depth*annotation_scale
    top, gx, width = 27, 38, 80
    def y(d):
        return top+number(d)*height/depth
    text(0, 0, f'Sondaje {hole.name}', 'left')
    text(0, 7, 'Horizontes del informe' if hole.horizons else 'Estratigrafía según operador', 'left')
    text(0, 20, 'Prof. (m)', 'left')
    text(gx+width/2, 7, 'NSPT (golpes/pie)')
    text(gx+width/2, 18, 'Recuperación no publicada' if geotecnia else 'Recuperación (%) · azul')
    nmax = max(50, math.ceil(max((number(t.nspt) for t in hole.tests if not t.refusal), default=0)/10)*10)
    for i in range(11):
        x = gx + width*i/10
        line([x, top], [x, y(drilled_depth)])
        if i % 2 == 0:
            line([x, top-2], [x, top], 1)
            line([x, 11], [x, 13], 1)
            if not geotecnia:
                text(x, 23, i*10)
            text(x, 10, f'{nmax*i/10:g}')
    line([gx, 13], [gx+width, 13])
    step = max(1, math.ceil(depth/40), math.ceil(4/annotation_scale))
    for d in sorted(set([*range(0, math.ceil(depth), step), depth])):
        yy = y(d)
        if d <= drilled_depth:
            line([gx, yy], [gx+width, yy])
        line([9, yy], [12, yy], 1)
        if d == depth or depth-d >= step*.45:
            text(7, yy, f'{d:g}', 'right')
    previous = None
    for row in strata:
        a, b = number(row.start), number(row.end)
        if b <= a:
            continue  # Zero-length refused tests are NOT soil layers or zero-% segments.
        for name in [row.material, *row.inclusions]:
            if name not in HATCHES:
                continue
            scene.append(dict(kind='hatch', bounds=[12, y(a), 26, y(b)], material=name, color=8))
        for u, v in [([12,y(a)],[26,y(a)]),([12,y(b)],[26,y(b)]),([12,y(a)],[12,y(b)]),([26,y(a)],[26,y(b)])]:
            line(u, v, 1)
    for row in recovery_rows:
        a, b = number(row.start), number(row.end)
        if b <= a:
            continue
        x = gx + width*number(row.recovery)/100
        if previous and abs(a-previous[1]) < .011:
            line([previous[0], y(a)], [x, y(a)], 5)
        line([x, y(a)], [x, y(b)], 5)
        previous = (x, b)
    previous = None
    for test in hole.tests:
        yy = y(test.start)
        if test.refusal:
            text(gx+width+5, yy, 'R', 'left')
            line([gx+width+1, yy], [gx+width+3, yy], 1)
            previous = None  # Refusal has no numeric N; never interpolate through it.
        else:
            point = [gx+width*number(test.nspt)/nmax, yy]
            if previous:
                line(previous, point, 1)
            scene.append(dict(kind='circle', point=point, radius=.8, color=1))
            previous = point
    if hole.vs_bands:
        text(158, 18, 'Vs por tramo (m/s)')
        for band in hole.vs_bands:
            a, b = y(band.start), y(band.end)
            mid = (a+b)/2
            line([134,a], [182,a], 1)
            line([134,b], [182,b], 1)
            gap = min(2, (b-a)/4)
            arrow = min(1.6, (b-a)/4)
            line([158,a], [158,mid-gap], 1)
            line([158,mid+gap], [158,b], 1)
            for tip, inside in [(a,a+arrow),(b,b-arrow)]:
                scene.append(dict(kind='triangle', points=[[158,tip],[157.4,inside],[158.6,inside]], color=1))
            text(158, mid, band.label)
        for bound in dict.fromkeys(v for b in hole.vs_bands for v in (b.start,b.end)):
            text(185, y(bound), bound+' m', 'left')
    legend_x = 215 if hole.vs_bands else 137
    legend_y = 32
    if any(r.material not in HATCHES for r in strata):
        text(legend_x, legend_y, 'Hatch pendiente de asignar', 'left')
        legend_y += 9
    for name in dict.fromkeys(name for r in strata if number(r.end)>number(r.start) for name in [r.material,*r.inclusions] if name in HATCHES):
        scene.append(dict(kind='hatch', bounds=[legend_x, legend_y, legend_x+14, legend_y+5], material=name, color=8))
        text(legend_x+18, legend_y+2.5, HATCHES[name]['label'], 'left')
        legend_y += 9
    text(legend_x, legend_y+4, 'R = rechazo (no equivale a 50)', 'left')
    text(legend_x, legend_y+10, 'NSPT a profundidad DESDE', 'left')
    if hole.water_depth:
        text(legend_x, legend_y+19, f'Napa: {hole.water_depth} m (pág. {hole.water_page})', 'left')
    if hole.horizons and soil_depth < drilled_depth:
        text(legend_x, legend_y+27, f'Horizontes hasta {soil_depth:g} m; sin extrapolar.', 'left')
    bottom = max(top+height, legend_y+27)
    text(0, bottom+7, 'Fuente: tablas del informe, págs. '+', '.join(map(str, sorted({r.page for r in [*strata,*recovery_rows,*hole.tests]}))), 'left')
    text(0, bottom+13, 'Cifras oficiales sin recalcular. Revisar avisos de discrepancia.', 'left')
    if hole.vs_bands:
        band = hole.vs_bands[0]
        text(0, bottom+19, f'Vs: figura pág. {band.page}; límites: {band.profile}, tabla pág. {band.table_page}.', 'left')
    if include_table:
        bottom = append_tables(hole, bottom+28, line, text)
    return dict(items=scene, viewbox=[-5, -6, 310 if hole.vs_bands else 235, bottom+30], depth=depth, nspt_max=nmax, format=hole.drawing_format,
                annotation_scale=annotation_scale, depth_scale=annotation_scale, depth_origin=top)


def append_tables(hole, cursor, line, text):
    """The same documentary tables are available in every drawing format."""
    import textwrap
    columns = [0, 15, 31, 48, 65, 82, 215]
    def table_row(values, row_height=6):
        nonlocal cursor
        line([0,cursor],[215,cursor])
        for i, value in enumerate(values):
            text(columns[i]+1, cursor+row_height/2, value, 'left')
        for x in columns:
            line([x,cursor],[x,cursor+row_height])
        cursor += row_height
        line([0,cursor],[215,cursor])
    if hole.horizons:
        columns = [0, 15, 31, 48, 65, 215]
        table_row(['N.º','Desde m','Hasta m','Espesor m','Horizonte / página'])
        for row in hole.horizons:
            lines = textwrap.wrap(row.description+f' (p. {row.page})', 75)
            table_row([row.index,row.start,row.end,row.thickness,'\n'.join(lines)], max(6,4*len(lines)+2))
        cursor += 10
        columns = [0, 15, 31, 48, 80, 105, 130, 215]
        if hole.source_format == 'geotecnia-chile-v1':
            text(0, cursor, 'Recuperación: no publicada', 'left')
            cursor += 7
        else:
            table_row(['Muestra','Desde m','Hasta m','Método','Rec. cm','Rec. %','Página'])
        for row in hole.samples:
            table_row([row.index,row.start,row.end,row.method,row.recovered,row.recovery,row.page])
    else:
        table_row(['Desde m','Hasta m','Perf. m','Rec. m','Rec. %','Descripción / página'])
        for row in hole.intervals:
            lines = textwrap.wrap(row.description+f' (p. {row.page})', 75)
            table_row([row.start,row.end,row.drilled,row.recovered,row.recovery,'\n'.join(lines)], max(6,4*len(lines)+2))
    cursor += 10
    columns = [0, 15, 31, 48, 65, 82, 99, 117, 139, 155, 215]
    table_row(['N.º','Desde m','Hasta m','Hinc. m','Rec. cm' if hole.samples else 'Rec. m','N1','N2','N3','NSPT','Página'])
    for row in hole.tests:
        table_row([row.index,row.start,row.end,row.driven or 'No publicado',row.recovered or 'No publicado',row.n1,row.n2,row.n3,row.nspt,row.page])
    return cursor


def build_stratigraphy_lisp(hole, master_path, include_table=False, annotation_scale=10.0, scale_name=None, *, output_mode='full'):
    output_mode = output_mode_value(output_mode)
    if not hole.ready_to_insert:
        raise ValueError('Coteja las tablas, profundidades, discrepancias y hatch antes de insertar.')
    annotation_scale = annotation_scale_value(annotation_scale)
    scene = stratigraphy_scene(hole, include_table, annotation_scale, output_mode=output_mode)
    commands = []
    def pt(point):
        return f'(se:p {point[0]:.10g} {point[1]:.10g})'
    def curve(item, color):
        if item['kind'] == 'line':
            return f'(se:add (vla-AddLine ms {pt(item["points"][0])} {pt(item["points"][1])}) {color})'
        if item['kind'] == 'ellipse':
            values = ' '.join(format(item[k], '.17g') for k in ('rx', 'ry', 'start', 'end'))
            return f'(se:ellipse {pt(item["point"])} {values} {color})'
        raise ValueError('Contorno de estratigrafía no compatible.')
    for item in scene['items']:
        kind = item['kind']
        if kind == 'line':
            commands.append(f'(se:add (vla-AddLine ms {pt(item["points"][0])} {pt(item["points"][1])}) {item["color"]})')
        elif kind == 'ellipse':
            commands.append(curve(item, item['color']))
        elif kind == 'circle':
            commands.append(f'(se:add (vla-AddCircle ms {pt(item["point"])} (* k {item["radius"]})) {item["color"]})')
        elif kind == 'triangle':
            points = item['points']
            commands.append(f'(se:add (vla-AddSolid ms {pt(points[0])} {pt(points[1])} {pt(points[2])} {pt(points[2])}) {item["color"]})')
        elif kind == 'text':
            label = mtext_label(item['text'])
            commands.append(f'(se:text {pt(item["point"])} {lisp_string(label)} '+str({'left':4,'center':5,'right':6}[item['anchor']])+')')
        elif kind == 'hatch':
            template = HATCHES.get(item['material'])
            if not template:
                raise ValueError('Falta el hatch del master para '+item['material'])
            if item.get('boundary'):
                boundary = ' '.join(curve(part, 8) for part in item['boundary'])
                commands.append(f'(se:hatch nil nil {lisp_string(template["pattern"])} (list {boundary}))')
            else:
                x1,y1,x2,y2 = item['bounds']
                commands.append(f'(se:hatch {pt([x1,y1])} {pt([x2,y2])} {lisp_string(template["pattern"])} nil)')
    body = '\n      '.join(commands)
    patterns = ' '.join(lisp_string(HATCHES[name]['pattern']) for name in
                        dict.fromkeys(item['material'] for item in scene['items'] if item['kind'] == 'hatch'))
    master = lisp_string(str(master_path).replace('\\','/'))
    return '''(vl-load-com)
(defun c:SINCAL-ESTRATIGRAFIA (/ *error* se:p se:add se:text se:ellipse se:hatch se:dbx se:source se:finish se:scale doc ms db base k created grp arr oldecho undo obj result scale-name scale-value)
  (defun se:scale ()
    (if (or (not (equal (getvar "CANNOSCALEVALUE") EXPECTED_SCALE 1e-10))
            (and EXPECTED_NAME (/= (getvar "CANNOSCALE") EXPECTED_NAME)))
      (progn (setq result "Cambio la escala anotativa. Actualiza la vista previa y vuelve a insertar.") (exit)))
    (setq scale-name (getvar "CANNOSCALE") scale-value (getvar "CANNOSCALEVALUE") k (/ 1.0 scale-value)))
  (defun se:finish (status message / completion f)
    (if (and (boundp '*SINCAL_ESTRAT_COMPLETION*) *SINCAL_ESTRAT_COMPLETION*)
      (progn
        (setq completion *SINCAL_ESTRAT_COMPLETION* *SINCAL_ESTRAT_COMPLETION* nil)
        (if (setq f (open (car completion) "w"))
          (progn (write-line (cadr completion) f) (write-line status f) (write-line message f) (close f)))))
    (princ (strcat "\\n[SINCAL] " message)) (princ))
  (defun *error* (msg)
    (foreach obj created (vl-catch-all-apply 'vla-Delete (list obj)))
    (if grp (vl-catch-all-apply 'vla-Delete (list grp)))
    (if db (vl-catch-all-apply 'vlax-release-object (list db)))
    (if undo (vla-EndUndoMark doc))
    (if oldecho (setvar "CMDECHO" oldecho))
    (se:finish "error" (strcat "Estratigrafia cancelada: " (if result result msg))))
  (defun se:p (x y) (vlax-3d-point (list (+ (car base) (* k x)) (- (cadr base) (* k y)) (caddr base))))
  (defun se:add (obj color)
    (setq created (cons obj created)) (vla-put-Layer obj "0")
    (vla-put-Color obj color) (vla-put-Linetype obj "Continuous") obj)
  (defun se:ellipse (pt rx ry start end color / entity)
    (setq entity (se:add (vla-AddEllipse ms pt (vlax-3d-point (list (* k rx) 0.0 0.0)) (/ ry rx)) color))
    ;; Scene Y points down; reverse ellipse parameters, not the WCS normal.
    (if (< (abs (- end start)) (- (* 2.0 pi) 1e-10))
      (progn
        (vla-put-StartParameter entity (- (* 2.0 pi) (max start end)))
        (vla-put-EndParameter entity (- (* 2.0 pi) (min start end))))) entity)
  (defun se:dbx (/ prog candidate found)
    (foreach prog (list (strcat "ObjectDBX.AxDbDocument." (substr (getvar "ACADVER") 1 2)) "ObjectDBX.AxDbDocument" "ZWCAD.ZcDbDocument")
      (if (not found)
        (progn (setq candidate (vl-catch-all-apply 'vla-GetInterfaceObject (list (vlax-get-acad-object) prog)))
          (if (not (vl-catch-all-error-p candidate)) (setq found candidate))))) found)
  (defun se:text (pt label attachment / txt ent result has-property)
    (setq txt (se:add (vla-AddMText ms pt (* k 220.0) label) 3))
    (vla-put-StyleName txt "RomanD") (vla-put-Height txt (* k 2.5))
    (vla-put-AttachmentPoint txt attachment) (vla-put-InsertionPoint txt pt)
    (setq ent (vlax-vla-object->ename txt))
    ;; ZWCAD does not expose SETPROPERTYVALUE; do not call an absent function.
    (setq has-property (member (type setpropertyvalue) '(SUBR USUBR EXRXSUBR)))
    (if has-property (setq result (vl-catch-all-apply 'setpropertyvalue (list ent "Annotative" 1))))
    (if (or (not has-property) (vl-catch-all-error-p result))
      (progn (regapp "AcadAnnotative")
        (if (not (entmod (append (entget ent) '((-3 ("AcadAnnotative" (1000 . "AnnotativeData") (1002 . "{") (1070 . 1) (1070 . 1) (1002 . "}"))))))) (exit))
        ;; ZWCAD materializes the RomanD annotation contexts from its style.
        (vl-cmdf "_.ANNOUPDATE" ent "")))
    (vl-cmdf "_.-OBJECTSCALE" ent "" "_Add" scale-name "")
    (vla-put-Height txt (* k 2.5)) (vla-put-InsertionPoint txt pt))
  (defun se:source (pattern / source item)
    (vlax-for item (vla-Item (vla-get-Blocks db) "PROSPECCIONES")
      (if (and (= (vla-get-ObjectName item) "AcDbHatch") (= (vla-get-PatternName item) pattern))
        (if source (progn (setq result (strcat "Hatch duplicado en master: " pattern)) (exit)) (setq source item))))
    (if (not source) (progn (setq result (strcat "Falta hatch en master: " pattern)) (exit))) source)
  (defun se:hatch (a b pattern boundaries / source objects copied sample data tail en ax ay bx by z coords boundary hatch native prefix)
    ;; Clone the master's pattern definitions; no dependency on local PAT files.
    (setq source (se:source pattern))
    (setq objects (vlax-make-safearray vlax-vbObject '(0 . 0)))
    (vlax-safearray-put-element objects 0 source)
    (setq copied (vla-CopyObjects db objects ms) sample (car (vlax-safearray->list (vlax-variant-value copied))))
    (setq created (cons sample created))
    (vla-put-PatternScale sample (* k 14.0 (vla-get-PatternScale source)))
    (setq data (entget (vlax-vla-object->ename sample)) tail (member (assoc 75 data) data))
    (setq tail (vl-remove-if-not '(lambda (p) (member (car p) '(75 76 52 41 77 78 53 43 44 45 46 79 49))) tail))
    ;; Let CAD construct and own a valid external loop. A hand-made HATCH loop
    ;; may display but have no computable area / persistence on some releases.
    (if (not boundaries)
      (progn
        (setq a (vlax-safearray->list (vlax-variant-value a)) b (vlax-safearray->list (vlax-variant-value b))
              ax (car a) ay (cadr a) bx (car b) by (cadr b) z (caddr a))
        (setq coords (vlax-make-safearray vlax-vbDouble '(0 . 7)))
        (vlax-safearray-fill coords (list ax ay bx ay bx by ax by))
        (setq boundary (se:add (vla-AddLightWeightPolyline ms coords) 8))
        (vla-put-Closed boundary :vlax-true) (vla-put-Elevation boundary z)
        (setq boundaries (list boundary))))
    (setq objects (vlax-make-safearray vlax-vbObject (cons 0 (1- (length boundaries)))))
    (vlax-safearray-fill objects boundaries)
    (setq hatch (vla-AddHatch ms 1 "SOLID" :vlax-false))
    (setq created (cons hatch created))
    (vla-AppendOuterLoop hatch objects)
    (vla-Evaluate hatch)
    (setq en (vlax-vla-object->ename hatch) native (entget en) prefix nil)
    (while (and native (/= (caar native) 75))
      (setq prefix (cons (car native) prefix) native (cdr native)))
    (setq prefix (reverse prefix))
    (setq prefix (subst (assoc 2 data) (assoc 2 prefix) prefix)
          prefix (subst (assoc 70 data) (assoc 70 prefix) prefix))
    (if (not (entmod (append prefix tail '((98 . 0))))) (progn (princ "No se pudo aplicar el patron master") (exit)))
    (vla-put-Layer hatch "0") (vla-put-Color hatch 8)
    (vla-Evaluate hatch)
    (foreach boundary boundaries (vla-Delete boundary) (setq created (vl-remove boundary created)))
    (vla-Delete sample) (setq created (vl-remove sample created)))
  (setq doc (vla-get-ActiveDocument (vlax-get-acad-object)) ms (vla-get-ModelSpace doc))
  (cond
    ((/= (getvar "INSUNITS") 6) (se:finish "error" "Estratigrafia requiere metros (INSUNITS=6)."))
    ((= (getvar "CVPORT") 1) (se:finish "error" "Activa Model antes de insertar."))
    ((/= 0 (logand 5 (cdr (assoc 70 (tblsearch "LAYER" "0")))) ) (se:finish "error" "Desbloquea y descongela la capa 0."))
    (T
      (se:scale)
      (setq db (se:dbx))
      (if (not db) (progn (setq result "No se pudo abrir el master instalado en lectura") (exit)))
      (vla-Open db MASTER_PATH)
      ;; Validate every required pattern before prompting or creating entities.
      (foreach obj (list REQUIRED_PATTERNS) (se:source obj))
      (vla-Item (vla-get-TextStyles db) "RomanD")
      (setq base (getpoint "\\nPunto superior izquierdo de la estratigrafia: "))
      (if base
        (progn
          (se:scale)
          (setq base (trans base 1 0) oldecho (getvar "CMDECHO"))
          (vla-StartUndoMark doc) (setq undo T) (setvar "CMDECHO" 0)
          (if (not (tblsearch "STYLE" "RomanD"))
            (progn (setq arr (vlax-make-safearray vlax-vbObject '(0 . 0)))
              (vlax-safearray-put-element arr 0 (vla-Item (vla-get-TextStyles db) "RomanD"))
              (vla-CopyObjects db arr (vla-get-TextStyles doc))))
          SCENE_BODY
          (setq grp (vla-Add (vla-get-Groups doc) "GROUP_NAME"))
          (setq arr (vlax-make-safearray vlax-vbObject (cons 0 (1- (length created)))))
          (vlax-safearray-fill arr (reverse created)) (vla-AppendItems grp arr)
          (vla-EndUndoMark doc) (setq undo nil) (setvar "CMDECHO" oldecho)
          (vlax-release-object db) (setq db nil) (vla-Regen doc 1)
          (se:finish "ok" (strcat "Estratigrafia insertada a profundidad real. Escala anotativa: " scale-name ". Texto: 2.5 mm en papel. Valores oficiales conservados.")))
        (progn (vlax-release-object db) (setq db nil) (se:finish "cancelled" "Insercion cancelada sin elegir un punto.")))))
  (princ))
'''.replace('EXPECTED_SCALE', format(annotation_scale, '.17g')).replace('EXPECTED_NAME', lisp_string(scale_name) if scale_name else 'nil').replace('MASTER_PATH', master).replace('REQUIRED_PATTERNS', patterns).replace('SCENE_BODY', body).replace('GROUP_NAME', 'SINCAL_ESTRAT_'+uuid.uuid4().hex)
