"""Regression guards for the three PURGEALL entry points."""
import re
import unittest
from pathlib import Path
from tests.test_csv_sc import balanced_lisp

ROOT = Path(__file__).resolve().parents[1]


class PurgeAllTests(unittest.TestCase):
    def test_all_entry_points_preserve_annotation_scale_registry(self):
        for relative in ("lisps/PURGEALL.lsp", "scripts/PURGEALL.scr",
                         "scripts/PURGEALL.ps1"):
            with self.subTest(path=relative):
                source = (ROOT / relative).read_text(encoding="utf-8")
                normalized = re.sub(r'["\s]+', ' ', source).upper()
                self.assertNotIn("SCALELISTEDIT", normalized)
                self.assertNotIn("_RESET", normalized)
                self.assertNotIn("DICTREMOVE", normalized)

    def test_scale_creators_never_delete_or_redefine_existing_scales(self):
        for relative in ("lisps/SINCAL_ESCALAS.lsp", "startup/SINCAL_STARTUP.lsp"):
            source = (ROOT / relative).read_text(encoding="utf-8")
            start = source.index("  (defun SINCAL:CrearEscala ")
            end = source.index("  (setq listaEscalas", start)
            creator = source[start:end]
            self.assertIn('(if (not (SINCAL:ExisteEscala nombre))', creator)
            self.assertNotIn('"_.-SCALELISTEDIT"', creator)
            self.assertIn("'dictadd", creator)
            self.assertNotIn('"_Delete"', creator)
            self.assertNotIn('"_Y"', creator)
            self.assertNotIn('"_Reset"', creator)
            balanced_lisp(source)
        balanced_lisp((ROOT / "tests/cad/scale_registry_regression.lsp").read_text(encoding="utf-8"))

    def test_lisp_restores_original_command_echo_on_success_and_error(self):
        source = (ROOT / "lisps/PURGEALL.lsp").read_text(encoding="utf-8")
        self.assertIn('(setq old-cmdecho (getvar "CMDECHO"))', source)
        self.assertIn('(defun *error* (msg)', source)
        self.assertEqual(source.count('(setvar "CMDECHO" old-cmdecho)'), 2)

    def test_regapp_option_is_compatible_with_both_cad_engines(self):
        # ZWCAD names this option Regapp (singular); AutoCAD uses Regapps.
        # Their shared abbreviation must be used by every entry point.
        for relative in ("lisps/PURGEALL.lsp", "scripts/PURGEALL.scr",
                         "scripts/PURGEALL.ps1"):
            with self.subTest(path=relative):
                source = (ROOT / relative).read_text(encoding="utf-8")
                normalized = re.sub(r'["\s]+', ' ', source).upper()
                self.assertIn("_.-PURGE _R * _N", normalized)
                self.assertNotIn("_REGAPPS", normalized)

    def test_lisp_stops_if_native_command_is_still_waiting(self):
        source = (ROOT / "lisps/PURGEALL.lsp").read_text(encoding="utf-8")
        self.assertIn('(apply \'command args)', source)
        self.assertIn('(logand (getvar "CMDACTIVE") 1)', source)
        self.assertRegex(source, r'\(command\)\s*\(princ[\s\S]*?\(quit\)')
        self.assertEqual(source.count('(SPG:Command \'('), 2)

    def test_cmd_script_does_not_edit_scales(self):
        source = (ROOT / "scripts/PURGEALL.ps1").read_text(encoding="utf-8")
        generated = re.search(r'\$scrContent = @"\n(.*?)\n"@', source, re.S).group(1)
        self.assertNotIn("SCALELISTEDIT", generated)
        self.assertNotIn("* _Exit", generated)
        self.assertIn("_.AUDIT\n_Y\n", generated)
        self.assertIn("_.QSAVE\n_.QUIT\n_Y", generated)
        self.assertIn('[guid]::NewGuid()', source)
        self.assertIn('finally {', source)

    def test_other_scr_command_answers_are_not_concatenated(self):
        # AutoLISP expressions intentionally stay on one line. Raw command
        # prompts must not combine a free-text response and the next option.
        for path in (ROOT / "scripts").glob("*.scr"):
            with self.subTest(script=path.name):
                source = path.read_text(encoding="utf-8")
                for line in source.splitlines():
                    if line.startswith("_"):
                        self.assertNotRegex(line, r"\s", path.name)
                self.assertTrue(source.endswith("\n"), path.name)


if __name__ == "__main__":
    unittest.main()
