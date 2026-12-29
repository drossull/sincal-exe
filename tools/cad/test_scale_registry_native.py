"""Scale registry regression in an owned hidden CAD, never an open user document."""
import argparse
import re
from pathlib import Path
import tempfile
import time
import threading
import win32api
import win32com.client
import win32con
import win32process
from test_nivel_base_native import retry, close_owned, lisp_string
from test_of2_native import send


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--progid', default='AutoCAD.Application.26')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    report = Path(tempfile.mkdtemp(prefix='sincal-scale-registry-')) / 'report.txt'
    print(f'Report: {report}', flush=True)
    existing = set(win32process.EnumProcesses())
    app = win32com.client.DispatchEx(args.progid)
    pid = retry(lambda: win32process.GetWindowThreadProcessId(app.HWND)[1], 60)
    if pid in existing:
        raise RuntimeError('Refusing to use an existing CAD process')
    handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE, False, pid)
    # SendCommand can block in a native prompt; bound the entire owned process.
    watchdog = threading.Timer(90, lambda: win32api.TerminateProcess(handle, 1))
    watchdog.daemon = True
    watchdog.start()
    try:
        retry(lambda: setattr(app, 'Visible', False))
        doc = retry(lambda: app.Documents.Add(), 60)
        def phase(command, marker):
            start = len(report.read_text(errors='replace')) if report.exists() else 0
            send(doc, command)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                content = report.read_text(errors='replace') if report.exists() else ''
                if 'FAIL runtime:' in content:
                    raise RuntimeError(content)
                if marker in content[start:]:
                    return
                time.sleep(.2)
            raise TimeoutError(f'{marker}: {report}')
        startup = (root / 'startup/SINCAL_STARTUP.lsp').read_text(encoding='utf-8')
        start = startup.index('(defun SINCAL:GenerarEscalas ')
        end = startup.index(';;; 4.', start)
        function = startup[start:end].rsplit(';;; ===', 1)[0]
        phase(f'(setq DEAT:report {lisp_string(report)} DEAT:zwcad {"T" if "ZWCAD" in args.progid.upper() else "nil"})\n'
              f'(load {lisp_string(root / "lisps/SEL-SC.lsp")})\n'
              f'(load {lisp_string(root / "lisps/PURGEALL.lsp")})\n'
              f'(load {lisp_string(root / "lisps/SINCAL_ESCALAS.lsp")})\n'
              f'(load {lisp_string(root / "tests/cad/sel_sc_regression.lsp")})\n'
              f'(load {lisp_string(root / "tests/cad/scale_registry_regression.lsp")})\n'
              + function + '\n(SRT:Prepare)\n', 'SRT READY')
        phase('(SRT:Run)\n', 'DONE failures=')
        for relative in ('scripts/PURGEALL.scr', 'scripts/PURGEALL.ps1'):
            body = (root / relative).read_text(encoding='utf-8')
            if relative.endswith('.ps1'):
                body = re.search(r'\$scrContent = @"\n(.*?)\n"@', body, re.S).group(1)
            # Test the real cleanup body; this owned fixture must stay open for assertions.
            body = body.split('_.QSAVE')[0]
            phase(body + f'(SRT:Check "{relative}")\n(DEAT:Log "BATCH DONE")\n', 'BATCH DONE')
        content = report.read_text(errors='replace')
        print(content)
        return 0 if 'DONE failures=0' in content and 'FAIL ' not in content else 1
    finally:
        watchdog.cancel()
        close_owned(app, handle, pid)


if __name__ == '__main__':
    raise SystemExit(main())
