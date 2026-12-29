import copy
import pytest
from sincal.stratigraphy import Borehole, Horizon, Spt, StratigraphyReport
from sincal.cad.stratigraphy import stratigraphy_scene, build_stratigraphy_lisp


def record():
    return Borehole('gch', 'S-7', horizons=[Horizon(1,'0','2.50','2.50','Limo',1,'limo'),Horizon(2,'2.50','35','32.50','Grava',1,'grava')], tests=[Spt(1,'1.50','2.00','','','8','10','14','24',1)],source_format='geotecnia-chile-v1')


def test_missing_recovery_survives_roundtrip_and_is_not_drawn_as_zero():
    hole=record(); report=StratigraphyReport('source','', [hole])
    restored=StratigraphyReport.from_dict(report.to_dict())
    assert restored.to_dict()==report.to_dict()
    assert not hole.errors()
    before=copy.deepcopy(hole)
    scene=stratigraphy_scene(hole,True)
    assert scene['format']=='geotecnia-chile-v1'
    assert not any(i['color']==5 for i in scene['items'])
    assert any('RECUPERACIÓN NO PUBLICADA' in i.get('text','') for i in scene['items'])
    assert hole==before
    with pytest.raises(ValueError): build_stratigraphy_lisp(hole,'master.dwg')
    hole.reviewed=True;hole.reviewed_format=hole.drawing_format
    assert 'SINCAL-ESTRATIGRAFIA' in build_stratigraphy_lisp(hole,'master.dwg')


def test_other_formats_and_invalid_gch_data_still_fail_closed():
    hole=record();hole.source_format=''
    assert hole.errors() and not hole.drawing_format
    hole.source_format='geotecnia-chile-v1';hole.tests[0].recovered='0'
    assert hole.errors()
    hole.tests[0].recovered='';hole.horizons[1].start='3'
    assert hole.errors()


def test_pending_hatch_does_not_hide_preview_or_vs_but_still_blocks_cad():
    from sincal.web.services import Services
    from sincal.stratigraphy import VsBand
    hole=record();hole.horizons[0].material='sin_asignar'
    hole.vs_bands=[VsBand('0','30','392','392',18,'Arreglo 1-2',106)]
    checks=Services.describe_stratigraphy(StratigraphyReport('source','',[hole]))['checks'][0]
    assert checks['errors']==['Horizonte 1: confirma el material y su hatch.']
    assert checks['scene']
    assert any('VS = 392' in i.get('text','') for i in checks['scene']['items'])
    assert not any(i.get('material')=='sin_asignar' for i in checks['scene']['items'])
    hole.reviewed=True;hole.reviewed_format=hole.drawing_format
    with pytest.raises(ValueError): build_stratigraphy_lisp(hole,'master.dwg')
    cylinder = Services.describe_stratigraphy(
        StratigraphyReport('source', '', [hole]), output_mode='isometric-cylinder')['checks'][0]
    assert cylinder['errors'] == checks['errors']
    assert cylinder['scene']['output_mode'] == 'isometric-cylinder'
    assert not any(i.get('material') == 'sin_asignar' for i in cylinder['scene']['items'])
    with pytest.raises(ValueError):
        build_stratigraphy_lisp(hole, 'master.dwg', output_mode='isometric-cylinder')
    hole.horizons[1].start='3'
    assert Services.describe_stratigraphy(StratigraphyReport('source','',[hole]))['checks'][0]['scene'] is None
