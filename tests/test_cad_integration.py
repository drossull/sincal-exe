import os
from unittest.mock import patch

import pytest

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows CAD profiles')


def test_trusts_lisp_subdirectories_without_duplicates_or_changing_security():
    from sincal.cad import integration
    profile = r'Software\Autodesk\AutoCAD\R25.1\ACAD-9101:409\Profiles\Test\Variables'
    values = {'ACAD': r'C:\Existing\Support', 'TRUSTEDPATHS': r'C:\Existing\Trusted', 'SECURELOAD': 1}
    def read(key, name):
        return values[name], integration.winreg.REG_SZ
    def write(key, name, reserved, kind, value):
        values[name] = value
    with patch.object(integration, 'REGISTRY_ROOTS', ('test',)), \
            patch.object(integration, '_walk_registry', return_value=[(profile, object())]), \
            patch.object(integration.winreg, 'QueryValueEx', side_effect=read), \
            patch.object(integration.winreg, 'SetValueEx', side_effect=write):
        assert len(integration.registrar_ruta_cad_usuario()) == 2
        assert integration.registrar_ruta_cad_usuario() == ()
    root = integration.RUTA_CAD_USUARIO
    assert values['ACAD'].split(';') == [r'C:\Existing\Support', root]
    assert values['TRUSTEDPATHS'].split(';') == [r'C:\Existing\Trusted', root,
        os.path.join(root, 'lisps'), os.path.join(root, 'startup')]
    assert values['SECURELOAD'] == 1
