# WPO

Run `python tools/cad/test_wpo_native.py` for AutoCAD 2027 Core Console.
Use `--engine "C:/Program Files/ZWSOFT/ZWCAD 2026/ZWCAD.exe"` for ZWCAD.
Use `--progid AutoCAD.Application.26` to check full AutoCAD, including one UNDO.
`--drawing path/to/reference.dwg` copies a private reference into the disposable
fixture; no original drawing is modified or committed. No screen capture.

WPO nodes selected lines and sampled curves at their intersections, deduplicates
edges and walks a planar half-edge graph. It selects the largest exterior face,
removes dangling branches and preserves concavities. No convex hull is used.
Open entities work when they collectively enclose areas. Only numerical gaps
(up to max(1e-8, selection span * 1e-8) drawing units) are joined. Large gaps are
not invented; separate components other than the largest are not masked.
Other connected enclosed geometry can affect the result: this is geometric
reconstruction, not semantic recognition of bridge components.

Text, dimensions, blocks, hatches, viewports and existing wipeouts are excluded
from the outline. Selected originals stay above the mask and are unchanged.
No block is exploded or traversed. Curves use tangent segments at most 2
parameter degrees apart. Wide polylines use their centerline. Geometry must be
planar and parallel to UCS XY. Input, intersection and output complexity limits
bound the work. Failures remove only this operation's temporary objects.

Regression fixtures cover fragmented bridge edges, overlapping/duplicate edges,
intersecting extended axes, concave wings, both end structures, ignored text and
blocks, unbounded input rejection, primitive curve conversion, survey coordinates,
UCS rotation, elevation, tilted planes, paper space, preselection and one UNDO.
The private Barrancon reference checks both access slabs, exclusion of the extended
axis, exterior area and unchanged sources (550 selected / 446 geometry entities).
The runner exports the computed reference boundary next to its temporary report
for visual comparison with the source. The former convex-hull containment test
was removed because it incorrectly rewarded including unrelated extended axes.

AutoCAD 2025 is not installed on this machine; it has not been tested here.
