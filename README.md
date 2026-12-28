# Bob for UEFN Ducky

Agents build 3D models from short scripts with [Bob](https://github.com/Bndrwe/bob), in milliseconds, and you
watch the whole team build live in 3D. A plugin for [UEFN Ducky](https://github.com/UEFN-Ducky), MIT licensed.

> In development. It is not in the Ducky Store yet.

## What you get

- **Agents that model.** The `bob_*` tools build a script into solid parts and check every one: faces, watertight,
  holes, volume, size. A build takes milliseconds, so an agent builds, reads the numbers, fixes and builds again.
- **Watch in 3D.** A button above the chat opens a fly-around view where every new, moved or reshaped part builds itself
  on screen. A whole team of agents building one model shows as one scene, each agent with a named cursor. The viewer is
  the same one the Blender plugin uses, so Bob and Blender parts can share a scene.
- **A Bob tab.** Projects with versions (go back to any), who is building now, the script and its values beside the
  model, pictures.
- **Projects shared with your team.** Each project is one record with its versions; teammates see changes, locks and history.
- **Pictures and files.** Previews in a second, ray-traced renders, GLB, STL, OBJ, 3MF, STEP, USDZ and more.
- **To UEFN or Blender.** Send a model to your island, or hand it to Blender for sculpting and back.
- **Skills.** A core Bob skill with 12 guides (language, parts, materials, scenes, lighting and camera, rigs and animation,
  batches, live view, teams, UEFN export, printing, fixing errors) plus art packs, so agents model well from the first script.
- **Workflows.** Make a model, 20 variants, Model to UEFN, built from Bob's own nodes.

## Bob or Blender

The setting `tool_choice` (Settings, Bob) decides what agents use when both plugins are installed:

| Setting | What happens |
|---|---|
| `ask` (default) | The agent asks once per job: Bob, Blender or both. The answer holds for the whole team |
| `bob` / `blender` | Always that one |
| `best` | The agent chooses |

Bob fits solid parts, props, buildings, variants and quick pictures. Blender fits sculpting, cloth, simulation and hand
edits. Mixed models use both, under the same item name.

## Other settings

| Setting | Default | What |
|---|---|---|
| `live_button` | on | The Watch in 3D button above chats that use Bob |
| `live_auto_open` | off | Open the 3D view by itself when a ducky starts building |

## Safe by design

Bob's program comes with the plugin, so it works at once and without internet. Its SHA-256 is checked before every start,
and it is run with a time limit, a memory cap and no access outside the project's folder. Nothing else is ever started.
The same programs are in this repository's releases, with a proof of how they were built.

## Updates

A daily workflow pulls the newest Bob into `scripts/engine/` and checks it. Nothing changes on your PC until you
approve the update.

## Layout

| Path | What |
|---|---|
| `backend/` | The plugin: engine runner, projects, tools, exports and the 3D view's data |
| `backend/programs/` | Our builds of Bob, one per system, made from `scripts/engine/` by the `engine` workflow |
| `ui/` | The Bob tab, the "Watch in 3D" button and the bundled viewer |
| `skills/` | What agents read before they model |
| `assets/` | The icon, made from Bob's logo |
| `scripts/engine/` | Our own copy of Bob's source. `upstream.json` names the upstream commit it follows |
| `tests/` | Tests of the skills: every example script in them is built with the pinned Bob |

## Develop

```text
python -m pytest tests/test_skills.py
```

The skill tests build every ```` ```pipe ```` block of the skills with the Bob in `backend/programs/`
(or the program named in `BOB_EXE`): no error, no warning.

Bob is made by Bndrwe and contributors and is MIT licensed, like this plugin. See `THIRD_PARTY.md`.
