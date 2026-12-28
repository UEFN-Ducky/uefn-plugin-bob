"""Who builds together: one item or one team is one scene and one row in the tab."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "backend"

# chat -> title, the group it sits in, its lead (for a group), is it a group
CHATS = {
    "team": ("Hypercar team", "", "boss", "1"), "boss": ("Boss", "team", "", ""),
    "inside": ("Interior team", "team", "seats", "1"), "seats": ("Seats", "inside", "", ""), "belts": ("Belts", "inside", "", ""),
    "wheels": ("Wheels", "", "", ""), "body": ("Body", "", "", ""), "interior": ("Interior", "", "", ""), "lamp": ("Lamp", "", "", ""),
}


@pytest.fixture()
def crew(monkeypatch: pytest.MonkeyPatch):
    for name in [n for n in sys.modules if n.startswith("bob_crew_test")]:
        del sys.modules[name]
    spec = importlib.util.spec_from_file_location("bob_crew_test", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
    plugin = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, plugin)
    spec.loader.exec_module(plugin)
    mod = plugin.view.crew
    monkeypatch.setattr(mod.studio, "chat_meta", lambda c: dict(zip(("title", "group", "lead", "is_group"), CHATS.get(c, ("", "", "", "")), strict=True)))
    yield mod
    plugin.view.unload()


def build(crew, root: Path, chat: str, *parts: str, done: bool = True) -> None:
    lv = crew.live_view
    base = lv.feed_base(root, chat)
    (base / "runs").mkdir(parents=True, exist_ok=True)
    objects = [{"id": p, "mesh": f"mesh:{chat}-{p}", "materials": [], "matrix": [chat, p], "wire": False} for p in parts]
    (base / "runs" / f"{int(lv.time.time() * 1000)}-1.json").write_text(
        json.dumps({"rev": 1, "done": done, "script": f"{chat}.pipe", "objects": objects, "materials": {}}))


def scene(crew, root: Path, chat: str) -> dict[str, str]:
    out = crew.live_view.together(crew.feeds(str(root), chat), lean=True)
    return {o["id"]: o["by"].partition("#")[0] for o in out.get("objects", [])}


def test_agents_on_one_item_share_a_scene_and_a_row(crew, tmp_path: Path) -> None:
    folder = str(tmp_path)
    for chat, item in (("wheels", "Hypercar"), ("body", " hypercar "), ("interior", "HYPERCAR"), ("lamp", "Street lamp")):
        crew.set_item(folder, chat, item)
        build(crew, tmp_path, chat, f"{chat} part", "bolt", done=chat != "body")
    assert crew.mates(folder, "wheels") == ["wheels", "body", "interior"]
    for chat in ("wheels", "body", "interior"):
        seen = scene(crew, tmp_path, chat)
        assert {k: v for k, v in seen.items() if "part" in k} == {"wheels part": "wheels", "body part": "body", "interior part": "interior"}
        assert len(seen) == 6, "three bolts in three places are three parts"
    assert scene(crew, tmp_path, "lamp") == {"lamp part": "lamp", "bolt": "lamp"}
    rows = {r["item"].strip().casefold(): r for r in crew.builds(folder, crew.studio.runs(tmp_path))}
    car = rows["hypercar"]
    assert len(rows) == 2 and set(car["chats"]) == {"wheels", "body", "interior"}
    assert (car["agents"], car["parts"], car["live"], car["running"], car["chat"], car["script"]) == (3, 6, 1, True, "body", "body.pipe")
    assert (rows["street lamp"]["agents"], rows["street lamp"]["title"], rows["street lamp"]["running"]) == (1, "Lamp", False)


def test_a_group_in_a_group_is_one_scene_with_sub_agents_under_their_lead(crew, tmp_path: Path) -> None:
    folder = str(tmp_path)
    for chat in ("boss", "seats", "belts", "lamp"):
        build(crew, tmp_path, chat, f"{chat} part")
    for chat in ("boss", "seats", "belts", "team"):
        assert set(scene(crew, tmp_path, chat)) == {"boss part", "seats part", "belts part"}, chat
    leads = {a["id"]: (a["lead"] or {}).get("id") for a in crew.live_view.together(crew.feeds(folder, "belts"), lean=True)["agents"]}
    assert leads == {"boss#0": None, "seats#0": "boss#0", "belts#0": "seats#0"}
    runs = [r for r in crew.studio.runs(tmp_path) if r["chat"] != "lamp"]
    for last in range(3):  # whoever built last
        (row,) = crew.builds(folder, runs[last:] + runs[:last])
        assert (row["title"], set(row["chats"])) == ("Boss", {"boss", "seats", "belts"})
    crew.set_item(folder, "seats", "Hypercar")
    for last in range(3):
        (row,) = crew.builds(folder, runs[last:] + runs[:last])
        assert (row["title"], row["item"], row["agents"]) == ("Hypercar", "Hypercar", 3)
    assert set(crew.watchers(folder, "belts")) == {"belts", "inside", "team", "seats", "boss"}


def test_a_teammate_with_another_item_builds_something_else(crew, tmp_path: Path) -> None:
    folder = str(tmp_path)
    for chat in ("boss", "seats", "belts"):
        build(crew, tmp_path, chat, f"{chat} part")
    crew.set_item(folder, "boss", "Hypercar")
    crew.set_item(folder, "belts", "Crane")
    assert set(scene(crew, tmp_path, "boss")) == {"boss part", "seats part"}
    crew.set_item(folder, "belts", "")
    assert crew.item_of(folder, "belts") == "Crane", "an empty item keeps the last one"


def test_the_team_shows_who_has_built_nothing_yet(crew, tmp_path: Path) -> None:
    folder = str(tmp_path)
    build(crew, tmp_path, "seats", "seat")
    rows = {r["id"]: r for r in crew.team(folder, "seats", ["belts", "lamp", "team"], ["seats"])}
    assert set(rows) == {"seats", "belts", "boss"} and rows["belts"]["active"] and rows["belts"]["lead"]["id"] == "seats"


def test_an_old_build_shows_only_to_its_own_chat(crew, tmp_path: Path) -> None:
    folder = str(tmp_path)
    for chat in ("wheels", "body"):
        crew.set_item(folder, chat, "Hypercar")
        build(crew, tmp_path, chat, f"{chat} part")
    days_ago = crew.live_view.time.time() - 3 * crew.studio.DAY_S
    (run,) = (tmp_path / "body" / "runs").iterdir()
    crew.live_view.os.utime(run, (days_ago, days_ago))
    assert set(scene(crew, tmp_path, "wheels")) == {"wheels part"}
    assert set(scene(crew, tmp_path, "body")) == {"wheels part", "body part"}
