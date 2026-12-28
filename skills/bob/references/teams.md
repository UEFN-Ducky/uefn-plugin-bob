---
description: "Read when four or more parts are independent or several agents model one thing: how to split by part, share one item and one project, and join"
metadata:
  label: "Bob with a team"
---

# Several agents, one model

Bob builds in milliseconds, so one agent is often fastest. Use a team only when parts are really independent (a car: body, four wheels, interior; a street: ten houses).

## Split

1. The lead writes the **frame**: the item name, the real size, the origin (bottom on z=0, front toward -y), the colours, the list of parts with their names and where each one sits.
2. **One agent per part or per group of parts**, each in its own project (`<item>_wheels`, `<item>_body`). Never two agents in one script: a build replaces the script.
3. **Every agent passes the same `item`** to `bob_live_view` and `bob_build`. The person then sees all parts in one view, each agent with a named cursor.
4. Parts have unique names across the team (`wheel_fl` is only made by the wheels agent).
5. Projects are shared with the team: any agent can read another's with `bob_project(project)` and see its script. Files in the project folder that the script loads are shared too.

## Join

One final agent: reads the scripts of the others, copies them into one project (paste each part's lines under a comment, helpers first), builds once, and checks that nothing overlaps wrongly and nothing floats: the boxes must meet where parts touch. Then `bob_export` or `bob_to_uefn`.

## Rules

- Sub-agents that only look things up (real sizes, facts) are read-only quick helpers; they never build.
- Never one question per agent to the person: the tool choice was decided once for the whole job (`bob_or_blender`).
- Do not restart anything when the view is empty: check the `item`.
- A failing build of one agent does not block the others: they keep their projects.
