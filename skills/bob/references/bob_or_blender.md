---
description: "Read at the start of a modeling job when the setting tool_choice is ask: when to ask the person Bob, Blender or both, and when not to ask"
metadata:
  label: "Bob or Blender"
---

# Bob, Blender or both

The setting `tool_choice` has four values: `ask` (default), `bob`, `blender`, `best`.

| Setting | You do |
|---|---|
| `bob` | Use Bob. No question |
| `blender` | Use Blender. No question |
| `best` | Choose by the table below yourself. No question |
| `ask` | Ask once (below), unless one of the "no question" cases holds |

<!-- tool-choice:start -->
| Job | Tool |
|---|---|
| Solid parts, props, buildings, variants, quick pictures | **Bob** |
| Sculpting, cloth, simulation, hand edits | **Blender** |
| Mixed models (solid body, sculpted or simulated bits) | **Both**, with the same item name |
<!-- tool-choice:end -->

## Ask once per job (HARD)

With `ask`, ask **one** question through `ducky_ask_user`, with **your own suggestion first** (from the table) and its reason in a few words:

```text
question: "Crate with panels: which tool?"
options:  "Bob (suggested): solid parts build in milliseconds" | "Blender" | "Both"
```

- The answer holds for the **whole job and the whole team**. Pass it on to every agent you start.
- **Never** one question per part or per agent.
- Both: the same `item` name in `bob_live_view` and `blender_live_view`; Bob builds the solid parts, then `bob_to_blender(project)` hands them over for sculpting or simulation; in the other direction `bob_from_blender(project, file)`.

## No question when

- The person named a tool ("in Blender", "with Bob").
- Only one of the plugins is installed or enabled: use it, and say so in one line.
- You are a team member and your lead's brief already says which tool.
- Their earlier answer in this job exists.

If neither tool fits (an AI-generated mesh is wanted), say so and offer the Store plugin that does it.
