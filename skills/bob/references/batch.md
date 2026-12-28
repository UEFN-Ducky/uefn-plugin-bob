---
description: "Read when you need many models or sizes at once: 20 variants of one prop, a family of buildings, a table of sizes, with one call"
metadata:
  label: "Bob batches and variants"
---

# Many at once

Make the one script good first. Then `bob_batch` builds all variants in one call, one process, and answers one result per variant. A failing variant does not stop the others.

1. Put the numbers that change at the **top** of the script as plain assignments: `w = 1.2`, `top = "walnut"`. Bob replaces the **first top-level** assignment of a name.
2. `bob_batch(project, scripts=[...])` for different scripts, or `sets=["w=0.8", "w=1.6;top=\"steel\"", ...]` for variants of the project's script. A set is any expression: `"w=2"`.
3. Read every answer: `error`, `warnings`, `watertight`. Fix the script, not the single variant.
4. A good set: sizes, material, count of floors, seed for random parts (`seed = 3` and `rand(i, seed=seed)`).

A shelf that takes its size and wood from the top lines (try it with sets such as `"w=0.8"`, `"w=1.6;wood=\"walnut\""`):

```pipe
w = 1.2
n = 4
wood = "wood"
_side = box(0.03, 0.3, 1.8, z0=0)
shelf = _side | add(_side, at=[(w,0,0)]) | add(box(w, 0.3, 0.03, z0=0), at=[(w/2, 0, 0.3*i) for i in range(n)]) | mat(wood)
```

Variants with a seed:

```pipe
seed = 1
rocks = join([icosphere(0.2 + 0.1*rand(i, seed=seed), 1, at=(0.4*i, 0.1*rand(i+9, seed=seed), 0.15)) for i in range(5)]) | mat("concrete")
```

Same item name for all, and name projects by what varies: `shelf_a`, `shelf_b`. Duplicate a project (`bob_project_duplicate`) when a variant needs its own script.
