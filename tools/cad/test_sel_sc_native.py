"""SEL-SC regression in an owned hidden CAD, never an open user document."""
import argparse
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
    report = Path(tempfile.mkdtemp(prefix='sincal-selsc-test-')) / 'report.txt'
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
        phase(f'(setq DEAT:report {lisp_string(report)} DEAT:zwcad {"T" if "ZWCAD" in args.progid.upper() else "nil"})\n'
              f'(load {lisp_string(root / "lisps/SEL-SC.lsp")})\n'
              f'(load {lisp_string(root / "tests/cad/sel_sc_regression.lsp")})\n'
              '(DEAT:Prepare)\n', 'READY')
        phase('(DEAT:RunSingle)\n', 'SINGLE DONE')
        phase('(DEAT:Select)\n(c:SEL-SC)\n\n(DEAT:CancelCheck)\n', 'CANCEL DONE')
        phase('(DEAT:Clean)\n', 'CLEAN DONE')
        phase('_.U\n(DEAT:UndoCheck)\n', 'UNDO DONE')
        phase('(DEAT:CleanAlternate)\n', 'ALTERNATE DONE')
        phase('_.U\n(DEAT:UndoCheck)\n', 'UNDO DONE')
        phase('(DEAT:MLeader)\n', 'MLEADER DONE')
        phase('(DEAT:Failure)\n', 'DONE failures=')
        content = report.read_text(errors='replace')
        print(content)
        return 0 if 'DONE failures=0' in content and 'FAIL ' not in content else 1
    finally:
        watchdog.cancel()
        close_owned(app, handle, pid)


if __name__ == '__main__':
    raise SystemExit(main())
