# SEL-SC native regression

Run `python tools/cad/test_sel_sc_native.py --progid AutoCAD.Application.26`
or `--progid ZWCAD.Application.2026`. The runner creates and closes only its
own hidden CAD instance, verifies its PID is new, and never opens a user's DWG.
No screenshots are taken. AutoCAD 2025 is not installed on the test machine.

Real dimensions cover: a sole annotation scale (no change), Enter cancellation,
three scales with an existing chosen representation, absence of the chosen scale,
locked layers, preservation of anchors/measurement/context geometry, removal of
the default scale while keeping another, view variables, one UNDO, silent native
command refusal and partial failure rollback. A failed empty group must never
undo preceding work. Tests deliberately replace the deletion helper only in the
scratch process to force refusal after a successful deletion.

The fix does not recover annotation contexts already removed by previous runs.
Removing scales intentionally can still hide a dimension in a viewport requiring
a removed scale. The command never changes CANNOSCALE, ANNOALLVISIBLE or
ANNOAUTOSCALE, nor adds scales to objects lacking the chosen one.
