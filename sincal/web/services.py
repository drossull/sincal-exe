"""Desktop operations exposed as a finite, token-protected API, not a shell."""
from dataclasses import asdict
import json
import hashlib
import math
import os
from pathlib import Path
import subprocess
import shutil
import sys
import threading
import time
import uuid

from .files import Files, rename_plan, apply_rename
from .jobs import Jobs, Cancelled
from .cad_connection import connection_status
from .rebar import (
    domain,
    defaults,
    from_project,
    resolve_assistant_element,
    summarize_element_detection,
    reference_sequence,
    drawing_units_per_m,
    reference_candidate,
    wing_mark_conflicts,
)

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = {
    'BV': 'Bloquea los viewports del layout activo.',
    'DL2': 'Elimina las presentaciones Layout2 y A1 si existen.',
    'P0': 'Pega el portapapeles como bloque en 0,0,0.',
    'PURGEALL': 'Limpia elementos y escalas no utilizados. Guarda una copia antes.',
    'SETUP-A1': 'Prepara el formato A1 del dibujo.',
    'STO': 'Establece la altura de los estilos de texto en cero.',
    'W08': 'Aplica Width Factor 0.8 a los estilos de texto.',
    'ZE': 'Zoom a la extensión del dibujo.',
    'PLOTYA': 'Ejecuta el ploteo configurado en el dibujo.',
    'VPTOGGLE': 'Alterna la visualización de la capa Viewport layer.',
    'LAYORIGIN': 'Corrige el origen de presentación con área de ploteo Layout.',
}


class Services:
    def __init__(self, directory):
        self.directory = directory
        self.files = Files()
        self.jobs = Jobs(directory / 'logs')
        self.runtime = directory / 'operations'
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.plans = {}
        self.artifacts = {}
        self.detections = {}
        self.property_snapshots = {}
        self.revision_snapshots = {}
        self.revision_editor_snapshots = {}
        self.cad_lock = threading.Lock()
        self.shell_selection = None
        self.lock = threading.RLock()
        self.resource_lock = threading.RLock()
        self.resource_status_cache = None
        self.resource_status_checked = 0
        self.resource_state_signature = None
        self.clean_runtime()

    def clean_runtime(self):
        root = self.runtime.resolve()
        for path in root.iterdir():
            if (path.is_symlink() or len(path.stem) != 32 or any(c not in '0123456789abcdef' for c in path.stem)
                    or time.time() - path.stat().st_mtime < 7 * 86400 or path.resolve().parent != root):
                continue
            if path.is_dir():
                shutil.rmtree(path)
            elif path.suffix in ('.zip', '.png'):
                path.unlink()

    def remember(self, collection, value):
        with self.lock:
            if len(collection) >= 100:
                del collection[next(iter(collection))]
            key = uuid.uuid4().hex
            collection[key] = value
        return key

    def artifact(self, path, mime):
        return {'artifact': self.remember(self.artifacts, (path, mime)), 'name': path.name}

    def run_worker(self, job, request, timeout=195):
        if os.name != 'nt':
            raise ValueError('El proceso CAD requiere Windows.')
        job.check()
        folder = self.runtime / job.id
        folder.mkdir(exist_ok=True)
        request.update(marker=str(folder / 'done.txt'), token=uuid.uuid4().hex)
        (folder / 'result.json').unlink(missing_ok=True)
        (folder / 'progress.json').unlink(missing_ok=True)
        (folder / 'request.json').write_text(json.dumps(request), encoding='utf-8')
        command = [sys.executable, '--sincal-cad-worker'] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'sincal.web.cad_worker']
        process = subprocess.Popen([*command, str(folder / 'request.json')],
                                   cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8', creationflags=subprocess.CREATE_NO_WINDOW)
        start = time.monotonic()
        previous_progress = None
        try:
            while process.poll() is None:
                progress_file = folder / 'progress.json'
                if progress_file.exists():
                    try:
                        progress = json.loads(progress_file.read_text(encoding='utf-8'))
                        if progress != previous_progress:
                            job.update(progress['message'], progress['progress'])
                            previous_progress = progress
                    except (OSError, ValueError, KeyError):
                        pass
                if time.monotonic() - start > timeout or job.cancelled.is_set():
                    process.kill()  # Only our isolated worker, NEVER CAD.
                    process.communicate()
                    raise RuntimeError('Se dejó de esperar a CAD. La orden podría continuar; revisa CAD antes de repetir. No se cerró ni se guardó el dibujo.')
                time.sleep(.2)
            stdout, stderr = process.communicate()
            try:
                result_file = folder / 'result.json'
                result = json.loads(result_file.read_text(encoding='utf-8') if result_file.exists() else stdout)
            except ValueError as error:
                raise RuntimeError('El proceso CAD no devolvió un resultado válido. Revisa CAD; no se reenvió la orden.') from error
            if not result.get('ok'):
                if result.get('details'):
                    job.update(result['details'])
                raise RuntimeError(result.get('error', 'Error CAD'))
            job.update(result['result']['message'])
            return result['result']
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def cad(self, job, expected, command, metres=False, candidate=None, scope='active', completion=None, clipboard=False,
            reference_mode=False, focus=False):
        if not isinstance(expected, dict) or expected.get('status') != 'ready' or not expected.get('instance'):
            raise ValueError('Comprueba y confirma el dibujo de destino antes de enviar.')
        if not self.cad_lock.acquire(blocking=False):
            raise ValueError('Hay otra operación CAD en curso.')
        try:
            job.update('Preparando envío a los destinos confirmados. Si pide un punto, selecciónalo en CAD.')
            count = len(expected.get('documents', [])) if scope == 'all' else 1
            return self.run_worker(job, dict(expected=expected, command=command, metres=metres, candidate=candidate, scope=scope, completion=completion, clipboard=clipboard,
                                             reference_mode=reference_mode, focus=focus),
                                   timeout=min(3600, max(195, count * 195)))
        finally:
            self.cad_lock.release()

    def lisp(self, job, source):
        folder = self.runtime / job.id
        folder.mkdir(exist_ok=True)
        path = folder / 'operation.lsp'
        path.write_text(source, encoding='utf-8')
        return str(path).replace('\\', '/')

    def operation(self, operation, payload):
        handlers = {'sync-check': self.sync_check, 'sync-apply': self.sync_apply,
                    'diagnostics': self.diagnostics, 'rename': self.rename,
                    'convert': self.convert, 'location': self.location,
                    'location-render': self.location_render, 'prospect': self.prospect,
                    'stratigraphy': self.stratigraphy, 'cad-stratigraphy': self.stratigraphy_insert,
                    'cad-command': self.command, 'cad-detect': self.detect,
                    'cad-prepare-layers': self.prepare_rebar_layers,
                    'cad-detect-element': self.detect_rebar_element,
                    'cad-rebar': self.rebar, 'cad-profile': self.profile,
                    'cad-prepare': self.prepare, 'cad-crossbeam': self.crossbeam,
                    'engines': self.engines, 'engine-select': self.engine_select,
                    'shell-batch': self.shell_batch,
                    'dwgprops-read': self.properties_read, 'dwgprops-write': self.properties_write,
                    'revision-read': self.revisions_read, 'revision-write': self.revisions_write,
                    'revision-editor-read': self.revision_editor_read, 'revision-editor-write': self.revision_editor_write}
        if operation not in handlers:
            raise ValueError('Operación no permitida.')
        return self.jobs.submit(operation, lambda job: handlers[operation](job, payload))

    def sync_check(self, job, payload):
        from sincal.resources import check_resource_updates
        job.update('Consultando manifiesto de recursos. Requiere Internet.')
        with self.resource_lock:
            plan = check_resource_updates()
            self._remember_resource_status(plan)
        return {'plan': self.remember(self.plans, ('sync', plan)), **asdict(plan)}

    @staticmethod
    def _resource_state_signature():
        from sincal.resources import state_path, _cad_activation_pending_path
        signature = []
        for path in (state_path(), _cad_activation_pending_path()):
            try:
                stat = os.stat(path)
                signature.append((stat.st_mtime_ns, stat.st_size))
            except OSError:
                signature.append(None)
        return tuple(signature)

    def _remember_resource_status(self, plan):
        self.resource_status_cache = {
            'available': True, 'source_commit': plan.source_commit,
            'tree_sha': plan.tree_sha, 'changed': len(plan.changed),
            'removed': len(plan.removed),
            'cad_activation_pending': plan.cad_activation_pending,
        }
        self.resource_state_signature = self._resource_state_signature()
        self.resource_status_checked = time.monotonic()

    def resource_status(self):
        """Check only publication metadata between revisions; never touch CAD."""
        from sincal.resources import check_resource_updates, distribution_manifest_revision
        with self.resource_lock:
            signature = self._resource_state_signature()
            unchanged = signature == self.resource_state_signature
            cached = self.resource_status_cache
            if cached and unchanged and time.monotonic() - self.resource_status_checked < 60:
                return dict(cached)
            try:
                revision = distribution_manifest_revision()
                if not cached or not unchanged or revision != cached['source_commit']:
                    # Remember only the revision actually represented by this plan.
                    # The publication may advance after the lightweight request.
                    self._remember_resource_status(check_resource_updates())
                else:
                    self.resource_status_checked = time.monotonic()
                return dict(self.resource_status_cache)
            except Exception:
                # Automatic checks stay quiet offline; manual sync-check reports errors.
                return {'available': False}

    def properties_read(self, job, payload):
        from sincal.cad.dwgprops import process_file, CadUnavailable, CadBatch
        if payload.get('folder') and payload.get('files'):
            raise ValueError('Selecciona archivos o una carpeta, no ambos.')
        if payload.get('folder'):
            folder = self.files.get(payload.get('folder'), 'folder')
            paths = sorted((p for p in folder.iterdir() if p.suffix.lower() == '.dwg' and p.is_file() and not p.is_symlink()), key=lambda p: p.name.casefold())
        else:
            keys = payload.get('files')
            if not isinstance(keys, list) or not 1 <= len(keys) <= 500 or not all(isinstance(k, str) for k in keys):
                raise ValueError('Selecciona entre 1 y 500 archivos DWG.')
            paths = list(dict.fromkeys(self.files.get(key, 'dwg') for key in keys))
        engine = payload.get('engine')
        options = {'engine': engine} if engine else {}
        if not 1 <= len(paths) <= 500:
            raise ValueError('Selecciona una carpeta con entre 1 y 500 DWG, sin subcarpetas.')
        if not self.cad_lock.acquire(blocking=False):
            raise ValueError('Hay otra operación CAD en curso.')
        rows, snapshots = [], {}
        batch = CadBatch(self.runtime / job.id, engine)
        options['worker'] = batch
        try:
            for index, path in enumerate(paths):
                if job.cancelled.is_set():
                    break
                job.update(f'Leyendo propiedades · {path.name}', index * 100 / len(paths))
                key = uuid.uuid4().hex
                try:
                    value = process_file(path, self.runtime / job.id / key, **options)
                    snapshots[key] = {'path': path, 'engine': engine, **value}
                    rows.append({'id': key, 'name': path.name, 'properties': value['properties']})
                except Exception as error:
                    rows.append({'name': path.name, 'error': str(error)})
                    job.update(f'{path.name}: {error}')
                    if isinstance(error, CadUnavailable):
                        rows.extend({'name': rest.name, 'error': 'No leído: AutoCAD dejó de responder.'} for rest in paths[index + 1:])
                        break
            snapshot = self.remember(self.property_snapshots, snapshots)
            return {'snapshot': snapshot, 'files': rows, 'cancelled': job.cancelled.is_set()}
        finally:
            try:
                batch.close()
            finally:
                self.cad_lock.release()

    def revisions_read(self, job, payload):
        from .revisions import read
        return read(self, job, payload)

    def revision_editor_read(self, job, payload):
        from .revision_editor import read
        return read(self, job, payload)

    def revision_editor_write(self, job, payload):
        from .revision_editor import write
        return write(self, job, payload)

    def revisions_write(self, job, payload):
        from .revisions import write
        return write(self, job, payload)

    def properties_write(self, job, payload):
        from sincal.cad.dwgprops import process_file, changeset, CadUnavailable, CadBatch
        if payload.get('confirm') is not True:
            raise ValueError('Confirma el guardado de los DWG seleccionados.')
        with self.lock:
            snapshot = self.property_snapshots.get(payload.get('snapshot'))
            ids = payload.get('ids')
            if not snapshot or not isinstance(ids, list) or not ids or any(not isinstance(key, str) or key not in snapshot for key in ids):
                raise ValueError('Vuelve a leer y seleccionar los DWG.')
            selected = [(key, dict(snapshot[key])) for key in dict.fromkeys(ids)]
        changes = changeset(payload.get('changes'))
        if not self.cad_lock.acquire(blocking=False):
            raise ValueError('Hay otra operación CAD en curso.')
        rows = []
        batch = CadBatch(self.runtime / job.id, selected[0][1].get('engine'))
        try:
            for index, (key, item) in enumerate(selected):
                if job.cancelled.is_set():
                    break
                path = item['path']
                job.update(f'Guardando propiedades · {path.name}', index * 100 / len(selected))
                try:
                    options = {'engine': item['engine']} if item.get('engine') else {}
                    result = process_file(path, self.runtime / job.id / key, changes, item['fingerprint'],
                                          worker=batch, known_properties=item['properties'], **options)
                    with self.lock:
                        snapshot[key] = {'path': path, 'engine': item.get('engine'), **result}
                    status = 'Sin cambios' if result.get('unchanged') else 'Guardado'
                    rows.append({'id': key, 'name': path.name, 'status': status, **result})
                    job.update(f'{path.name}: sin cambios; no se reescribió.' if result.get('unchanged')
                               else f'{path.name}: guardado con respaldo {result["backup"]}')
                except Exception as error:
                    rows.append({'id': key, 'name': path.name, 'status': 'No guardado', 'error': str(error)})
                    job.update(f'{path.name}: {error}')
                    if isinstance(error, CadUnavailable):
                        rows.extend({'id': rest_key, 'name': rest['path'].name, 'status': 'No guardado', 'error': 'No procesado: AutoCAD dejó de responder.'} for rest_key, rest in selected[index + 1:])
                        break
            return {'files': rows, 'cancelled': job.cancelled.is_set()}
        finally:
            try:
                batch.close()
            finally:
                self.cad_lock.release()

    def shell_batch(self, job, payload):
        from sincal.cad.batch import execute
        if not self.shell_selection or payload.get('confirm') is not True:
            raise ValueError('No hay una selección confirmada del Explorador.')
        with self.cad_lock:
            return execute(job, self.shell_selection, payload.get('overwrite', False), self.runtime)

    def sync_apply(self, job, payload):
        from sincal.resources import apply_resource_updates, check_resource_updates, materialize_cad_resources
        with self.lock:
            item = self.plans.pop(payload.get('plan'), None)
        if not item or item[0] != 'sync':
            raise ValueError('Vuelve a comprobar las actualizaciones.')
        job.check()
        with self.resource_lock:
            try:
                job.update('Comprobando que la publicación seleccionada siga vigente.')
                fresh = check_resource_updates()
                if fresh.tree_sha != item[1].tree_sha:
                    raise ValueError('Hay una publicación más reciente. Vuelve a comprobar las actualizaciones.')
                job.check()
                job.update('Descargando y verificando recursos; espera a que termine esta etapa.')
                result = apply_resource_updates(fresh)
                job.update('Preparando carga automática de los comandos CAD actualizados.')
                materialize_cad_resources()
            finally:
                self.resource_status_cache = None
        return {**asdict(result), 'message':
                'Recursos y carga automática actualizados. Abre un dibujo nuevo o reinicia CAD para cargar los comandos.'}

    def prepare(self, job, payload):
        if payload.get('confirm') is not True:
            raise ValueError('Confirma la modificación de rutas CAD de tu usuario.')
        from sincal.resources import materialize_cad_resources
        from sincal.cad.integration import registrar_ruta_cad_usuario, registrar_scripts_en_path
        job.check()
        with self.resource_lock:
            try:
                paths = materialize_cad_resources()
                changes = registrar_ruta_cad_usuario()
                registrar_scripts_en_path()
            finally:
                self.resource_status_cache = None
        return {'resources': list(paths), 'changes': list(changes), 'message': 'Reinicia CAD para cargar la integración.'}

    def diagnostics(self, job, payload):
        from sincal.diagnostics import create_diagnostic_bundle, format_summary
        destination = self.runtime / f'{job.id}.zip'
        job.update('Comprobando entorno y reuniendo diagnóstico redactado.')
        path, report = create_diagnostic_bundle(str(destination), description=str(payload.get('description', ''))[:2000])
        return {'summary': format_summary(report), **self.artifact(Path(path), 'application/zip')}

    def engines(self, job, payload):
        from sincal.cad.engine import discover_cad_engines, load_engine_state
        candidates = discover_cad_engines()
        selected = load_engine_state()
        return {'engines': [dict(id=self.remember(self.plans, ('engine', engine)), **engine.to_dict()) for engine in candidates],
                'selected': selected.to_dict() if selected else None}

    def engine_select(self, job, payload):
        from sincal.cad.engine import save_engine_selection
        item = self.plans.get(payload.get('id'))
        if not item or item[0] != 'engine':
            raise ValueError('Vuelve a detectar los motores instalados.')
        return save_engine_selection(item[1]).to_dict()

    def plan_rename(self, payload):
        folder = self.files.get(payload.get('folder'), 'folder')
        changes = rename_plan(folder, payload.get('search'), payload.get('replacement'))
        return {'plan': self.remember(self.plans, ('rename', folder, changes)), 'changes': changes}

    def rename(self, job, payload):
        with self.lock:
            plan = self.plans.pop(payload.get('plan'), None)
        if not plan or plan[0] != 'rename':
            raise ValueError('Genera una nueva vista previa de renombrado.')
        return apply_rename(plan[1], plan[2], job)

    def convert(self, job, payload):
        status = connection_status()
        if status.get('status') != 'disconnected':
            raise ValueError('Cierra AutoCAD y ZWCAD antes de convertir para garantizar que solo se use una instancia temporal.')
        sources = [self.files.get(key, 'dxf') for key in payload.get('files', [])]
        folder = self.files.get(payload.get('folder'), 'folder')
        engine = payload.get('engine')
        if not sources or len(sources) > 100 or engine not in ('AutoCAD', 'ZWCAD'):
            raise ValueError('Selecciona de 1 a 100 DXF y un motor CAD.')
        destinations = [folder / (source.stem + '.dwg') for source in sources]
        if len({str(p).casefold() for p in destinations}) != len(destinations) or any(p.exists() for p in destinations):
            raise ValueError('Hay destinos repetidos o existentes; elige una carpeta de salida vacía.')
        if not self.cad_lock.acquire(blocking=False):
            raise ValueError('Hay una operación CAD en curso.')
        try:
            done = []
            for index, (source, destination) in enumerate(zip(sources, destinations)):
                job.check()
                job.update(f'Convirtiendo {source.name}', index * 100 / len(sources))
                done.append(self.run_worker(job, dict(operation='convert', engine=engine,
                                                      source=str(source), destination=str(destination)), timeout=180))
            return {'files': done}
        finally:
            self.cad_lock.release()

    def location(self, job, payload):
        from sincal.ui.tabs.ubicacion import _leer_kml_desde_kmz, _parsear_kml_puntos
        path = self.files.get(payload.get('file'), 'location')
        if path.stat().st_size > 10 * 1024 * 1024:
            raise ValueError('El límite del KML/KMZ es 10 MB.')
        raw = _leer_kml_desde_kmz(str(path))[0] if path.suffix.lower() == '.kmz' else path.read_bytes()
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('KML con entidades XML no admitidas.')
        points, ignored = _parsear_kml_puntos(raw)
        return {'points': points, 'ignored': ignored}

    @staticmethod
    def maps():
        from sincal.runtime import ruta_recurso
        from sincal.ui.tabs.ubicacion import TabUbicacion
        path = Path(ruta_recurso('mapas', 'mapas_calibrados.json'))
        return {name: config for name, config in json.loads(path.read_text(encoding='utf-8')).items()
                if TabUbicacion.mapa_esta_calibrado(config)}

    def location_render(self, job, payload):
        from PIL import Image, ImageDraw
        from sincal.resources import ensure_resource_available
        config = self.maps().get(payload.get('map'))
        if not config:
            raise ValueError('Mapa desconocido.')
        lat, lon = map(float, payload['point'])
        dx, dy = float(payload.get('dx', 0)), float(payload.get('dy', 0))
        if not all(map(math.isfinite, (lat, lon, dx, dy))) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Coordenadas no válidas.')
        job.update('Preparando mapa. Si falta, se descargará el recurso verificado.')
        path = ensure_resource_available('mapas/' + Path(config['archivo']).name)
        job.check()
        (lat1, lon1), (lat2, lon2) = config['pt1_geo'], config['pt2_geo']
        (x1, y1), (x2, y2) = config['pt1_pixel'], config['pt2_pixel']
        x = x1 + (lon - lon1) * (x2 - x1) / (lon2 - lon1) + dx + config.get('ajuste_x', 0)
        y = y1 + (lat - lat1) * (y2 - y1) / (lat2 - lat1) + dy + config.get('ajuste_y', 0)
        with Image.open(path) as source:
            if not (0 <= x < source.width and 0 <= y < source.height):
                raise ValueError('El punto queda fuera del mapa seleccionado.')
            image = source.convert('RGB')
        draw = ImageDraw.Draw(image)
        draw.ellipse((x-15, y-15, x+15, y+15), fill='black', width=4)
        draw.ellipse((x-4, y-4, x+4, y+4), fill='red')
        output = self.runtime / f'{job.id}.png'
        image.save(output)
        return self.artifact(output, 'image/png')

    def prospect(self, job, payload):
        from sincal.prospecciones import read_report
        from sincal.prospecciones_ocr import ImportCancelled
        path = self.files.get(payload.get('file'), 'report')
        if path.stat().st_size > 100 * 1024 * 1024:
            raise ValueError('Informe demasiado grande (máximo 100 MB).')
        def progress(*args):
            job.update(' · '.join(map(str, args)))
        try:
            report = read_report(str(path), ocr=True, exhaustive=payload.get('exhaustive') is True,
                                 progress=progress, cancel=job.cancelled)
        except ImportCancelled as error:
            raise Cancelled(str(error)) from error
        job.check()
        return self.describe_report(report)

    def stratigraphy(self, job, payload):
        from sincal.stratigraphy import read_report
        from sincal.prospecciones_ocr import ImportCancelled
        ids = payload.get('files', [payload.get('file')])
        if not isinstance(ids, list) or not 1 <= len(ids) <= 10 or any(not isinstance(k, str) for k in ids):
            raise ValueError('Selecciona entre 1 y 10 informes.')
        paths = [self.files.get(k, 'report') for k in dict.fromkeys(ids)]
        reports = []
        try:
            for path in paths:
                job.check()
                report = read_report(path, progress=job.update, cancel=job.cancelled)
                reports.append(report)
        except ImportCancelled as error:
            raise Cancelled(str(error)) from error
        job.check()
        if 'files' in payload:
            return {'reports': [r.to_dict() for r in reports]}
        return {'report': report.to_dict(), **self.describe_stratigraphy(report)}

    @staticmethod
    def describe_stratigraphy(report, include_table=False, annotation_scale=10.0, *, output_mode='full'):
        from sincal.cad.stratigraphy import stratigraphy_scene, output_mode_value
        from sincal.stratigraphy_hatches import HATCHES
        from sincal.stratigraphy_patterns import PATTERNS
        from sincal.stratigraphy import DRAWING_FORMATS
        output_mode = output_mode_value(output_mode)
        hatches = {key: dict(value, lines=PATTERNS[value['pattern']]) for key, value in HATCHES.items()}
        def preview_scene(hole):
            try:
                return stratigraphy_scene(hole, include_table, annotation_scale, output_mode=output_mode, preview=True)
            except ValueError:
                if not hole.errors():
                    raise
                return None
        return {'hatches': hatches, 'checks': [dict(key=h.key, errors=h.errors(), warnings=h.audit(),
                format=dict(id=h.drawing_format, **DRAWING_FORMATS.get(h.drawing_format, {'label':'No reconocido', 'description':'No se puede insertar.'})),
                scene=preview_scene(h)) for h in report.boreholes]}

    def stratigraphy_insert(self, job, payload):
        from sincal.stratigraphy import StratigraphyReport
        from sincal.cad.stratigraphy import build_stratigraphy_lisp
        from sincal.runtime import ruta_recurso_instalado
        report = StratigraphyReport.from_dict(payload.get('report'))
        hole = next((h for h in report.boreholes if h.key == payload.get('key')), None)
        if not hole or hole.errors() or not hole.ready_to_insert:
            raise ValueError('Coteja las tablas, profundidades, discrepancias y hatch antes de insertar.')
        # This module is validated against the master's bundled version. A stale
        # downloadable override must not shadow the newly installed master.
        master = ruta_recurso_instalado('masters', 'FORMATOS ANOTATIVOS ACAD_2025.dwg')
        expected = payload.get('expected') or {}
        scale = expected.get('active', {}).get('annotation_scale') or {}
        if not isinstance(scale.get('name'), str) or not scale['name']:
            raise ValueError('Comprueba la escala anotativa activa de CAD antes de insertar.')
        path = self.lisp(job, build_stratigraphy_lisp(hole, master, payload.get('table') is True,
                                                   scale.get('value'), scale['name'], output_mode=payload.get('output_mode', 'full')))
        return self.cad(job, payload.get('expected'), f'(progn (load "{path}") (c:SINCAL-ESTRATIGRAFIA))\n', True, completion='stratigraphy-v1')

    @staticmethod
    def describe_report(report, annotation_scale=10.0):
        from sincal.cad.prospecciones import profile_scene
        return {'report': report.to_dict(), 'checks': [dict(key=p.key, errors=p.errors(), warnings=p.warnings(),
            scene=profile_scene(p, False, annotation_scale) if not p.errors() else []) for p in report.profiles]}

    def command(self, job, payload):
        from sincal.cad.commands import normalizar_comando_cad_autonomo
        command = normalizar_comando_cad_autonomo(payload.get('command'))
        canonical = command.upper().lstrip('_.')
        if canonical == 'STO':
            command = 'ST0'
            canonical = 'ST0'
        if command.upper().lstrip('_.') not in (*COMMANDS, 'ST0') and payload.get('autonomous') is not True:
            raise ValueError('Confirma que el comando personalizado no requiere interacción.')
        completion = None
        if canonical in (*COMMANDS, 'ST0'):
            from sincal.runtime import ruta_recurso_instalado
            from sincal.cad.prospecciones import lisp_string
            source = Path(ruta_recurso_instalado('lisps', canonical + '.lsp'))
            if not source.is_file():
                raise ValueError(f'Falta la rutina instalada de {canonical}. Repara la instalación de SINCAL.')
            command = f'(progn (load {lisp_string(source.as_posix())}) (c:{canonical}))'
            completion = 'live-v1'
        return self.cad(job, payload.get('expected'), command + '\n', scope='all' if payload.get('scope') == 'all' else 'active', completion=completion, clipboard=canonical == 'P0')

    def crossbeam(self, job, payload):
        from sincal.cad.crossbeam import build_crossbeam_lisp, build_crossbeam_detail_lisp
        from .rebar import number
        state = payload.get('state', {})
        quadrant = payload.get('quadrant')
        if quadrant not in ('EXT_IZQ', 'EXT_DER', 'INT_TOPE', 'INT_MACIZO', 'INT_VIGA'):
            raise ValueError('Cuadrante desconocido.')
        values = [number(state, key, low, high) for key, low, high in (
            ('recub', 0, 30), ('espesor', 1, 1000), ('esviaje', -89, 89),
            ('phi_ext', 12, 36), ('phi_horiz', 12, 36), ('phi_estr', 12, 36), ('largo_viga', 1, 1200))]
        if values[1] <= 2 * values[0] or any(value not in (12, 16, 18, 22, 25, 28, 32, 36) for value in values[3:6]):
            raise ValueError('Espesor/recubrimiento o diámetro no válido.')
        if payload.get('detail'):
            count = number(state, 'cant_trav', 1, 100)
            if int(count) != count:
                raise ValueError('La cantidad debe ser entera.')
            source = build_crossbeam_detail_lisp(quadrant, *values, int(count))
            command = 'SINCAL-DESPIECE-TRAV'
        else:
            source = build_crossbeam_lisp(quadrant, *values)
            command = 'SINCAL-TRAVESANO'
        path = self.lisp(job, source)
        signature = hashlib.sha256(json.dumps([quadrant, state], sort_keys=True).encode()).hexdigest()
        if payload.get('detail'):
            guard = f'(if (or (not (boundp \'*SINCAL_WEB_TRAV_SIGNATURE*)) (/= *SINCAL_WEB_TRAV_SIGNATURE* "{signature}")) (progn (alert "Genere este cuadrante con estos parametros antes de pedir su despiece.") (exit))) '
            order = f'(progn {guard}(load "{path}") (c:{command}))\n'
        else:
            order = f'(progn (setq *SINCAL_TRAV_HANDLE* nil *SINCAL_WEB_TRAV_SIGNATURE* "{signature}") (load "{path}") (c:{command}))\n'
        return self.cad(job, payload.get('expected'), order, True)

    def detect(self, job, payload):
        from sincal.cad.armaduras_workflow import build_moldaje_scan_lisp
        from sincal.cad.moldajes import parse_moldaje_detection
        from sincal.rebar.model import CAPAS_ZAPATA
        folder = self.runtime / job.id
        folder.mkdir(exist_ok=True)
        output = folder / 'moldajes.txt'
        path = self.lisp(job, build_moldaje_scan_lisp(str(output), CAPAS_ZAPATA))
        self.cad(job, payload.get('expected'), f'(progn (load "{path}") (c:SINCAL-ANALIZAR-MOLDAJES))\n', True)
        if not output.exists():
            raise ValueError('El detector no generó un resultado. Revisa CAD.')
        detection = parse_moldaje_detection(output.read_text(encoding='utf-8'))
        key = self.remember(self.detections, (payload['expected'], detection))
        return {'detection': key, **asdict(detection)}

    def prepare_rebar_layers(self, job, payload):
        from sincal.cad.armaduras_workflow import build_prepare_layers_lisp
        structure, instance, element = resolve_assistant_element(
            payload.get('project'), payload.get('structure_key'),
            payload.get('instance_key'), payload.get('element_key'),
        )
        if not element.layers:
            raise ValueError('Las capas de este elemento todavía no están definidas.')
        layers = list(element.layer_names)
        path = self.lisp(job, build_prepare_layers_lisp(layers))
        result = self.cad(
            job, payload.get('expected'),
            f'(progn (load "{path}") (c:SINCAL-PREPARAR-ARMADURAS))\n',
        )
        return {
            'message': result.get('message', 'Capas de moldaje preparadas en el dibujo activo.'),
            'structure_key': structure.key,
            'instance_key': instance.key,
            'element_key': element.key,
            'layers': layers,
        }

    def detect_rebar_element(self, job, payload):
        from sincal.cad.armaduras_workflow import build_moldaje_scan_lisp
        from sincal.cad.moldajes import MoldajeContext, parse_moldaje_detection
        if payload.get('interactive') is not True:
            raise ValueError('Confirma la selección manual de los moldajes del elemento.')
        structure, instance, element = resolve_assistant_element(
            payload.get('project'), payload.get('structure_key'),
            payload.get('instance_key'), payload.get('element_key'),
        )
        if not element.layers:
            raise ValueError('Las capas de este elemento todavía no están definidas.')
        folder = self.runtime / job.id
        folder.mkdir(exist_ok=True)
        output = folder / 'moldajes.txt'
        context = MoldajeContext(element.key, instance.key)
        source = build_moldaje_scan_lisp(
            str(output), element.layer_names, context=context, interactive=True,
        )
        path = self.lisp(job, source)
        self.cad(
            job, payload.get('expected'),
            f'(progn (load "{path}") (c:SINCAL-ANALIZAR-MOLDAJES))\n',
        )
        if not output.exists():
            raise ValueError('El detector no generó un resultado. Revisa CAD.')
        text = output.read_text(encoding='utf-8')
        selection = 'unknown'
        for line in text.splitlines():
            parts = [part.strip() for part in line.split('|')]
            if len(parts) == 3 and parts[0].upper() == 'META' and parts[1].upper() == 'SELECTION':
                selection = 'ok' if parts[2].upper() == 'OK' else 'cancelled'
                break
        detection = parse_moldaje_detection(
            text, allowed_layers=element.layer_names, context=context,
        )
        key = self.remember(self.detections, (payload['expected'], detection))
        summary = summarize_element_detection(element, detection, selection=selection)
        return {
            'detection': key,
            'structure_key': structure.key,
            'instance_key': instance.key,
            'element_key': element.key,
            'layers': list(element.layer_names),
            **summary,
        }

    def rebar(self, job, payload):
        from sincal.cad.zapata_views import build_zapata_lisp
        from sincal.cad.zapata_detail import build_zapata_detail_lisp
        from sincal.rebar.model import VISTAS_ZAPATA, build_zapata_schedule
        from sincal.runtime import ruta_recurso
        geometry, cover, rules = domain(payload['state'])
        schedule = build_zapata_schedule(geometry, cover, rules)
        if not schedule.is_valid:
            raise ValueError('Corrige las advertencias del cálculo antes de dibujar.')
        conflicts = wing_mark_conflicts(payload['state'], schedule)
        if conflicts:
            raise ValueError('Marcas de zapata reservadas por un ala: ' + ', '.join(conflicts) + '. Usa marcas únicas.')
        key = payload.get('abutment')
        if key not in ('entrada', 'salida'):
            raise ValueError('Estribo no válido.')
        master = ruta_recurso('masters', 'FORMATOS ANOTATIVOS ACAD_2025.dwg')
        if payload.get('selection_mode') == 'geometry':
            return self.rebar_from_references(job, payload, geometry, cover, rules, key, master)
        candidate = None
        if payload.get('view') == 'detail':
            expected = payload.get('expected')
            scale = drawing_units_per_m(expected, payload.get('drawing_units', 'auto'))
            source = build_zapata_detail_lisp(schedule, rules, geometry, key, master,
                                             drawing_units_per_m=scale)
            path = self.lisp(job, source)
            return self.cad(job, expected, f'(progn (load "{path}") (c:SINCAL-ZAPATA-DESPIECE))\n',
                            reference_mode=True, completion='live-v1', focus=True)
        else:
            detection = self.detections.get(payload.get('detection'))
            if not detection:
                raise ValueError('Detecta y confirma moldajes de este dibujo primero.')
            expected, result = detection
            candidate = next((c for c in result.candidates if c.handle == payload.get('handle') and c.is_valid), None)
            requested_view = payload.get('view')
            view = 'FF' if requested_view == 'EE' else requested_view
            if (view not in VISTAS_ZAPATA or not candidate
                    or candidate.layer != view + '_ZAP'
                    or (candidate.context.element and candidate.context.element != 'abutment.footing')
                    or (candidate.context.instance and candidate.context.instance != key)):
                raise ValueError('Selecciona un contorno válido para esa vista.')
            source = build_zapata_lisp(view, candidate, geometry, cover, rules, key, master)
            command = 'SINCAL-ZAPATA-GENERAR'
        path = self.lisp(job, source)
        return self.cad(job, expected, f'(progn (load "{path}") (c:{command}))\n', True,
                        asdict(candidate) if candidate else None)

    def rebar_from_references(self, job, payload, geometry, cover, rules, key, master):
        """Collect the footing reference for one view and insert its reinforcement."""
        from sincal.cad.moldajes import MoldajeContext
        from sincal.cad.selected_moldaje import build_selection_lisp, parse_selected_moldaje
        from sincal.cad.zapata_views import build_zapata_lisp
        project, view = payload.get('project'), payload.get('view')
        view = 'FF' if view == 'EE' else view
        selection_view = 'EE' if view == 'FF' else view
        sequence = reference_sequence(project, key, view, geometry=geometry)
        expected = payload.get('expected')
        scale = drawing_units_per_m(expected, payload.get('drawing_units', 'auto'))
        context = MoldajeContext('abutment', key, selection_view)
        folder = self.runtime / job.id
        folder.mkdir(exist_ok=True)
        output = folder / 'references.txt'
        output.unlink(missing_ok=True)
        source = build_selection_lisp(str(output), context, sequence)
        path = self.lisp(job, source)
        instructions = ('marca tres esquinas consecutivas de la zapata: superior izquierda, superior derecha e inferior derecha'
                        if sequence[0]['reference_mode'] == 'parallelogram'
                        else 'indica la esquina superior izquierda e inferior derecha de la zapata en CAD')
        job.update(f'Vista {selection_view}: {instructions}. Se selecciona únicamente la zapata.')
        self.cad(job, expected, f'(progn (load "{path}") (c:SINCAL-SELECCIONAR-MOLDAJE))\n',
                 reference_mode=True, focus=True)
        if not output.exists():
            raise ValueError('CAD no devolvió las referencias. No se insertaron armaduras.')
        result = parse_selected_moldaje(output.read_text(encoding='utf-8'), context)
        if result.selection == 'cancelled':
            return {'selection': 'cancelled', 'message': 'Selección cancelada. No se insertaron armaduras.'}
        if result.selection != 'ok' or result.error:
            raise ValueError(result.error or 'No se completaron las referencias.')
        if list(result.rectangles) != [item['key'] for item in sequence]:
            raise ValueError('La secuencia debe contener únicamente la zapata de esta vista. No se insertaron armaduras.')
        if result.reference_modes != {item['key']: item['reference_mode'] for item in sequence}:
            raise ValueError('La cantidad de esquinas no corresponde a esta vista. No se insertaron armaduras.')
        if result.insunits != expected.get('active', {}).get('insunits'):
            raise ValueError('Cambió la unidad declarada durante la selección. Vuelve a enviar la vista.')
        candidate = reference_candidate(result.rectangles['abutment.footing'], scale,
                                        MoldajeContext('abutment.footing', key, view), geometry, project,
                                        reference_mode=result.reference_modes['abutment.footing'])
        job.check()
        source = build_zapata_lisp(view, candidate, geometry, cover, rules, key, master,
                                  drawing_units_per_m=scale)
        path = self.lisp(job, source)
        inserted = self.cad(job, expected, f'(progn (load "{path}") (c:SINCAL-ZAPATA-GENERAR))\n',
                            reference_mode=True, completion='live-v1')
        references = {'instance': key, 'view': selection_view, 'drawing': expected,
                      'drawing_units_per_m': scale, 'rectangles': result.rectangles,
                      'reference_modes': result.reference_modes,
                      'generated': ['abutment.footing'],
                      'pending': []}
        return {**inserted, 'selection': 'ok', 'references': references,
                'references_count': len(result.rectangles)}

    def profile(self, job, payload):
        from sincal.prospecciones import VsReport
        from sincal.cad.prospecciones import build_profile_lisp
        report = VsReport.from_dict(payload['report'])
        profile = next((p for p in report.profiles if p.key == payload.get('key')), None)
        if not profile or profile.errors() or (profile.method == 'ocr' and not profile.reviewed):
            raise ValueError('Coteja el OCR y resuelve los errores antes de insertar.')
        expected = payload.get('expected') or {}
        scale = expected.get('active', {}).get('annotation_scale') or {}
        if not scale.get('name') or scale.get('value') is None:
            raise ValueError('Comprueba la escala anotativa activa de CAD antes de insertar.')
        path = self.lisp(job, build_profile_lisp(profile, payload.get('table') is not False, scale['value'], scale['name']))
        return self.cad(job, expected, f'(progn (load "{path}") (c:SINCAL-PROSPECCIONES))\n', True, completion='profile-v1')
