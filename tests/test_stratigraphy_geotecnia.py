from contextlib import nullcontext
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sincal.stratigraphy_geotecnia import parse_geotecnia_report


TEXT = '''ESTRATIGRAFÍA DE SONDAJE
GEOTECNIA CHILE
SONDAJE: S-88/9
PROYECTO: Estudio de prueba EMPRESA QUE REALIZA EL SONDEO: GEOTECNIA CHILE
FECHA DE SONDEO: 01.02.2021 al 03.02.2021
COORDENADAS (X,Y): E: 123.456 N:7.654.321
MANIOBRA (m) ESPESOR (m) PROFUNDIDAD (m)
'''


def _word(text, x, y):
    return {'text': text, 'x0': x, 'x1': x + 4, 'top': y, 'bottom': y + 6}


def _page(*, end='4,00', thickness='4,00', start='0,00', nspt='15', depth_end='1,50'):
    # Native grid fixture with different coordinates and values from S-7.
    words = [_word(text, x, 30) for text, x in [
        ('PERFIL', 42), ('DESCRIPCIÓN', 102), ('15', 182), ('30', 202), ('45', 222), ('NSPT', 242),
    ]]
    words += [_word(start, 22, 50), _word(end, 22, 194), _word(thickness, 82, 120),
              _word('1,00', 62, 80), _word(depth_end, 62, 99),
              _word('5', 182, 96), _word('6', 202, 96), _word('9', 222, 96), _word(nspt, 242, 96)]
    chars = []
    for x, label in [(2, 'PROFUNDIDAD (m)'), (62, 'MANIOBRA (m)'), (82, 'ESPESOR (m)')]:
        for i, letter in enumerate(label):
            chars.append(dict(text=letter, x0=x, x1=x + 4, top=40 - i, bottom=41 - i,
                              matrix=(0, 1, -1, 0, 0, 0)))
    edges = [dict(orientation='v', x0=x, x1=x, top=20, bottom=200)
             for x in (0, 20, 40, 60, 80, 100, 160, 180, 200, 220, 240, 260)]
    edges += [dict(orientation='h', x0=0, x1=260, top=y, bottom=y) for y in (50, 200)]
    edges += [dict(orientation='h', x0=180, x1=260, top=y, bottom=y) for y in (90, 105)]
    return SimpleNamespace(chars=chars, edges=edges, extract_words=lambda **kwargs: words,
                           crop=lambda box: SimpleNamespace(extract_text=lambda **kwargs: 'Grava con arena.'))


def _parse(monkeypatch, pages, texts=None):
    monkeypatch.setattr('pdfplumber.open', lambda path: nullcontext(SimpleNamespace(pages=pages)))
    return parse_geotecnia_report('arbitrary.pdf', texts or [TEXT] * len(pages), 'source-hash')


def test_native_columns_use_documentary_values_without_recovery(monkeypatch):
    result = _parse(monkeypatch, [_page()])
    hole = result.boreholes[0]
    assert hole.name == 'S-88/9'
    assert hole.source_format == 'geotecnia-chile-v1'
    assert not hole.errors()
    assert (hole.horizons[0].start, hole.horizons[0].end, hole.horizons[0].thickness) == ('0,00', '4,00', '4,00')
    row = hole.tests[0]
    assert (row.start, row.end, row.n1, row.n2, row.n3, row.nspt) == ('1,00', '1,50', '5', '6', '9', '15')
    assert row.recovered == row.driven == ''
    assert not hole.samples and not hole.drilling_records and not hole.intervals
    assert hole.study_info['date'] == '01.02.2021 al 03.02.2021'
    assert hole.study_info['easting'] == '123.456'
    assert result.sha256 == 'source-hash'


@pytest.mark.parametrize('changes, error', [
    ({'depth_end': 'no publicado'}, 'maniobra'),
    ({'thickness': '5,00'}, 'extremo sin cota'),
    ({'nspt': '-'}, 'sin una fila NSPT completa'),
    ({'nspt': '?'}, 'Fila SPT incompleta'),
])
def test_ambiguous_or_incomplete_columns_block_import(monkeypatch, changes, error):
    hole = _parse(monkeypatch, [_page(**changes)]).boreholes[0]
    assert any(error in entry for entry in hole.extraction_errors)
    assert hole.errors()


def test_spt_cannot_acquire_depth_from_graphic_position(monkeypatch):
    page = _page()
    words = page.extract_words()
    words[:] = [w for w in words if w['text'] != '1,50']
    hole = _parse(monkeypatch, [page]).boreholes[0]
    assert not hole.tests
    assert any('no se estimó' in error for error in hole.extraction_errors)


def test_distinct_boreholes_and_photo_pages_are_not_merged(monkeypatch):
    result = _parse(monkeypatch, [_page(), _page(), _page()],
                    [TEXT, TEXT.replace('MANIOBRA (m)', 'CAJA N° 1'), TEXT.replace('S-88/9', 'S-90')])
    assert [h.name for h in result.boreholes] == ['S-88/9', 'S-90']
    assert [len(h.tests) for h in result.boreholes] == [1, 1]
    assert set(result.pages) == {'1', '3'}


def test_same_name_with_different_coordinates_is_not_merged(monkeypatch):
    hole = _parse(monkeypatch, [_page(), _page()], [TEXT, TEXT.replace('123.456', '123.999')]).boreholes[0]
    assert len(hole.tests) == 1
    assert any('coordenadas cambian' in error for error in hole.extraction_errors)


def test_s7_original_pdf_when_available():
    path = Path(os.environ.get('SINCAL_GEOTECNIA_PDF', ''))
    if not path.is_file():
        pytest.skip('Set SINCAL_GEOTECNIA_PDF to the original extracted S-7 PDF.')
    from pypdf import PdfReader
    result = parse_geotecnia_report(path, [page.extract_text() or '' for page in PdfReader(path).pages])
    hole, = result.boreholes
    assert hole.name == 'S-7'
    assert not hole.extraction_errors
    assert [(h.start, h.end, h.thickness) for h in hole.horizons] == [('0,00', '2,50', '2,50'), ('2,50', '35,00', '32,50')]
    assert '5”' in hole.horizons[1].description and '6”' in hole.horizons[1].description
    assert 'pág. 4' in hole.horizons[1].description
    test, = hole.tests
    assert (test.start, test.end, test.n1, test.n2, test.n3, test.nspt) == ('1,50', '2,00', '8', '10', '14', '24')
    assert test.driven == test.recovered == ''
    assert hole.horizons[0].material == 'sin_asignar'
    assert hole.study_info['date'] == '30.06.2020 al 03.07.2020'
