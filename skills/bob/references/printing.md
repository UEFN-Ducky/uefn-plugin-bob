---
description: "Read when the model is for 3D printing or a real part: millimetres, watertight, wall thickness, clearances, holes, threads, STL and 3MF"
metadata:
  label: "Bob for printing"
---

# Printing

- Start the script with `units("mm")`: numbers are then millimetres, and STL/3MF files are in mm.
- **Watertight:** every part must be watertight (`watertight` true, one piece unless you meant more). Printers refuse leaks.
- **Walls** at least 1.2 mm (0.4 mm nozzle, 3 lines). `shell(1.5)` for hollow things.
- **Fit:** parts that must fit get a gap: `assert clearance(a, b) >= 0.2`. Nut on a thread: `cut(rod | offset(0.3))`. Bob checks `assert` while it builds.
- **Overhangs** over 45 degrees need support: prefer a chamfer (`bevel(..., segs=1)`) to a flat roof.
- Threads: `thread(r_minor, pitch=, turns=)`; gears: `gear(teeth, module=, h=)`.
- **Export:** `bob_export(project, format="3mf")` keeps names and colours; `stl` for one part. A drawing with sizes: the SVG export.
- Print the sizes you care about with `print(...)` and check them against what you meant.

A bolt with an assertion:

```pipe
units("mm")
head = cyl(5, 4, z0=0) | bevel(top_rim, 0.5)
shaft = cyl(2.5, 20, z0=-20)
bolt = head | add(shaft)
nut = cyl(5, 4, z0=-4) | cut(cyl(2.8, 8, z0=-5)) | mat("steel")
assert clearance(shaft, nut) >= 0.2
```

A hollow box with a lid that fits:

```pipe
units("mm")
base = box(60, 40, 20, z0=0) | shell(2, open_top=true) | mat("plastic")
lid = box(60, 40, 2, z0=20) | mat("plastic")
```
