"""Geotecnia Chile native columns: published depths and numbers, never curves."""
from pathlib import Path
import re

from sincal.prospecciones import normalized, number
from sincal.stratigraphy import NUM, Borehole, Horizon, Spt, StratigraphyReport, material


def _clusters(values, tolerance=1.5):
    groups = []
    for value in sorted(values):
        if not groups or value - groups[-1][-1] > tolerance:
            groups.append([])
        groups[-1].append(value)
    return [sum(group) / len(group) for group in groups]


def _layout(page):
    words = page.extract_words(x_tolerance=1, use_text_flow=True)
    labels = {}
    for name in ('PERFIL', 'DESCRIPCIÓN', 'NSPT', '15', '30', '45'):
        found = [w for w in words if normalized(w['text']) == normalized(name)
                 and (name not in ('15', '30', '45') or abs(w['top'] - labels['NSPT']['top']) < 5)]
        if len(found) != 1:
            raise ValueError(f'Cabecera {name} ausente o ambigua.')
        labels[name] = found[0]
    # Some PDFs mark rotated glyphs as upright; their matrix retains orientation.
    rotated = {}
    for char in page.chars:
        matrix = char['matrix']
        if abs(matrix[0]) < .01 and matrix[1] > .9:
            rotated.setdefault(round(char['x0']), []).append(char)
    for name in ('MANIOBRA (m)', 'ESPESOR (m)', 'PROFUNDIDAD (m)'):
        found = [group for group in rotated.values()
                 if normalized(''.join(c['text'] for c in sorted(group, key=lambda c: -c['top']))) == normalized(name)]
        if len(found) != 1:
            raise ValueError(f'Cabecera {name} ausente o ambigua.')
        group = found[0]
        labels[name] = {key: fn(c[key] for c in group)
                        for key, fn in [('x0', min), ('x1', max), ('top', min), ('bottom', max)]}
    header_bottom = max(w['bottom'] for w in labels.values())
    edges = page.edges
    xs = _clusters(e['x0'] for e in edges if e['orientation'] == 'v'
                   and e['bottom'] > header_bottom and e['bottom'] - e['top'] > 10)

    def column(label):
        x = (label['x0'] + label['x1']) / 2
        return max(v for v in xs if v < x), min(v for v in xs if v > x)

    columns = {key: column(value) for key, value in labels.items()}
    profile_left = columns['PERFIL'][0]
    columns['depth'] = max(x for x in xs if x < profile_left - 2), profile_left
    desc_x = sum(columns['DESCRIPCIÓN']) / 2
    separators = _clusters(e['top'] for e in edges if e['orientation'] == 'h'
                           and e['x0'] < desc_x < e['x1'] and e['top'] > header_bottom)
    if not separators:
        raise ValueError('Sin límite entre cabecera y datos.')
    return words, columns, separators[0]


def _column_words(words, bounds, top):
    return sorted((w for w in words if bounds[0] < (w['x0'] + w['x1']) / 2 < bounds[1]
                   and w['top'] >= top - 1), key=lambda w: w['top'])


def _cell(page, bounds, word):
    x = sum(bounds) / 2
    ys = _clusters(e['top'] for e in page.edges if e['orientation'] == 'h'
                   and e['x0'] < x < e['x1'])
    return max(y for y in ys if y <= word['top']), min(y for y in ys if y >= word['bottom'])


def _depth_at(words, y):
    near = [w for w in words if min(abs(w['top'] - y), abs(w['bottom'] - y)) <= 9]
    if len(near) != 1 or not re.fullmatch(NUM, near[0]['text']):
        raise ValueError('Límite de horizonte sin una cota publicada inequívoca.')
    return near[0]['text']


def _metadata(text, page):
    result = {'company': 'Geotecnia Chile', 'source_page': str(page)}
    patterns = {
        'document': r'PROYECTO:\s*(.+?)\s+EMPRESA',
        'date': r'FECHA DE SONDEO:\s*:?\s*(\d{2}\.\d{2}\.\d{4}\s+al\s+\d{2}\.\d{2}\.\d{4})',
        'easting': r'\bE:\s*([\d.]+)',
        'northing': r'\bN:\s*([\d.]+)',
        'water': r'MEDIDA DE LA RECUPERACI[ÓO]N\s*\(PROF\. AGUA \[m\]\):\s*(NO DETECTADO)',
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text, re.I)
        if match:
            result[key] = ' '.join(match[1].split())
    return result


def parse_geotecnia_report(path, pages, sha256=''):
    """Read the recognized native grid; ambiguous cells remain blocking errors."""
    report = StratigraphyReport(Path(path).name, sha256)
    if not any('geotecnia chile' in normalized(text) and 'estratigrafia de sondaje' in normalized(text)
               for text in pages):
        return report
    import pdfplumber

    holes, published_depths = {}, {}
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) != len(pages):
            raise ValueError('El texto y el PDF Geotecnia Chile no tienen las mismas páginas.')
        for page_number, (page, text) in enumerate(zip(pdf.pages, pages), 1):
            plain = normalized(text)
            if 'geotecnia chile' not in plain or 'maniobra' not in plain:
                continue  # Box photographs are evidence, not drilling/recovery rows.
            names = re.findall(r'\bSONDAJE:\s*(S\s*[-–]\s*\d+(?:\s*[-/–]\s*\d+)*)\b', text, re.I)
            names = {re.sub(r'\s+', '', name).replace('–', '-').upper() for name in names}
            if len(names) != 1:
                raise ValueError(f'Pág. {page_number}: identidad del sondaje ausente o ambigua.')
            name = names.pop()
            if name not in holes:
                hole = Borehole(f'{name}-p{page_number}', name, method='geotecnia-text',
                                source_format='geotecnia-chile-v1')
                hole.study_info = _metadata(text, page_number)
                holes[name] = hole
                published_depths[name] = {}
                report.boreholes.append(hole)
            hole = holes[name]
            report.pages[str(page_number)] = {'text': text, 'image_png': ''}
            try:
                metadata = _metadata(text, page_number)
                if any(key in metadata and key in hole.study_info and metadata[key] != hole.study_info[key]
                       for key in ('date', 'easting', 'northing')):
                    raise ValueError('La fecha o las coordenadas cambian para el mismo sondaje; no se mezclaron sus filas.')
                words, columns, top = _layout(page)
                depths = _column_words(words, columns['depth'], top)
                if not depths or any(not re.fullmatch(NUM, w['text']) for w in depths):
                    raise ValueError('Columna de profundidad incompleta.')
                for word in depths:
                    published_depths[name].setdefault(number(word['text']), word['text'])
                thicknesses = _column_words(words, columns['ESPESOR (m)'], top)
                if not thicknesses:
                    raise ValueError('Sin espesores publicados.')
                for word in thicknesses:
                    if not re.fullmatch(NUM, word['text']) or number(word['text']) <= 0:
                        raise ValueError('Espesor no reconocido.')
                    cell_top, cell_bottom = _cell(page, columns['ESPESOR (m)'], word)
                    start = _depth_at(depths, cell_top)
                    bounds = columns['DESCRIPCIÓN']
                    description = ' '.join((page.crop((bounds[0] + 1, cell_top + 1,
                                                       bounds[1] - 1, cell_bottom - 1))
                                            .extract_text(x_tolerance=1) or '').split())
                    if not description:
                        raise ValueError('Horizonte sin descripción publicada.')
                    previous = hole.horizons[-1] if hole.horizons else None
                    if previous and number(previous.start) < number(start) < number(previous.end):
                        if number(previous.thickness) != number(word['text']):
                            raise ValueError('El espesor cambia en una continuación de horizonte.')
                        if normalized(description) not in normalized(previous.description):
                            previous.description += f' [Continuación, pág. {page_number}: {description}]'
                            hole.warnings.append(f'Pág. {page_number}: la descripción del horizonte {previous.index} difiere; se conservan ambas versiones.')
                    else:
                        end = f'{number(start) + number(word["text"]):g}'.replace('.', ',')
                        hole.horizons.append(Horizon(len(hole.horizons) + 1, start, end, word['text'],
                                                     description, page_number, material(description)))
                maneuvers = _column_words(words, columns['MANIOBRA (m)'], top)
                if any(not re.fullmatch(NUM, w['text']) for w in maneuvers):
                    raise ValueError('Columna de maniobra no reconocida.')
                spt_columns = [_column_words(words, columns[label], top) for label in ('15', '30', '45', 'NSPT')]
                rows = [w for w in spt_columns[-1] if w['text'] != '-']
                for row in rows:
                    a, b = _cell(page, columns['NSPT'], row)
                    values = [[w['text'] for w in column if a <= w['top'] and w['bottom'] <= b]
                              for column in spt_columns]
                    if any(len(v) != 1 for v in values) or any(not re.fullmatch(r'\d+|R', v[0], re.I) for v in values):
                        raise ValueError('Fila SPT incompleta o no reconocida.')
                    before = [w for w in maneuvers if w['top'] < row['top']]
                    after = [w for w in maneuvers if w['top'] >= row['top']]
                    if not before or not after or abs(after[0]['bottom'] - b) > 2:
                        raise ValueError('SPT sin cotas de maniobra inequívocas; no se estimó su profundidad.')
                    hole.tests.append(Spt(len(hole.tests) + 1, before[-1]['text'], after[0]['text'],
                                          '', '', *(v[0] for v in values), page_number))
                # Numeric blows without NSPT must not disappear silently.
                if any(len([w for w in column if w['text'] != '-']) != len(rows) for column in spt_columns):
                    raise ValueError('Hay golpes SPT sin una fila NSPT completa.')
            except (ValueError, IndexError) as error:
                hole.extraction_errors.append(f'Pág. {page_number}: {error}')
    for hole in report.boreholes:
        for horizon in hole.horizons:
            if number(horizon.end) not in published_depths[hole.name]:
                hole.extraction_errors.append(f'Horizonte {horizon.index}: extremo sin cota publicada que confirme su espesor.')
            else:
                horizon.end = published_depths[hole.name][number(horizon.end)]
        hole.warnings.append('El registro no publica recuperación de testigos; no se asignan porcentajes ni longitudes recuperadas.')
        hole.warnings = hole.audit()
    report.notices = ['Geotecnia Chile: cotas, espesores y golpes publicados; sin digitalizar curvas ni completar valores ausentes.']
    return report
