"""Perfiles Vs documentales: extracción local, trazabilidad y comprobaciones.

Los importadores producen el mismo modelo; nunca sustituyen un valor oficial
por uno calculado. No se interpreta contenido del informe como instrucciones.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import math
from pathlib import Path
import re
import unicodedata


NUMBER = r"[+-]?\d+(?:[.,]\d+)*"
ROW = re.compile(rf"^\s*(\d+)\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})(?:\s+[IVX]+\s+[A-F])?\s*$")
ARRANGEMENT = re.compile(r"arreglo\s*(?:n[º°o.]?\s*)?([\w]+\s*[-–]\s*[\w]+)", re.I)
OFFICIAL = re.compile(rf"v\s*s\s*[, _]?\s*30\s*[:=]\s*({NUMBER})", re.I)


def number(value: str) -> float:
    value = str(value).strip()
    if ',' in value and '.' in value:
        decimal, thousands = (',', '.') if value.rfind(',') > value.rfind('.') else ('.', ',')
        value = value.replace(thousands, '').replace(decimal, '.')
    else:
        value = value.replace(',', '.')
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("El informe contiene un número no finito.")
    return result


def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.lower())
                   if not unicodedata.combining(c))


@dataclass(frozen=True)
class VsLayer:
    index: int
    start: str
    end: str
    vs: str


@dataclass
class VsProfile:
    key: str
    name: str
    page: int
    layers: list[VsLayer]
    official_vs30: str = ""
    source_text: str = ""
    references: list[dict] = field(default_factory=list)
    context: str = ""
    method: str = "text"
    evidence: dict = field(default_factory=dict)
    extraction_errors: list[str] = field(default_factory=list)
    extraction_warnings: list[str] = field(default_factory=list)
    reviewed: bool = False
    study_info: dict[str, str] = field(default_factory=dict)
    documentary_rows: list[dict[str, str]] = field(default_factory=list)
    source_format: str = ''

    def errors(self) -> list[str]:
        errors = list(self.extraction_errors)
        previous = 0.0
        if not self.layers:
            return errors + ["No se extrajeron estratos."]
        if self.official_vs30:
            try:
                if number(self.official_vs30) <= 0:
                    errors.append('Vs30 oficial no representable.')
            except ValueError:
                errors.append('Vs30 oficial no interpretable.')
        for i, layer in enumerate(self.layers, 1):
            try:
                start, end, vs = number(layer.start), number(layer.end), number(layer.vs)
                if layer.index != i:
                    errors.append(f"Numeración discontinua en el estrato {layer.index}.")
                if start < 0 or end <= start or vs <= 0:
                    errors.append(f"Valores no representables en el estrato {layer.index}.")
                if not math.isclose(start, previous, abs_tol=0.001):
                    errors.append(f"Hueco o solape antes del estrato {layer.index}.")
                previous = end
            except ValueError:
                errors.append(f"Número no interpretable en el estrato {layer.index}.")
        return errors

    def check_vs30(self) -> float | None:
        """Sólo control interno, con corte exacto a los primeros 30 m."""
        if self.errors() or number(self.layers[-1].end) < 30:
            return None
        travel_time = sum(max(0, min(30, number(row.end)) - number(row.start))
                          / number(row.vs) for row in self.layers)
        return 30 / travel_time

    def warnings(self) -> list[str]:
        warnings = list(self.errors()) + list(self.extraction_warnings)
        if self.method == 'ocr' and not self.reviewed:
            warnings.append("Lectura OCR pendiente de revisión contra la imagen original antes de insertar en CAD.")
        if not self.official_vs30:
            warnings.append("No se identificó el Vs,30 oficial; no se completará por cálculo.")
        calculated = self.check_vs30()
        if calculated is None:
            warnings.append("No se puede comprobar Vs,30 con los estratos extraídos.")
        elif self.official_vs30:
            # Margen para los redondeos de profundidades y velocidades publicados.
            if abs(calculated - number(self.official_vs30)) > max(1, calculated * .005):
                warnings.append(f"Vs,30 oficial: {self.official_vs30} m/s (p. {self.page}); "
                                f"control con estratos: {calculated:.2f} m/s. Se conserva el oficial.")
        for ref in self.references:
            if self.official_vs30 and abs(number(ref['value']) - number(self.official_vs30)) > .05:
                warnings.append(f"El resumen de la p. {ref['page']} publica {ref['value']} m/s; "
                                f"la tabla de la p. {self.page} publica {self.official_vs30} m/s.")
            if ref.get('partial'):
                warnings.append(f"El resumen de la p. {ref['page']} no incluye todos los estratos de esta tabla.")
        return warnings


@dataclass
class VsReport:
    path: str
    sha256: str
    profiles: list[VsProfile]
    notices: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or not isinstance(data.get('profiles'), list):
            raise ValueError("Datos de Prospecciones no válidos.")
        profiles = []
        for item in data['profiles']:
            profile = VsProfile(
                key=str(item['key']), name=str(item['name']), page=int(item['page']),
                layers=[VsLayer(int(r['index']), str(r['start']), str(r['end']), str(r['vs']))
                        for r in item['layers']],
                official_vs30=str(item.get('official_vs30', '')),
                source_text=str(item.get('source_text', '')),
                references=list(item.get('references', [])),
                context=str(item.get('context', '')), method=str(item.get('method', 'text')),
                evidence=dict(item.get('evidence', {})),
                extraction_errors=list(map(str, item.get('extraction_errors', []))),
                extraction_warnings=list(map(str, item.get('extraction_warnings', []))),
                reviewed=item.get('reviewed') is True,
                study_info={str(k): str(v) for k,v in item.get('study_info', {}).items()},
                documentary_rows=[{str(k):str(v) for k,v in row.items()} for row in item.get('documentary_rows', [])],
                source_format=str(item.get('source_format', '')),
            )
            if profile.method not in ('text', 'ocr'):
                raise ValueError('Método de extracción desconocido.')
            image = profile.evidence.get('image_png', '')
            if not isinstance(image, str) or len(image) > 32_000_000:
                raise ValueError('Imagen de evidencia no válida o demasiado grande.')
            for cell in profile.evidence.get('cells', []):
                confidence = float(cell['confidence'])
                box = cell['box']
                if not 0 <= confidence <= 1 or len(box) != 4 or not all(math.isfinite(float(x)) for x in box):
                    raise ValueError('Coordenadas o confianza OCR no válidas.')
            if profile.official_vs30:
                number(profile.official_vs30)
            for ref in profile.references:
                number(ref['value'])
                int(ref['page'])
            profiles.append(profile)
        if len({p.key for p in profiles}) != len(profiles):
            raise ValueError("Identificadores de arreglos duplicados en la sesión.")
        return cls(str(data.get('path', '')), str(data.get('sha256', '')), profiles,
                   list(map(str, data.get('notices', []))))


def parse_pages(pages: list[str], path="", sha256="", *, allow_empty=False) -> VsReport:
    """Tablas con N°, Inicio/Desde, Final/Hasta y Vs; coma o punto decimal.

    Se conservan por separado las tablas repetidas y su página. Las tablas de
    resumen se contrastan por sus estratos, nunca por su posición en el PDF.
    """
    profiles, notices = [], []
    pending = None
    for page_index, text in enumerate(pages, 1):
        from sincal.prospecciones_geoiberica import parse_table, study_info
        geo = parse_table(text, page_index)
        if geo is not None:
            profiles.append(geo)
            continue
        plain = normalized(text)
        if 'resumen' in plain and 'resultado' in plain:
            continue
        matches = list(ARRANGEMENT.finditer(text))
        if matches:
            pending = (re.sub(r'\s+', '', matches[-1][1]).replace('–', '-'), page_index)
        if not re.search(r'\bvs\b', plain) or not (
            re.search(r'\b(inicio|desde)\b', plain) and re.search(r'\b(final|hasta|fin)\b', plain)
        ):
            continue
        rows = []
        for line in text.splitlines():
            match = ROW.fullmatch(line)
            if match:
                rows.append(VsLayer(int(match[1]), match[2], match[3], match[4]))
        if not rows:
            notices.append(f"Página {page_index}: tabla Vs no reconocida; revisar el PDF.")
            continue
        # Una página con varios bloques requiere otro adaptador, no mezclarlos.
        if sum(row.index == 1 for row in rows) > 1:
            notices.append(f"Página {page_index}: varios bloques de estratos; extracción ambigua.")
            continue
        official = OFFICIAL.search(text)
        arrangement = pending[0] if pending and page_index - pending[1] <= 1 else None
        name = f"Arreglo {arrangement}" if arrangement else f"Perfil Vs · página {page_index}"
        profiles.append(VsProfile(
            key=f"p{page_index}-{arrangement or 'vs'}", name=name, page=page_index,
            layers=rows, official_vs30=official[1] if official else '', source_text=text, study_info=study_info(text),
        ))
    from sincal.prospecciones_geoiberica import compare_model_maxima
    compare_model_maxima(pages, profiles)
    if not profiles:
        # Some reports print the individual tables as images but repeat every
        # layer in a native summary. Keep the explicit arrangement boundaries.
        for page_index, text in enumerate(pages, 1):
            profiles.extend(parse_summary_profiles(text, page_index))
    if not profiles and not allow_empty:
        raise ValueError("No se reconocieron tablas de estratos Vs. Esta versión admite PDF con "
                         "columnas N°, Inicio, Final y Vs. Activa OCR para las tablas en imágenes. "
                         "Las disposiciones no reconocidas requieren revisión; no se inventan valores.")
    return VsReport(path, sha256, profiles, notices)


def parse_summary_profiles(text: str, page: int) -> list[VsProfile]:
    plain = normalized(text)
    if not all(label in plain for label in ('resumen de resultados', 'arreglo', 'estratos', 'inicio', 'final', 'vs30')):
        return []
    body = re.split(r'resumen de resultados', text, maxsplit=1, flags=re.I)[1]
    body = re.split(r'fuente\s*:', body, maxsplit=1, flags=re.I)[0]
    row_pattern = re.compile(rf'(?:(?P<before>{NUMBER})\s+)?(?P<index>\d+)\s+'
        rf'(?P<start>{NUMBER})\s+(?P<end>{NUMBER})\s+(?P<vs>{NUMBER})\s+'
        rf'[IVX]+\s+[A-F](?:\s+(?P<after>{NUMBER}))?')
    groups, current = [], None
    for line in body.splitlines():
        line = line.strip()
        arrangement = re.fullmatch(r'\d+\s*[-–]\s*\d+', line)
        if arrangement:
            current = dict(name=re.sub(r'\s+', '', line).replace('–', '-'), rows=[], values=[], errors=[])
            groups.append(current)
        elif current is not None:
            row = row_pattern.fullmatch(line)
            if row:
                current['rows'].append(VsLayer(int(row['index']), row['start'], row['end'], row['vs']))
                current['values'].extend(row[key] for key in ('before', 'after') if row[key])
            elif current['rows'] and re.fullmatch(NUMBER, line):
                current['values'].append(line)
            elif line and re.match(r'^\d', line):
                current['errors'].append('Fila numérica del resumen no reconocida: ' + line)
    result = []
    for index, group in enumerate(groups, 1):
        rows, values, errors = group['rows'], group['values'], group['errors']
        if not rows:
            continue
        if len(values) != 1:
            errors.append('El resumen no contiene un único Vs30 oficial para este arreglo.')
        if sum(g['name'] == group['name'] for g in groups) != 1:
            errors.append('Identificador de arreglo repetido en el resumen; asociación ambigua.')
        if number(rows[-1].end) < 30:
            errors.append('El resumen no contiene un perfil completo hasta 30 m.')
        result.append(VsProfile(
            key=f'p{page}-summary-{index}', name=f"Arreglo {group['name']}", page=page,
            layers=rows, official_vs30=values[0] if len(values) == 1 else '', source_text=text,
            source_format='summary-vs-v1', extraction_errors=errors,
            extraction_warnings=['Datos extraídos de la tabla resumen; se conservan sus valores publicados.'],
        ))
    return result


def compare_summary(report: VsReport, text: str, page: int):
    """Lee resúmenes diagramados con clases opcionales y Vs30 en celda combinada."""
    pattern = re.compile(rf"(?:^|\s)(\d+)\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})"
                         rf"\s+[IVX]+\s+[A-F](?:\s+({NUMBER}))?\s*$")
    groups, rows, value = [], [], ''
    for line in text.splitlines():
        match = pattern.search(line)
        if not match:
            continue
        if int(match[1]) == 1 and rows:
            groups.append((rows, value))
            rows, value = [], ''
        rows.append(VsLayer(int(match[1]), match[2], match[3], match[4]))
        if match[5]:
            value = match[5]
    if rows:
        groups.append((rows, value))

    def signature(layers):
        return [(r.index, number(r.start), number(r.end), number(r.vs)) for r in layers]

    for rows, value in groups:
        if value:
            sig = signature(rows)
            matching = [p for p in report.profiles if signature(p.layers) == sig]
            partial = False
            if not matching and len(rows) >= 3:
                matching = [p for p in report.profiles if len(p.layers) > len(rows)
                            and signature(p.layers)[:len(rows)] == sig]
                partial = True
            if len(matching) == 1:
                matching[0].references.append({'page': page, 'value': value, **({'partial': True} if partial else {})})


def read_report(path: str, *, ocr=True, exhaustive=False, progress=None, cancel=None, engine_factory=None) -> VsReport:
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix not in ('.pdf', '.txt'):
        raise ValueError("Formato no admitido todavía. Selecciona un PDF o TXT.")
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if suffix == '.txt':
        return parse_pages(raw.decode('utf-8-sig').split('\f'), str(source), digest)
    from io import BytesIO
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted and not reader.decrypt(''):
        raise ValueError("El PDF está protegido con contraseña.")
    from sincal.prospecciones_ocr import ImportCancelled, enrich_context, extract_images
    pages = []
    for index, page in enumerate(reader.pages, 1):
        if cancel and cancel.is_set():
            raise ImportCancelled('Lectura cancelada.')
        if progress:
            progress(f'Leyendo texto: página {index}/{len(reader.pages)}')
        pages.append(page.extract_text() or '')
    report = parse_pages(pages, str(source), digest, allow_empty=True)
    enrich_context(report, pages)
    if ocr:
        extract_images(reader, pages, report, raw, exhaustive=exhaustive,
                       progress=progress, cancel=cancel, engine_factory=engine_factory)
    for i, text in enumerate(pages):
        plain = normalized(text)
        if 'resumen' in plain and 'resultado' in plain and 'vs' in plain:
            compare_summary(report, reader.pages[i].extract_text(extraction_mode='layout'), i + 1)
    empty = [str(i + 1) for i, text in enumerate(pages) if len(text.strip()) < 20]
    if empty:
        if not ocr:
            report.notices.append("Páginas sin texto suficiente (OCR desactivado): " + ', '.join(empty))
    if not report.profiles:
        raise ValueError('No se reconocieron tablas Vs. Prueba OCR en todas las páginas.\n' + '\n'.join(report.notices))
    report.profiles.sort(key=lambda p: (p.page, p.key))
    return report
