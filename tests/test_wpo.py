from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_csv_sc import balanced_lisp

ROOT = Path(__file__).resolve().parents[1]


class WpoTests(unittest.TestCase):
    def test_syntax(self):
        for name in ('lisps/WPO.lsp', 'tests/cad/wpo_regression.lsp'):
            balanced_lisp((ROOT / name).read_text())

    def test_distribution_and_loaders(self):
        from tools.export_distribution import discover_resources
        from sincal.resources import write_cad_loaders
        self.assertIn('lisps/WPO.lsp', discover_resources(ROOT))
        with tempfile.TemporaryDirectory() as folder:
            with patch('sincal.resources.ruta_cad_usuario',
                       side_effect=lambda *parts: str(Path(folder).joinpath(*parts))):
                write_cad_loaders(['lisps/WPO.lsp'])
            for name in ('acaddoc.lsp', 'zwcaddoc.lsp'):
                self.assertIn('/lisps/WPO.lsp', (Path(folder) / name).read_text())
