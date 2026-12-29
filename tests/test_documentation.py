import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DocumentationTests(unittest.TestCase):
    def test_tutorials_cover_every_published_lisp_command(self):
        data = json.loads((ROOT / "tutoriales.json").read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], 2)
        documented = set(data["comandos_lisp"])
        expected = {
            "SINCAL", "BV", "BTORIENT", "RPUENTE", "TXT-JOIN", "CSV-SC", "CEVIADA", "CPOL", "DEL-VIN", "DIMEL", "DL2",
            "DUP / DUPLICAR", "EXTRIMOUT", "MC", "MPEND", "OF2", "P0", "PLOTYA", "PND", "PNDMAKE",
            "PURGEALL", "VG", "RMLAY", "SEL-SC", "SETUP-A1", "SINCAL-ESCALAS", "ST0",
            "VRAP", "VPTOGGLE", "LAYORIGIN", "W08", "WPO", "ZE", "ZET", "ZV", "CUSTOM-PROPS", "COPY-PROPS",
            "PASTE-PROPS", "REPARAR-PROPS", "REV-EDIT", "PROPS-EDIT", "C-INICIO / C-FIN", "C0 … C9",
            "MARCA-SC", "MARCA-DE", "MARCA-UP", "MARCA-CONFIG", "REASIGNAR-MARCA", "ACTUALIZAR-MARCAS", "REVISAR-MARCAS",
        }
        self.assertEqual(documented, expected)

    def test_btorient_rotates_only_the_selected_reference(self):
        source = (ROOT / "lisps" / "BTORIENT.lsp").read_text(encoding="utf-8")
        self.assertIn("(defun c:BTORIENT", source)
        self.assertIn("vla-put-Rotation", source)
        self.assertIn("Primer punto de alineacion", source)
        self.assertIn("Segundo punto de alineacion", source)
        self.assertNotIn("vla-CopyObjects", source)
        self.assertNotIn("vla-InsertBlock", source)

    def test_tutorials_cover_every_main_interface_area(self):
        data = json.loads((ROOT / "tutoriales.json").read_text(encoding="utf-8"))
        topic_ids = {topic["id"] for topic in data["temas"]}
        expected = {
            "primer-inicio", "actualizaciones", "integracion-cad", "startup",
            "interfaz-accesibilidad",
            "master-dwg", "inventario-recursos", "procesamiento-general",
            "renombrado", "conversion-dxf", "comandos-vivo",
            "modulo-estructural", "modulo-ubicacion", "solucion-problemas",
            "diagnostico-soporte",
        }
        self.assertTrue(expected.issubset(topic_ids))

    def test_readme_describes_web_install_and_lazy_maps(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("instalador web", readme.lower())
        self.assertIn("solamente cuando se selecciona", readme.lower())


class WebInstallerConfigurationTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows release build")
    def test_dwgprops_build_matches_installed_cad_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            program_files = Path(directory)
            for year, runtime in ((2025, None), (2026, "net10.0"), (2027, "net10.0")):
                sdk = program_files / "Autodesk" / f"AutoCAD {year}"
                sdk.mkdir(parents=True)
                (sdk / "acdbmgd.dll").touch()
                if runtime:
                    (sdk / "acdbmgd.runtimeconfig.json").write_text(
                        json.dumps({"runtimeOptions": {"tfm": runtime}}), encoding="utf-8")
            script = r"""
$ErrorActionPreference = 'Stop'
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $env:SINCAL_TEST_ROOT 'tools/build_release.ps1'), [ref]$null, [ref]$null)
$function = $ast.Find({param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -eq 'Invoke-DwgPropsBuild'
}, $true)
Invoke-Expression $function.Extent.Text
function dotnet { $script:calls += ,@($args); $global:LASTEXITCODE = 0 }
$env:ProgramFiles = $env:SINCAL_TEST_PROGRAM_FILES
$AutoCAD2025SdkDir = Join-Path $env:ProgramFiles 'Autodesk\AutoCAD 2025'
$dwgYears = @(2025, 2026, 2027)
$dwgComponents = @{}
function Test-ComponentReceipt { $false }
$script:calls = @()
Invoke-DwgPropsBuild -ProjectRoot $env:SINCAL_TEST_ROOT
ConvertTo-Json -InputObject $script:calls -Depth 4 -Compress
"""
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                env=dict(os.environ, SINCAL_TEST_ROOT=str(ROOT),
                         SINCAL_TEST_PROGRAM_FILES=directory),
                capture_output=True, text=True, check=True, timeout=30)
            calls = json.loads(result.stdout)
            self.assertEqual(len(calls), 3)
            for call, year, framework in zip(calls, (2025, 2026, 2027),
                                             ("net8.0-windows", "net10.0-windows", "net10.0-windows")):
                self.assertIn(f"-p:CadTargetFramework={framework}", call)
                self.assertIn(str(ROOT / "src" / "Sincal.DwgProps" / "bin" / str(year)), call)

    def test_pyinstaller_does_not_embed_hot_resources(self):
        spec = (ROOT / "packaging" / "windows" / "SINCAL.spec").read_text(encoding="utf-8")
        self.assertIn("datas=[]", spec)
        self.assertNotIn("('mapas', 'mapas')", spec)
        self.assertNotIn("('masters', 'masters')", spec)

    def test_installer_downloads_hash_pinned_payloads(self):
        installer = (ROOT / "packaging" / "windows" / "SINCAL_Installer.iss").read_text(encoding="utf-8")
        self.assertEqual(installer.count("external download extractarchive"), 3)
        self.assertIn('Hash: "{#AppPayloadHash}"', installer)
        self.assertIn('Hash: "{#PluginPayloadHash}"', installer)

    def test_release_artifacts_are_grouped_by_version(self):
        build_script = (ROOT / "tools" / "build_release.ps1").read_text(encoding="utf-8")
        installer = (ROOT / "packaging" / "windows" / "SINCAL_Installer.iss").read_text(encoding="utf-8")
        self.assertIn('installer_output\\{0}', build_script)
        self.assertIn('/DReleaseOutputDir=', build_script)
        self.assertIn('OutputDir={#ReleaseOutputDir}', installer)

    def test_web_payload_bundles_core_resources_but_not_regional_maps(self):
        build_script = (ROOT / "tools" / "build_release.ps1").read_text(encoding="utf-8")
        self.assertIn("scripts/AUDIT.ps1", build_script)
        self.assertIn("mapas/mapas_calibrados.json", build_script)
        self.assertIn("mapas/ayuda_travesano.png", build_script)
        self.assertIn("scripts/SINCAL_ENGINE.ps1", build_script)
        self.assertIn("assets/fonts/GT Pressura Regular.ttf", build_script)
        self.assertIn("assets/fonts/GTPressura-Bold.ttf", build_script)
        self.assertIn("assets/fonts/HelveticaNeueRoman.ttf", build_script)
        self.assertIn("assets/fonts/HelveticaNeueBold.ttf", build_script)
        self.assertIn("^mapas/Region_.*\\.png$", build_script)


class MassProcessingConfigurationTests(unittest.TestCase):
    def test_scripts_resolve_selected_engine_directly(self):
        script_names = (
            "AUDIT.ps1", "BV.ps1", "DL2.ps1", "PAGESETUP-A1.ps1",
            "PUBLISH-A1.ps1", "PURGEALL.ps1", "ZE.ps1",
        )
        for name in script_names:
            script = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertIn("Get-SincalCadEngine", script, name)
            self.assertIn("Invoke-SincalCadScript", script, name)
            self.assertNotIn("$wrapperPath", script, name)

        purge = (ROOT / "scripts" / "PURGEALL.ps1").read_text(encoding="utf-8")
        self.assertNotIn('Start-Process -FilePath "cmd.exe"', purge)

    def test_publish_script_uses_numeric_temporary_page_names(self):
        publish = (ROOT / "scripts" / "PUBLISH-A1.scr").read_text(encoding="utf-8")
        self.assertIn('(strcat sincalOutputDir (itoa idx) ".pdf")', publish)
        self.assertNotIn("'\"'", publish)
        self.assertIn('(command "_.-PLOT" "_N" lay "" plotterName outPath', publish)

    def test_page_setup_scripts_do_not_require_active_document_com(self):
        for name in ("PUBLISH-A1.scr", "PAGESETUP-A1.scr"):
            script = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertIn('dictsearch (namedobjdict) "ACAD_LAYOUT"', script, name)
            self.assertNotIn("vla-get-ActiveDocument", script, name)
            self.assertNotIn("vla-get-Document", script, name)

    def test_core_console_scripts_answer_the_final_quit_prompt(self):
        script_names = (
            "AUDIT.scr", "BV.scr", "DL2.scr", "PAGESETUP-A1.scr",
            "PUBLISH-A1.scr", "PURGEALL.scr", "ZE.scr",
        )
        for name in script_names:
            script = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertTrue(script.rstrip().endswith("_.QUIT\n_Y"), name)

        purge = (ROOT / "scripts" / "PURGEALL.ps1").read_text(encoding="utf-8")
        self.assertIn("_.QUIT\n_Y", purge)

    def test_core_console_runner_enforces_its_timeout(self):
        engine = (ROOT / "scripts" / "SINCAL_ENGINE.ps1").read_text(encoding="utf-8")
        self.assertIn("[DateTime]::UtcNow.AddSeconds($TimeoutSeconds)", engine)
        self.assertIn("[DateTime]::UtcNow -ge $deadline", engine)
        self.assertIn("Stop-Process -Id $process.Id", engine)


if __name__ == "__main__":
    unittest.main()
