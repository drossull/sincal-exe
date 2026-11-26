"""Run WPO on a disposable drawing, without touching open user documents."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


def run_com(progid, root, report, drawing=None):
    import win32api
    import win32com.client
    import win32con
    import win32process
    from test_nivel_base_native import retry, close_owned, lisp_string
    from test_of2_native import send

    before = set(win32process.EnumProcesses())
    app = win32com.client.DispatchEx(progid)
    pid = retry(lambda: win32process.GetWindowThreadProcessId(app.HWND)[1], 60)
    if pid in before:
        raise RuntimeError('Refusing to touch an existing CAD process.')
    handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE, False, pid)
    try:
        retry(lambda: setattr(app, 'Visible', False))
        doc = retry(lambda: app.Documents.Open(str(drawing)) if drawing else app.Documents.Add(), 60)
        send(doc, f'(setq WPOT:report {lisp_string(report)} WPOT:reference {"T" if drawing else "nil"})\n'
             f'(load {lisp_string(root / "lisps/WPO.lsp")})\n'
             f'(load {lisp_string(root / "tests/cad/wpo_regression.lsp")})\n')
        send(doc, '(WPOT:CommandPrepare)\n')
        send(doc, '(progn (c:WPO) (WPOT:CommandCheck))\n')
        send(doc, '_.U\n(WPOT:Finish)\n')
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            text = report.read_text(errors='replace') if report.exists() else ''
            if 'WPO-TEST DONE' in text:
                print(text)
                return 0 if 'WPO-TEST DONE failures=0' in text and 'FAIL ' not in text else 1
            time.sleep(.25)
        raise TimeoutError(f'Native checks incomplete: {report}')
    finally:
        close_owned(app, handle, pid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', default=r'C:\Program Files\Autodesk\AutoCAD 2027\accoreconsole.exe')
    parser.add_argument('--progid', help='Owned full CAD instance; also verifies UNDO outside SCRIPT')
    parser.add_argument('--drawing', type=Path, help='Read-only reference copied to a disposable test DWG')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    folder = Path(tempfile.mkdtemp(prefix='sincal-wpo-test-'))
    report = folder / 'report.txt'
    drawing = None
    if args.drawing:
        drawing = folder / 'WPO_REFERENCE.dwg'
        shutil.copy2(args.drawing, drawing)
    print(f'Report: {report}', flush=True)
    if args.progid:
        return run_com(args.progid, root, report, drawing)
    script = folder / 'run.scr'
    source = (f'(setq WPOT:report "{report.as_posix()}" WPOT:reference {"T" if drawing else "nil"})\n'
              f'(load "{(root / "lisps/WPO.lsp").as_posix()}")\n'
              f'(load "{(root / "tests/cad/wpo_regression.lsp").as_posix()}")\n')
    source += '(WPOT:CommandPrepare)\n(progn (c:WPO) (WPOT:CommandCheck))\n(command "_.U")\n(WPOT:Finish)\n'
    zwcad = Path(args.engine).name.lower() == 'zwcad.exe'
    if zwcad:
        if not drawing:
            drawing = folder / 'WPO_TEST.dwg'
            template = Path(args.engine).parent / 'UserDataCache/en-US/Template/zwcadiso.dwt'
            shutil.copy2(template, drawing)
        # Guard against single-instance forwarding to a user's document.
        guard = ('(= (strcase (vl-string-translate "\\\\" "/" '
                 '(strcat (getvar "DWGPREFIX") (getvar "DWGNAME")))) '
                 f'(strcase "{drawing.as_posix()}"))')
        source = ''.join(f'(if {guard} {line})\n' for line in source.splitlines())
        command = [args.engine, str(drawing), '/b', str(script)]
    else:
        # Core Console keeps a SCRIPT undo group open. Full CAD is checked via COM.
        source = source.replace('(command "_.U")', '(setq WPOT:skipUndo T)')
        command = [args.engine, '/s', str(script), '/l', 'en-US']
        if drawing:
            command += ['/i', str(drawing)]
    if not zwcad:
        source += '_QUIT\n_Yes\n'
    script.write_text(source, encoding='ascii')
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    with (folder / 'console.bin').open('wb') as output:
        process = subprocess.Popen(command, cwd=folder, stdout=output,
                                   stderr=subprocess.STDOUT, startupinfo=startup)
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                text = report.read_text(errors='replace') if report.exists() else ''
                if 'WPO-TEST DONE' in text or process.poll() is not None:
                    break
                time.sleep(.25)
            else:
                raise TimeoutError(f'Native checks incomplete: {folder}')
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    print(text)
    return 0 if 'WPO-TEST DONE failures=0' in text and 'FAIL ' not in text else 1


if __name__ == '__main__':
    raise SystemExit(main())
