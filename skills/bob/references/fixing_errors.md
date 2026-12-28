---
description: "Read when bob_build answers an error, a warning, watertight false, the wrong number of pieces or a missing hole: causes and fixes"
metadata:
  label: "Fixing Bob errors"
---

# Fixing errors and warnings

Fix until **no `error`, no `warnings`**, every part `watertight`, `pieces` and `holes` as meant (a mug with a handle has 1 hole).

| You see | Cause | Fix |
|---|---|---|
| `error` with `line` and `column` | A typo, a missing `)`, a name that does not exist | Fix exactly that place; `bob_spec("<name>")` for the arguments |
| "unknown name" | A helper with `_` used before it is defined, or a misspelled shape | Define it above; check spelling with `bob_spec` |
| Watertight false near `open_at` | Solids touch only along an edge, or a cut leaves a skin | Overlap the pieces; make the cutter pass right through |
| Extra `pieces` | A part floats off, or a cut split it | Overlap it with the body; check the boxes' z values |
| No hole where you cut | The cutter misses (a warning says "cut that misses") | Check `at=` and the cutter's size; print the boxes |
| Warning "almost touch" | Parts a hair apart | Overlap them by 1 mm or join them |
| Warning "held twice" | The same piece added twice | Remove one |
| A thin lid left over | A cut box does not clear the solid on every side | Make the cutter bigger on all sides |
| Faces of two parts flicker | They share a plane | Move one by 0.001 m or make it overlap |
| Self-crossing outline | `extrude2d` or `revolve` outline crosses itself | Fix the points order; as last resort build with `--no-strict` |
| Time or memory stop | An endless list or a huge `remesh` | Fewer segments, a bigger `voxel_size`, simpler loops |
| Reads fail | `load()` of a file outside the project | Copy the file into the project first |

## How to work

1. Read the **whole** answer, not just `ok`.
2. Fix one cause, build again, read again. Do not stack five changes.
3. The sizes tell: a cup stands on a table when the cup's min z equals the table's max z.
4. A long script with an error: `bob_build(edits=...)` changes only the broken lines and keeps the rest.
5. Stuck: `bob_project_restore(project, version)` goes back to the last good version.

A cut done right (it passes through the whole wall):

```pipe
wall = box(2, 0.2, 2, z0=0) | cut(box(0.8, 0.6, 1.2, z0=0.2)) | mat("brick")
```
