---
description: "Read before you model when the person watches: the Watch in 3D button, item names, part names, what shows when, what to do when nothing shows"
metadata:
  label: "Bob live view"
---

# Showing your work live

The person watches in **Watch in 3D**, a fly-around view where every new, moved or reshaped part builds itself on screen. It floats above the chat while you use Bob.

1. **First call of the job: `bob_live_view(item="<what you build>")`.** The item is the title of the view. Give the same one for every agent on the model.
2. Tell the person once: "Press **Watch in 3D** above the chat to watch."
3. **Name every part when you create it** (`wheel_fl`, never `part3`): the view shows the name of the part you work on and puts your cursor there.
4. Build in steps: `bob_build` after each finished part. The view shows what each build changed (`changed`), so many small builds read better than one big one at the end.
5. `bob_build` always passes your `item`. A build without it is not seen by the team.

## What shows when

- Builds with an error show nothing new. Fix and build again.
- Several agents: each has a named cursor. Parts of all agents are in one view.
- Pictures from `bob_render` do not replace the model in the view.

## Nothing shows?

- `bob_live_view` again: it says whether your work is seen. Check you used the same `item` as the others.
- The person closed the button: `bob_live_view(show=true)` brings it back. Do this only when they ask.
- The view is a viewer: it never edits. Changes always come from `bob_build`.
- Never tell the person to restart anything.

Quick helpers (read-only agents that look things up) never build: their work appears under your name.
