# WPO

Run `python tools/cad/test_wpo_native.py` for AutoCAD 2027 Core Console.
Use `--engine "C:/Program Files/ZWSOFT/ZWCAD 2026/ZWCAD.exe"` for ZWCAD.
Use `--progid AutoCAD.Application.26` for the full AutoCAD 2027 checks, including
UNDO (Core Console keeps an outer SCRIPT group open, so that check is skipped there).
The runner owns and closes only its temporary process; it never captures the
screen or opens/saves a user's drawing.

Checks: rectangles, clockwise and concave contours, circles, ellipses, bulges,
wide and legacy 2D polylines; unchanged originals; no temporary entities;
mask boundary coordinates in WCS; survey coordinates, rotated UCS, elevation,
tilted planes, paper space; rejection of open, degenerate and crossing contours;
preselection, CMDECHO restoration and a single UNDO.

WPO keeps the original above a new foreground mask. It does not edit the source
geometry or change WIPEOUTFRAME. Curves are polygonal approximations at no more
than 2 degrees of curve parameter per segment; wide polylines use their centerline.
There is no associative link. Blocks/splines/3D or fitted polylines are unsupported.

Verified in AutoCAD 2027 (full CAD and geometry in Core Console) and ZWCAD 2026.
AutoCAD 2025 is not installed on the test machine; it has not been verified there.
