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

WPO constructs a convex envelope of selected LINE, ARC, CIRCLE, ELLIPSE and 2D
polyline entities, including open and disconnected objects. Text, dimensions,
blocks, hatches, viewports and existing wipeouts do not contribute to the outline.
Selected originals remain above the mask. No block is exploded or traversed.
Curve tangents at most 2 parameter degrees apart bound curves from outside;
wide polylines use their centerline. No associative link is created. Geometry
must lie in a plane parallel to the current UCS XY plane.

`--drawing path/to/reference.dwg` copies a reference into the temporary fixture.
Verified against a private export of PLANTA GRAL BARRANCON: 550 entities,
446 accepted geometry entities, 104 excluded. The export and original DWG
are not committed. Tests also cover disconnected lines, open polylines,
exclusion of distant annotations/blocks, and coverage between curve samples.

Verified in AutoCAD 2027 (full CAD and geometry in Core Console) and ZWCAD 2026.
AutoCAD 2025 is not installed on the test machine; it has not been verified there.
