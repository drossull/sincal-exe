"""Test the level prefix in saved master definitions and a fresh DBX import."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import uuid

import pywintypes
import win32api
import win32com.client
import win32con
import win32process

from test_nivel_base_native import close_owned, lisp_string, retry


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--progid', default='AutoCAD.Application.25')
    parser.add_argument('--master', type=Path, default=root / 'masters/FORMATOS ANOTATIVOS ACAD_2025.dwg')
    args = parser.parse_args()
    source = args.master.resolve(strict=True)
    original = hashlib.sha256(source.read_bytes()).hexdigest()
    folder = Path(tempfile.mkdtemp(prefix='sincal-nivel-prefix-test-'))
    scratch, import_source, report = [folder / n for n in ('scratch.dwg', 'import.dwg', 'report.txt')]
    shutil.copy2(source, scratch)
    shutil.copy2(source, import_source)
    # Use the existing SINCAL trusted directory, without changing SECURELOAD.
    trusted = Path(os.environ['APPDATA']) / 'Estandar SINCAL'
    if not trusted.is_dir():
        raise RuntimeError('Install SINCAL CAD resources before running the native test.')
    token = uuid.uuid4().hex
    helpers = [trusted / f'NIVEL_PREFIX_TEST_{token}_{n}.lsp' for n in ('update', 'test')]
    app = handle = watchdog = None
    print(f'Report: {report}', flush=True)
    try:
        for src, dst in zip((root / 'lisps/UPDATEBLOCK.lsp', root / 'tests/cad/nivel_prefix_regression.lsp'), helpers):
            shutil.copy2(src, dst)
        before = set(win32process.EnumProcesses())
        app = win32com.client.DispatchEx(args.progid)
        pid = retry(lambda: win32process.GetWindowThreadProcessId(app.HWND)[1], 60)
        if pid in before:
            raise RuntimeError('Refusing to use an existing user CAD process.')
        handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE, False, pid)
        # A modal CAD call can block COM before the report polling loop starts.
        watchdog = threading.Timer(240, lambda: win32api.TerminateProcess(handle, 1))
        watchdog.daemon = True
        watchdog.start()
        retry(lambda: setattr(app, 'Visible', False))
        doc = retry(lambda: app.Documents.Open(str(scratch)), 60)
        for phase in ('MASTER', 'IMPORT'):
            if phase == 'IMPORT':
                doc = retry(lambda: app.Documents.Add(), 60)
            retry(doc.Activate)
            command = '(progn ' + ' '.join(f'(load {lisp_string(p)})' for p in helpers)
            command += f' (SNP:Run "{phase}" {lisp_string(import_source)} {lisp_string(report)}))\n'
            send = retry(lambda: doc.SendCommand)
            deadline = time.monotonic() + 30
            while True:
                try:
                    send(command)
                    break
                except pywintypes.com_error as exc:
                    # RPC_E_CALL_REJECTED means CAD refused dispatch, so no
                    # command ran. Never retry any ambiguous delivery error.
                    if exc.hresult != -2147418111 or time.monotonic() >= deadline:
                        raise
                    time.sleep(.5)
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                content = report.read_text(errors='replace') if report.exists() else ''
                if 'ERROR ' in content:
                    raise RuntimeError(content)
                match = re.search(rf'^DONE {phase} checks=(\d+) failures=(\d+)$', content, re.M)
                if match:
                    print(match.group(0), flush=True)
                    if int(match[2]):
                        raise AssertionError(content)
                    break
                time.sleep(.5)
            else:
                raise TimeoutError(f'{phase} timed out; report: {report}')
        assert original == hashlib.sha256(source.read_bytes()).hexdigest(), 'Source master changed'
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if handle is not None:
            close_owned(app, handle, pid)
        for path in helpers:
            path.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
