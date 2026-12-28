---
name: bob
description: "Model 3D parts, props, buildings, variants and scenes with Bob from short scripts in milliseconds: checks per part, live 3D view for the team, projects with versions, pictures, GLB/STL/3MF, send to UEFN or Blender"
license: MIT
metadata:
  label: Bob
  version: 1
  author: UEFN-Ducky
  allow_redistribute: true
  managed_by: uefn-ducky
  source_plugin_id: bob
---

# Bob: model with short scripts

Bob is a small program (made by Bndrwe, MIT) that turns a few lines of script into solid 3D parts and checks them: faces, watertight, holes, volume, box. A build takes milliseconds, so you build, read the numbers, fix and build again. You work through the **bob** plugin tools (`bob_*`). Never start the Bob program yourself and never write outside the project.

## Which tool: Bob, Blender or both

Read `bob_or_blender` before you start a job when the setting `tool_choice` is `ask`. It is one question per job, never per part.

<!-- tool-choice:start -->
| Job | Tool |
|---|---|
| Solid parts, props, buildings, variants, quick pictures | **Bob** |
| Sculpting, cloth, simulation, hand edits | **Blender** |
| Mixed models (solid body, sculpted or simulated bits) | **Both**, with the same item name |
<!-- tool-choice:end -->

## First call of every job (HARD)

1. `bob_live_view(item="<what you build>")`: it shows the person the **Watch in 3D** button and answers whether your work is seen. The item ("Castle gate") is the title of the view.
2. Tell the person once, in one line: "Press **Watch in 3D** above the chat to watch."
3. Several agents on one model: **every agent passes the same `item`**. Read `teams`.

## Tools

| Tool | Use |
|---|---|
| `bob_live_view` | First call of every job. `item`, the same for the whole team |
| `bob_status` | Is Bob ready, which version, where projects live |
| `bob_spec` | Bob's own language reference: `topic` is empty, `materials`, `scene`, `anim`, `rig`, `sculta`, `cli`, or one name such as `gear` |
| `bob_build` | Builds a script into a project: `project`, `script` (whole) or `edits` (small changes to the stored script), `item`. Answers the parts with their checks, `warnings`, an `error` with line and column, and `changed` |
| `bob_batch` | Many scripts or many variants in one call: `project`, `scripts`, `sets` |
| `bob_render` | A picture: `project`, `preview` (400 px, fast), `width`, `height`, `frames`. Open it with `view_image` |
| `bob_inspect` | Reads a mesh file (GLB, STL, OBJ, ...) and reports its parts |
| `bob_export` | `project`, `format`: glb, stl, obj, 3mf, step, usdz, ply and more |
| `bob_to_uefn` / `bob_to_blender` / `bob_from_blender` | Hand a model over or take one in |
| `bob_projects`, `bob_project`, `bob_project_rename`, `bob_project_duplicate`, `bob_project_delete`, `bob_project_restore` | Projects with versions. Restore a version to go back |

## The loop

1. `bob_live_view`, then `bob_spec` once for the language (not again in the same job).
2. Write the script in parts, one named shape per part (`wheel_fl = ...`), real size in metres, bottom on z=0.
3. `bob_build`. Read the answer: no `error`, no `warnings`, every part `watertight`, `holes` and the pieces as you meant. Fix exactly what it says.
4. One look with `bob_render(preview=true)` and `view_image`. Fix the worst thing. Then the final files with `bob_export`.
5. Sizes and contact are in the boxes (`min`, `max`): a cup stands on a table when their z values meet. No render needed for that.

## Guides (`skill_read_subskill("bob", "<id>")`)

| Id | Read when |
|---|---|
| `bob_or_blender` | `tool_choice` is `ask`, or you are unsure Bob is the right tool |
| `language` | You write your first script, or a line errors |
| `parts` | Shapes, cuts, bevels, rounds, arrays: building the solid |
| `materials` | Colour, metal, glass, wood, textures, wear |
| `scenes` | Trees, characters, water, a whole scene, game-ready parts |
| `lighting_camera` | Lights, sky, camera, renders and pictures |
| `rigs_animation` | Bones, poses, walk cycles, moving parts, frames |
| `batch` | 20 variants, many sizes, a family of props |
| `live_view` | The person watches: item names, what shows when |
| `teams` | Several agents, one model: splitting by part |
| `uefn_export` | The model has to go to UEFN |
| `printing` | 3D printing: sizes in mm, watertight, thin walls, 3MF/STL |
| `fixing_errors` | An error, a warning, `WT=NO`, a cut that leaves a skin |

## Rules

- A part has **one material**: keep differently coloured pieces as separate parts.
- No dicts, no step slices. Lists join with `+`.
- Colours are sRGB: `mat(color="#89b36c")`.
- Never `load()` a path outside the project. Bob only reads the project folder.
- Big model: split by part, one agent each, the same `item`. A final agent joins and checks.
- Never one question per part or per agent. Never stop at the first build: look, then fix.
