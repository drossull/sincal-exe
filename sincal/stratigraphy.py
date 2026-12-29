"""Borehole records: published intervals, recovery and SPT are distinct data.

The VISAN summary adapter reads tables, never digitizes curves or recalculates
official numbers. Unrecognized reports fail closed, rather than inventing soil.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
from pathlib import Path
import re

from sincal.prospecciones import normalized, number
from sincal.prospecciones_ocr import ImportCancelled, evidence_png
from sincal.stratigraphy_hatches import HATCHES

NUM = r'\d+(?:[.,]\d+)?'
DRILL = re.compile(rf'^\s*({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s+(.+)$')
SPT = re.compile(
    rf'^\s*(?:(?:0[1-9]|[12]\d|3[01])-(?:0[1-9]|1[0-2])-\d{{4}}\s+)?'
    rf'(\d+)\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s+(.+)$')
MATERIALS = (*HATCHES, 'sin_asignar')
DRAWING_FORMATS = {
    'geotecnia-chile-v1': {'label': 'Geotecnia Chile · registro estratigráfico',
        'description': 'Horizontes y ensayos publicados. Recuperación no publicada; no se representa como cero.'},
    'visan-summary-v1': {'label': 'VISAN · resumen de perforación',
                         'description': 'Estratos por intervalo, recuperación porcentual y NSPT puntual.'},
    'octay-intervals-v1': {'label': 'Puerto Octay · ensayos por intervalo',
                          'description': 'NSPT azul por intervalo, descripciones de muestras y recuperación en un panel separado. Sin correcciones calculadas.'},
    'cdi-spt-v1': {'label': 'CDI · registro SPT y horizontes',
                   'description': 'Horizontes publicados, NSPT por tramo y recuperación independiente. R es rechazo; no se extrapolan horizontes ni se rellenan ensayos faltantes.'},
}
SAMPLE_DESCRIPTION_WARNING = 'Hay muestras sin descripción recuperada. Vuelve a cargar el PDF original si abriste un reconocimiento antiguo; no se inventan descripciones.'


def material(description):
    text = normalized(re.sub(r'^SPT\s*N[º°o.]?\s*\d+\s*:\s*', '', description, flags=re.I))
    if 'hormigon' in text:
        return 'hormigon'
    if text.startswith('suelo vegetal'):
        return 'vegetal'
    for word in MATERIALS[:-1]:
        if text.startswith(word):
            return word
    return 'sin_asignar'


@dataclass
class Interval:
    start: str
    end: str
    drilled: str
    recovered: str
    recovery: str
    description: str
    page: int
    material: str = 'sin_asignar'

    @property
    def inclusions(self):
        """Explicit inclusions only; no soil classification or inferred amounts."""
        text = normalized(self.description)
        return [name for name, term in [('bolones', r'\bbolon(?:es)?\b'), ('bloque', r'\bbloques?\b'),
                                       ('clastos', r'\bclastos?\b'), ('cementacion', r'\bcementacion\b')]
                if name != self.material and re.search(term, text)]


@dataclass
class Spt:
    index: int
    start: str
    end: str
    driven: str
    recovered: str
    n1: str
    n2: str
    n3: str
    nspt: str
    page: int
    recovered_unit: str = 'm'
    sample_number: str = ''
    sample_length: str = ''  # Published LONG. (cm); not labelled recovery in CDI.
    tool: str = ''
    mechanism: str = ''

    @property
    def refusal(self):
        return self.nspt.upper().startswith('R')


@dataclass
class VsBand:
    start: str
    end: str
    low: str
    high: str
    page: int
    profile: str
    table_page: int

    @property
    def label(self):
        value = self.low if self.low == self.high else f'{self.low} - {self.high}'
        return f'Vs = {value} m/s'


@dataclass
class Horizon:
    index: int
    start: str
    end: str
    thickness: str
    description: str
    page: int
    material: str = 'sin_asignar'

    @property
    def inclusions(self):
        # Negated cementation in this format must not produce a cement hatch.
        text = normalized(self.description)
        return ['bolones'] if re.search(r'presencia de bolones', text) and not re.search(r'(?:sin|no hay) presencia de bolones', text) else []


@dataclass
class Sample:
    index: int
    start: str
    end: str
    method: str
    recovered: str  # Published centimetres, not silently converted to metres.
    recovery: str
    page: int
    description: str = ''


@dataclass
class DrillingRecord:
    """CDI recovery rows are independent of soil horizons and SPT samples."""
    start: str
    end: str
    drilled: str
    recovered: str
    recovery: str
    pressure: str
    page: int


@dataclass
class Borehole:
    key: str
    name: str
    intervals: list[Interval] = field(default_factory=list)
    tests: list[Spt] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    extraction_errors: list[str] = field(default_factory=list)
    reviewed: bool = False
    method: str = 'text'
    vs_bands: list[VsBand] = field(default_factory=list)
    horizons: list[Horizon] = field(default_factory=list)
    samples: list[Sample] = field(default_factory=list)
    water_depth: str = ''
    water_page: int = 0
    reviewed_format: str = ''
    drilling_records: list[DrillingRecord] = field(default_factory=list)
    study_info: dict = field(default_factory=dict)
    source_format: str = ''

    @property
    def drawing_format(self):
        # Recognized data structure, never the filename or a client-supplied label.
        if self.source_format == 'geotecnia-chile-v1':
            return self.source_format if self.horizons and not (self.intervals or self.samples or self.drilling_records) else ''
        if self.drilling_records:
            return 'cdi-spt-v1' if self.horizons and not (self.intervals or self.samples) else ''
        if self.horizons and self.samples and not self.intervals:
            return 'octay-intervals-v1'
        if self.intervals and not (self.horizons or self.samples):
            return 'visan-summary-v1'
        return ''

    @property
    def ready_to_insert(self):
        return self.reviewed and (self.drawing_format == 'visan-summary-v1' or
                                  self.reviewed_format == self.drawing_format != '')

    @property
    def strata(self):
        return self.horizons or self.intervals

    @property
    def recovery_rows(self):
        return self.drilling_records or self.samples or self.intervals

    def errors(self):
        result = list(self.extraction_errors)
        cdi = bool(self.drilling_records)
        geotecnia = self.source_format == 'geotecnia-chile-v1'
        if geotecnia and (self.intervals or self.samples or self.drilling_records):
            result.append('Geotecnia Chile sin recuperación no admite registros de recuperación.')
        if cdi and (self.intervals or self.samples):
            result.append('No se pueden mezclar registros CDI con intervalos VISAN o muestras Puerto Octay.')
        if self.intervals and (self.horizons or self.samples):
            result.append('No se pueden mezclar intervalos VISAN y registros de informes individuales en un mismo sondaje.')
        if not self.intervals and not self.horizons:
            result.append('No se reconocieron intervalos de perforación.')
        if not self.tests:
            result.append('No se reconoció la tabla NSPT; no se deduce de la recuperación.')
        previous = 0.0
        for i, row in enumerate(self.intervals, 1):
            try:
                a, b, drilled, recovered, recovery = map(number, (row.start, row.end, row.drilled, row.recovered, row.recovery))
                if not 0 <= a <= b <= 1000 or drilled < 0 or recovered < 0 or not 0 <= recovery <= 100:
                    raise ValueError()
                if abs(a - previous) > .011:
                    result.append(f'Intervalo {i}: vacío o solapamiento a {row.start} m; revisar fuente.')
                previous = b
                if b > a and row.material not in MATERIALS[:-1]:
                    result.append(f'Intervalo {i}: confirma el material y su hatch.')
            except (ValueError, TypeError):
                result.append(f'Intervalo {i}: magnitudes no válidas.')
        if self.horizons:
            previous = 0.0
            for i, row in enumerate(self.horizons, 1):
                try:
                    a, b = number(row.start), number(row.end)
                    if row.index != i or not 0 <= a < b <= 1000 or abs(a-previous) > .011 or (not (cdi and row.thickness == '') and number(row.thickness) <= 0):
                        raise ValueError()
                    previous = b
                    if row.material not in MATERIALS[:-1]:
                        result.append(f'Horizonte {i}: confirma el material y su hatch.')
                except (ValueError, TypeError):
                    result.append(f'Horizonte {i}: profundidad o espesor no válido/discontinuo.')
        if previous <= 0:
            result.append('El sondaje debe tener profundidad positiva.')
        sample_depth = 0.0
        for i, row in enumerate(self.samples, 1):
            try:
                a, b = number(row.start), number(row.end)
                if row.index != i or not 0 <= a <= b <= 1000 or abs(a-sample_depth) > .011 or number(row.recovered) < 0 or not 0 <= number(row.recovery) <= 100:
                    raise ValueError()
                sample_depth = b
            except (ValueError, TypeError):
                result.append(f'Muestra {i}: magnitudes no válidas o discontinuas.')
        if self.horizons and not (self.samples or self.drilling_records) and not geotecnia:
            result.append('No se reconoció el registro de recuperación de los partes diarios.')
        previous = max(previous, sample_depth)
        drill_end = 0.0
        for i, row in enumerate(self.drilling_records, 1):
            try:
                a, b, drilled, recovered, recovery = map(number, (row.start, row.end, row.drilled, row.recovered, row.recovery))
                if not 0 <= a <= b <= 1000 or a < drill_end-.001 or drilled < 0 or recovered < 0 or not 0 <= recovery <= 100:
                    raise ValueError()
                if row.pressure not in ('', '-') and number(row.pressure) < 0:
                    raise ValueError()
                drill_end = b
            except (ValueError, TypeError):
                result.append(f'Perforación CDI, fila {i}: magnitudes no válidas o solapadas.')
        previous = max(previous, drill_end)
        if self.water_depth:
            try:
                if not 0 <= number(self.water_depth) <= previous or not 1 <= self.water_page <= 2000:
                    raise ValueError()
            except (ValueError, TypeError):
                result.append('Profundidad de napa no válida.')
        vs_previous = 0.0
        for band in self.vs_bands:
            try:
                a, b, lo, hi = map(number, (band.start, band.end, band.low, band.high))
                if not 0 <= a < b <= 1000 or not 0 < lo <= hi <= 20000 or abs(a-vs_previous) > .001:
                    raise ValueError()
                vs_previous = b
            except (ValueError, TypeError):
                result.append('Tramos Vs no válidos, discontinuos o solapados.')
        seen = set()
        cdi_test_end, cdi_test_ranges = 0.0, set()
        for row in self.tests:
            try:
                if type(row.index) is not int or row.index < 1 or row.index in seen or not 0 <= number(row.start) <= number(row.end) <= previous + .011:
                    raise ValueError()
                seen.add(row.index)
                if geotecnia and (row.recovered or row.driven):
                    raise ValueError()
                if row.refusal:
                    if not re.fullmatch(r'R(?:\s*:?\s*N[123])?', row.nspt, re.I):
                        raise ValueError()
                elif not 0 <= number(row.nspt) <= 1000:
                    raise ValueError()
                if row.recovered_unit != ('cm' if self.samples or cdi else 'm'):
                    raise ValueError()
                if cdi:
                    if not re.fullmatch(r'\d+', row.sample_number) or number(row.sample_length) < 0:
                        raise ValueError()
                    if row.recovered or row.driven:
                        raise ValueError()  # No recovery/drive length was published in this SPT table.
                    if not all(re.fullmatch(rf'(?:{NUM}R?|R|[-])', v, re.I) for v in (row.n1, row.n2, row.n3)):
                        raise ValueError()
                    pair = (number(row.start), number(row.end))
                    if pair in cdi_test_ranges or pair[0] < cdi_test_end-.001:
                        raise ValueError()
                    cdi_test_ranges.add(pair)
                    cdi_test_end = pair[1]
            except (ValueError, TypeError):
                result.append(f'SPT {row.index}: profundidad, rechazo o NSPT no válido.')
        return list(dict.fromkeys(result))

    def audit(self):
        """Diagnostics only: keep published numbers, including discrepancies."""
        warnings = [w for w in self.warnings if w != SAMPLE_DESCRIPTION_WARNING]
        if self.samples and any(not row.description.strip() for row in self.samples):
            warnings.append(SAMPLE_DESCRIPTION_WARNING)
        for row in self.horizons:
            if row.thickness and abs(number(row.end)-number(row.start)-number(row.thickness)) > .011:
                warnings.append(f'Horizonte {row.index}, pág. {row.page}: espesor publicado y cotas no coinciden. No se corrigió.')
        if self.horizons and self.samples:
            end, sample_end = self.horizons[-1].end, self.samples[-1].end
            if abs(number(end)-number(sample_end)) > .011:
                warnings.append(f'Los horizontes terminan a {end} m y el muestreo a {sample_end} m. Se conservan ambas fuentes; no se extrapola el hatch.')
        for row in self.samples:
            length = number(row.end)-number(row.start)
            if length > 0 and abs(number(row.recovered)/length-number(row.recovery)) > 1.01:
                warnings.append(f'Muestra {row.index}, pág. {row.page}: recuperación publicada no coincide con longitud recuperada/avance. No se corrigió.')
        for test in self.tests:
            if not test.refusal and all(re.fullmatch(NUM, v) for v in (test.n2,test.n3,test.nspt)) and abs(number(test.n2)+number(test.n3)-number(test.nspt)) > .01:
                warnings.append(f'SPT {test.index}, pág. {test.page}: NF publicado no coincide con N2+N3. No se corrigió.')
        if self.drilling_records:
            end = max(number(r.end) for r in self.drilling_records)
            if self.horizons and abs(number(self.horizons[-1].end)-end) > .011:
                warnings.append(f'Los horizontes terminan a {self.horizons[-1].end} m y la perforación a {end:g} m. Se conservan ambas fuentes; no se extrapola el hatch.')
            previous, gaps = 0.0, []
            for row in self.drilling_records:
                a, b, drilled, recovered, pct = map(number, (row.start,row.end,row.drilled,row.recovered,row.recovery))
                if a > previous+.001:
                    gaps.append(f'{previous:g}–{a:g} m (p. {row.page})')
                previous = b
                if abs(b-a-drilled) > .011:
                    warnings.append(f'Pág. {row.page}, {row.start}–{row.end} m: cotas y perforado no coinciden. No se corrigió.')
                if drilled > 0 and abs(100*recovered/drilled-pct) > 1.01:
                    warnings.append(f'Pág. {row.page}, {row.start}–{row.end} m: recuperación publicada {row.recovery}% difiere del cociente. No se corrigió.')
            if gaps:
                warnings.append('Tramos sin recuperación tabulada: '+', '.join(gaps)+'. No se rellena ni se une a través de estos huecos.')
        for row in self.intervals:
            a, b, drilled, recovered, pct = map(number, (row.start, row.end, row.drilled, row.recovered, row.recovery))
            if abs(b-a-drilled) > .011:
                warnings.append(f'Pág. {row.page}, {row.start}–{row.end} m: espesor y perforado no coinciden.')
            if drilled > 0 and abs(100*recovered/drilled-pct) > 1.01:
                warnings.append(f'Pág. {row.page}, {row.start}–{row.end} m: recuperación publicada {row.recovery}% difiere del cociente. No se corrigió.')
            match = re.search(r'SPT\s*N[º°o.]?\s*(\d+)', row.description, re.I)
            if match:
                test = next((t for t in self.tests if t.index == int(match[1])), None)
                if test and (abs(number(test.start)-a) > .011 or abs(number(test.end)-b) > .011):
                    warnings.append(f'SPT {test.index}: perforación pág. {row.page}: {row.start}–{row.end} m; tabla SPT pág. {test.page}: {test.start}–{test.end} m. Se conservan ambas fuentes.')
        return list(dict.fromkeys(warnings))


@dataclass
class StratigraphyReport:
    source: str
    sha256: str
    boreholes: list[Borehole] = field(default_factory=list)
    pages: dict = field(default_factory=dict)
    notices: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        def strings(items):
            if not isinstance(items, list) or len(items) > 2000 or any(not isinstance(s, str) or len(s) > 5000 for s in items):
                raise ValueError('Lista de avisos no válida.')
            return list(items)

        if not isinstance(value, dict) or not isinstance(value.get('boreholes'), list) or len(value['boreholes']) > 200:
            raise ValueError('Informe de estratigrafía no válido.')
        report = cls(str(value.get('source', ''))[:2000], str(value.get('sha256', ''))[:64],
                     pages=value.get('pages', {}), notices=strings(value.get('notices', [])))
        if not isinstance(report.pages, dict) or len(report.pages) > 500:
            raise ValueError('Evidencia no válida.')
        for page, evidence in report.pages.items():
            if not str(page).isdigit() or not 1 <= int(page) <= 2000 or not isinstance(evidence, dict):
                raise ValueError('Página de evidencia no válida.')
            for attr, limit in [('text', 200000), ('image_png', 12000000)]:
                field_value = evidence.get(attr, '')
                if not isinstance(field_value, str) or len(field_value) > limit:
                    raise ValueError('Contenido de evidencia no válido.')
        keys = set()
        for item in value['boreholes']:
            if not isinstance(item, dict) or not isinstance(item.get('intervals'), list) or not isinstance(item.get('tests'), list):
                raise ValueError('Sondaje no válido.')
            if len(item['intervals']) > 2000 or len(item['tests']) > 2000:
                raise ValueError('Demasiadas filas en un sondaje.')
            try:
                hole = Borehole(str(item['key']), str(item['name']),
                                [Interval(**r) for r in item['intervals']], [Spt(**r) for r in item['tests']],
                                strings(item.get('warnings', [])), strings(item.get('extraction_errors', [])),
                                item.get('reviewed') is True, str(item.get('method', 'text')))
                bands = item.get('vs_bands', [])
                if not isinstance(bands, list) or len(bands) > 200:
                    raise ValueError('Tramos Vs no válidos.')
                hole.vs_bands = [VsBand(**row) for row in bands]
                for key, cls_ in [('horizons', Horizon), ('samples', Sample)]:
                    rows = item.get(key, [])
                    if not isinstance(rows, list) or len(rows) > 2000:
                        raise ValueError('Demasiadas filas o formato no válido.')
                    setattr(hole, key, [cls_(**row) for row in rows])
                rows = item.get('drilling_records', [])
                if not isinstance(rows, list) or len(rows) > 2000:
                    raise ValueError('Registros de perforación CDI no válidos.')
                hole.drilling_records = [DrillingRecord(**row) for row in rows]
                hole.source_format = item.get('source_format', '')
                if hole.source_format not in ('', 'geotecnia-chile-v1'):
                    raise ValueError('Formato fuente no válido.')
                hole.study_info = item.get('study_info', {})
                if not isinstance(hole.study_info, dict) or len(hole.study_info) > 20 or any(
                    not isinstance(k, str) or len(k) > 100 or not isinstance(v, str) or len(v) > 5000
                    for k, v in hole.study_info.items()
                ):
                    raise ValueError('Información del estudio no válida.')
                hole.water_depth = item.get('water_depth', '')
                hole.water_page = item.get('water_page', 0)
                hole.reviewed_format = item.get('reviewed_format', '')
                if not isinstance(hole.reviewed_format, str) or len(hole.reviewed_format) > 100:
                    raise ValueError('Revisión de formato no válida.')
                if not isinstance(hole.water_depth, str) or len(hole.water_depth) > 40 or type(hole.water_page) is not int:
                    raise ValueError('Napa no válida.')
                for band in hole.vs_bands:
                    if any(not isinstance(getattr(band, name), str) or len(getattr(band, name)) > 200
                           for name in ('start', 'end', 'low', 'high', 'profile')):
                        raise ValueError('Valores Vs no válidos.')
                    if any(type(p) is not int or not 1 <= p <= 2000 for p in (band.page, band.table_page)):
                        raise ValueError('Páginas Vs no válidas.')
                for row in [*hole.intervals, *hole.tests, *hole.horizons, *hole.samples, *hole.drilling_records]:
                    if type(row.page) is not int or not 1 <= row.page <= 2000:
                        raise ValueError('Página no válida.')
                    for attr, field_value in vars(row).items():
                        if attr not in ('page', 'index') and (not isinstance(field_value, str) or len(field_value) > 5000):
                            raise ValueError('Los valores publicados deben conservarse como texto.')
                    for attr in ('start', 'end'):
                        number(getattr(row, attr))
                    if hasattr(row, 'recovered') and not (isinstance(row, Spt) and (hole.drilling_records or hole.source_format == 'geotecnia-chile-v1') and row.recovered == ''):
                        number(row.recovered)
                if any(type(row.index) is not int or row.index < 1 for row in [*hole.tests, *hole.horizons, *hole.samples]):
                    raise ValueError('Número de ensayo no válido.')
                if hole.key in keys or not hole.key or len(hole.key) > 200 or len(hole.name) > 200:
                    raise ValueError('Identificador repetido o no válido.')
                keys.add(hole.key)
            except (TypeError, KeyError) as error:
                raise ValueError('Filas del sondaje no válidas.') from error
            report.boreholes.append(hole)
        return report


def parse_spt(line, page, daily=False):
    match = SPT.match(line)
    if not match:
        return None
    index, a, b, driven, recovered, tail = match.groups()
    values = tail.split()
    if len(values) == 4 and all(re.fullmatch(NUM, v) for v in values):
        n1, n2, n3, nspt = values
    elif 2 <= len(values) <= 4 and re.fullmatch(r'R:N[123]', values[-1], re.I):
        nspt = values[-1]
        n1, n2, n3 = (values[:-1] + ['']*3)[:3]
    else:
        return None
    # Daily logs have sample number instead of driven length in column 4.
    return Spt(int(index), a, b, '' if daily else driven, recovered, n1, n2, n3, nspt, page)


def parse_pages(pages, source='', sha256=''):
    report = StratigraphyReport(source, sha256)
    current = None
    mode = None
    for page, text in enumerate(pages, 1):
        plain = normalized(text)
        heading = re.search(
            r'^[ \t]*[“"«]?[ \t]*(?:\d+(?:\.\d+)+[ \t]*\.?[ \t]*[-.][ \t]*sondaje'
            r'|sondaje[ \t]+geot[eé]cnico[ \t]*,?)[ \t]*[“"«]?[ \t]*'
            r'(S[ \t]*[-–][ \t]*\d+(?:[ \t]*[-–/][ \t]*\d+)*)'
            r'[ \t]*[”"»]?[ \t]*\.?[ \t\r]*$', text, re.I | re.M)
        if heading:
            name = re.sub(r'\s+', '', heading[1]).replace('–', '-').upper()
            if not current or current.name != name:
                current = Borehole(f'{name}-p{page}', name)
                report.boreholes.append(current)
            mode = None
        if not current:
            continue
        daily = 'informe diario de sondaje' in plain
        if daily:
            # Compare, never silently replace the official summary by a daily log.
            for line in text.splitlines():
                other = parse_spt(line, page, daily=True)
                if other:
                    official = next((r for r in current.tests if r.index == other.index), None)
                    if official and (official.start, official.end, official.nspt) != (other.start, other.end, other.nspt):
                        current.warnings.append(f'SPT {other.index}: tabla pág. {official.page}: {official.start}–{official.end} m / {official.nspt}; parte diario pág. {page}: {other.start}–{other.end} m / {other.nspt}. No se reemplazó la tabla.')
                        report.pages[str(page)] = {'text': text, 'image_png': ''}
            mode = None
            continue
        if re.search(r'tabla\s*n[º°o.]?\s*3\s*:', plain) and 'perforacion' in plain:
            mode = 'drill'
        elif 'listado de ensayos de penetracion estandar' in plain or (re.search(r'tabla\s*n[º°o.]?\s*4\s*:', plain) and 'ensayos de penetracion' in plain):
            mode = 'spt'
        elif any(word in plain for word in ('fotografias de cajas', 'informes de perforacion', 'tabla n°5')):
            mode = None
        before = (len(current.intervals), len(current.tests))
        last = None
        for line in text.splitlines():
            if mode == 'drill':
                match = DRILL.match(line)
                if match and re.search('[a-záéíóúñ]', match[6], re.I):
                    a, b, drilled, recovered, pct, description = match.groups()
                    last = Interval(a, b, drilled, recovered, pct, description.strip(), page, material(description))
                    current.intervals.append(last)
                elif last and line.strip() and not any(word in normalized(line) for word in ('estratigrafia del sondaje', 'profundidad descripcion', 'campana de')):
                    last.description += ' ' + line.strip()
            elif mode == 'spt':
                row = parse_spt(line, page)
                if row:
                    current.tests.append(row)
        if before != (len(current.intervals), len(current.tests)):
            report.pages[str(page)] = {'text': text, 'image_png': ''}
        if mode == 'spt':
            declared = re.search(r'se ejecutaron\s+(\d+)\s+ensayos', plain)
            if declared and int(declared[1]) != len(current.tests):
                current.warnings.append(f'Pág. {page}: el texto declara {declared[1]} ensayos, pero la tabla contiene {len(current.tests)}.')
            mode = None
    report.boreholes = [h for h in report.boreholes if h.intervals or h.tests]
    for hole in report.boreholes:
        hole.warnings = hole.audit()
    report.notices = [
        'Azul: recuperación (%) de la tabla de perforación. NSPT (golpes/pie) es una magnitud independiente. R indica rechazo, no un valor numérico.',
        'Estratos según la descripción del operador, por intervalo; confirma la asignación de hatch. No se extrapolan estratos a partir de Vs ni se copian límites estimados de figuras.',
        'Se priorizan las tablas resumen oficiales y se advierten diferencias con los partes diarios; las cifras originales no se corrigen.'
    ]
    return report


def read_report(path, *, progress=None, cancel=None):
    path = Path(path)
    if path.suffix.lower() not in ('.pdf', '.txt') or path.stat().st_size > 100*1024*1024:
        raise ValueError('Selecciona un PDF/TXT de hasta 100 MB.')
    def check():
        if cancel and cancel.is_set():
            raise ImportCancelled('Lectura cancelada; se conserva el informe anterior.')
    data = path.read_bytes()
    check()
    if path.suffix.lower() == '.txt':
        pages = data.decode('utf-8-sig').split('\f')
    else:
        from pypdf import PdfReader
        from io import BytesIO
        reader = PdfReader(BytesIO(data))
        if len(reader.pages) > 2000:
            raise ValueError('El informe supera 2000 páginas.')
        pages = []
        for index, page in enumerate(reader.pages, 1):
            check()
            if progress:
                progress(f'Leyendo estratigrafía: página {index}/{len(reader.pages)}')
            pages.append(page.extract_text() or '')
    report = parse_pages(pages, path.name, hashlib.sha256(data).hexdigest())
    if not report.boreholes:
        from sincal.stratigraphy_octay import parse_individual_report
        report = parse_individual_report(pages, path.name, hashlib.sha256(data).hexdigest())
    if not report.boreholes:
        from sincal.stratigraphy_cdi import parse_cdi_report
        report = parse_cdi_report(pages, path.name, hashlib.sha256(data).hexdigest())
    if not report.boreholes and path.suffix.lower() == '.pdf':
        from sincal.stratigraphy_geotecnia import parse_geotecnia_report
        report = parse_geotecnia_report(path, pages, hashlib.sha256(data).hexdigest())
    if not report.boreholes:
        raise ValueError('No se reconocieron tablas de estratigrafía VISAN, Puerto Octay o CDI. Si el informe contiene velocidades Vs, usa Perfiles geofísicos. No se estiman valores desde dibujos; otros formatos y escaneos sin texto requieren un adaptador.')
    check()
    if path.suffix.lower() == '.pdf':
        import pypdfium2 as pdfium
        if any(h.drawing_format == 'octay-intervals-v1' for h in report.boreholes):
            from sincal.stratigraphy_octay import attach_sample_descriptions
            attach_sample_descriptions(report, data, check=check)
        from sincal.stratigraphy_vs import attach_vs_bands
        attach_vs_bands(report, data, pages, check=check)
        # Keep source pages (including the overview figure) available for review.
        for index, text in enumerate(pages, 1):
            if 'estratigraf' in normalized(text) and 'fig.' in normalized(text) and 'sondaje' in normalized(text):
                report.pages.setdefault(str(index), {'text': text, 'image_png': ''})
        with pdfium.PdfDocument(data) as document:
            for page, evidence in report.pages.items():
                check()
                if progress:
                    progress(f'Preparando evidencia: página {page}')
                original = document[int(page)-1]
                try:
                    bitmap = original.render(scale=min(2.5, 2200/max(original.get_size())))
                    try:
                        evidence['image_png'] = evidence_png(bitmap.to_pil())
                    finally:
                        bitmap.close()
                finally:
                    original.close()
    check()
    return report
