from pathlib import Path
import unittest
from tests.test_csv_sc import balanced_lisp

ROOT = Path(__file__).resolve().parents[1]


class SelScSyntaxTests(unittest.TestCase):
    def test_lisp_and_native_regression_syntax(self):
        for name in ('lisps/SEL-SC.lsp', 'tests/cad/sel_sc_regression.lsp'):
            with self.subTest(name=name):
                balanced_lisp((ROOT / name).read_text(encoding='utf-8'))
