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

MLEADER coverage creates a native object, retains a non-default annotation
scale, verifies its context geometry and default-representation flag, then
checks that MOVE by 500 units moves 500 units in both axes. A rejected final
integrity check must restore the original object and all annotation contexts.

## Investigation of doubled MLEADER displacement (2026-12-01)

A private sample reproduced MOVE 500 -> 1000 in AutoCAD 2026, including after
removing all LISP reactors. It contained a single 1:75 context with its default
flag cleared, while the entity retained a base scale of 50. ANNORESET and AUDIT
did not repair it. Toggling Annotative off/on through the native property API
restored the default representation and correct movement without moving the
object. This was verified on all 22 MLEADER in that drawing, including nine
nested in block definitions; 13 model-space objects needed repair.

This identifies an inconsistent saved annotation state, **not the historical
operation that created it**. The flag alone is not proof of the internal cause:
editing that flag directly did not fix the sample. Do not patch context DXF.

Controlled tests on repaired copies did not reproduce damage when adding an
existing scale (including twice), adding/deleting another scale, removing the
default scale while retaining another, changing CANNOSCALE, rotating or scaling.
New MLEADER using the same style worked correctly. Tests in ZWCAD 2026 and a
ZWCAD-save/AutoCAD-reopen round trip also retained correct movement. Code review
found no MOVE override or MLEADER transformation reactor in SINCAL. MPEND rotates
explicitly selected MLEADER; the marks reactor handles its managed block objects.
No specific SINCAL LISP has been proven to create this defect.

SEL-SC now also rejects and rolls back a cleanup whose remaining MLEADER context
is not marked as the default. This protects this command's output; it is not a
global MOVE replacement, an automatic drawing repair, or a guarantee against
damage caused by other commands/imported objects. The user's private DWG and
diagnostic exports are deliberately not included in the repository.

The fix does not recover annotation contexts already removed by previous runs.
Removing scales intentionally can still hide a dimension in a viewport requiring
a removed scale. The command never changes CANNOSCALE, ANNOALLVISIBLE or
ANNOAUTOSCALE, nor adds scales to objects lacking the chosen one.
