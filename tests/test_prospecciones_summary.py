import json

import pytest

from sincal.prospecciones import VsReport, parse_pages
from sincal.prospecciones_ocr import enrich_context


SUMMARY = '''Tabla 3 – Resumen Perfiles geofísicos
Resumen de Resultados
Estructura N° de Perfil Arreglo N° Estratos Inicio [m] Final [m] Vs [m/s]
Clasificación Resultado VS30 [m/s] MC-V3 NCH 433 + DS 61
PI. El BARRANCÓN
Perfil
1
1-1
1 0,00 1,12 780,35 II B
860,79
2 1,12 2,92 789,17 II B
3 2,92 4,04 792,48 II B
4 4,04 24,03 868,55 I B
5 24,03 29,42 869,65 I B
6 29,42 30,00 1139,75 I A
1-2
1 0,00 0,94 392,54 III C
680,07 2 0,94 2,28 500,09 II B
3 2,28 22,58 704,43 II B
4 22,58 30,00 725,94 II B
Fuente: Elaboración Propia
'''


def test_complete_native_summary_preserves_groups_values_and_evidence():
    pages = ['Arreglo 1-2', SUMMARY]
    report = parse_pages(pages, 'source.pdf', 'sha')
    enrich_context(report, pages)
    assert [p.name for p in report.profiles] == ['Arreglo 1-1', 'Arreglo 1-2']
    assert [len(p.layers) for p in report.profiles] == [6, 4]
    assert [p.official_vs30 for p in report.profiles] == ['860,79', '680,07']
    assert [[row.vs for row in p.layers] for p in report.profiles] == [
        ['780,35', '789,17', '792,48', '868,55', '869,65', '1139,75'],
        ['392,54', '500,09', '704,43', '725,94'],
    ]
    assert all(p.page == 2 and p.source_text == SUMMARY and p.method == 'text' for p in report.profiles)
    assert all(not p.errors() for p in report.profiles)
    assert VsReport.from_dict(json.loads(json.dumps(report.to_dict()))) == report


@pytest.mark.parametrize('before, after', [
    ('1-2\n', '1-1\n'),
    ('860,79\n', ''),
    ('860,79\n', '860,79\n900,00\n'),
    ('2 1,12 2,92', '2 1,13 2,92'),
    ('6 29,42 30,00 1139,75 I A\n', ''),
    ('3 2,92 4,04 792,48 II B', '3 2,92 4,04 NO_LEGIBLE II B'),
])
def test_ambiguous_or_incomplete_summary_cannot_be_inserted(before, after):
    report = parse_pages([SUMMARY.replace(before, after)])
    assert report.profiles[0].errors()


def test_summary_does_not_replace_existing_individual_tables():
    from test_prospecciones import PAGE
    report = parse_pages([PAGE, SUMMARY])
    assert len(report.profiles) == 1
    assert report.profiles[0].official_vs30 == '754,00'
    assert report.profiles[0].source_format == ''


def test_summary_without_explicit_arrangements_is_not_guessed():
    report = parse_pages([SUMMARY.replace('1-1\n', '').replace('1-2\n', '')], allow_empty=True)
    assert not report.profiles
