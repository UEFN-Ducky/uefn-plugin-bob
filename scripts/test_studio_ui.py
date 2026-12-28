"""The Bob tab in a real (headless) browser: the shipped page in a sandboxed iframe like the app's,
with stand-ins for the app's side of the bridge, for Ducky's UI kit and for the 3D viewer (which
has its own test)."""

from __future__ import annotations

import functools
import http.server
import json
import re
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
DARK = {"bg": "#15161a", "card": "#1e2026", "fg": "#eeeeee", "fg-dim": "#aaaabb", "muted": "#777788", "border": "#333845",
        "border-focus": "#66aaff", "accent": "#66aaff", "green": "#44cc88", "red": "#ee5555", "radius-sm": "8px", "tab-active": "#2a2d36"}
LIGHT = {**DARK, "bg": "#fafafa", "card": "#ffffff", "fg": "#111111", "accent": "#0055cc", "border": "#d0d0d8", "tab-active": "#e4e6ee"}

# What the page uses of Ducky's kit, with the kit's own shapes.
KIT = """(() => {
  const CH = "uefn-plugin-ui", waits = {}, hears = [], root = document.documentElement; let n = 0;
  const theme = (vars) => { for (const [k, v] of Object.entries(vars || {})) root.style.setProperty("--" + k, v); };
  theme(%s);
  document.head.insertAdjacentHTML("beforeend", `<style>.dk-layout{display:flex;gap:6px;padding:6px;box-sizing:border-box}
    .dk-sidebar{overflow:auto;width:220px}.dk-sidebar--right{order:2}.dk-main{flex:1;min-width:0;overflow:auto}</style>`);
  addEventListener("message", (e) => {
    const d = e.data; if (!d || d.channel !== CH) return;
    if (waits[d.id]) { const [ok, no] = waits[d.id]; delete waits[d.id]; d.ok ? ok(d.result) : no(new Error(d.error)); }
    if (!d.event) return;
    if (d.event.type === "appearance_theme") theme(d.event.vars);
    if (d.event.type === "panel.visibility") root.toggleAttribute("data-dk-hidden", !d.event.visible);
    hears.forEach((fn) => fn(d.event));
  });
  const call = (method, params) => new Promise((ok, no) => { const id = "dk-" + ++n; waits[id] = [ok, no];
    parent.postMessage({channel: CH, id, method, params: params || {}}, "*"); });
  const rpc = (method, params) => call("plugin.call", {method, params: params || {}}).then((out) => {
    if (out && out.ok === false) throw new Error(out.error || "That didn't work"); return out; });
  const el = (role, label) => { const e = document.createElement("div"); e.setAttribute("role", role); e.setAttribute("aria-label", label); e.tabIndex = 0; return e; };
  const slider = (o) => { const e = el("slider", o.label); let v;
    const places = (String(o.step).split(".")[1] || "").length;
    const set = (x, fire) => { v = +(Math.round((Math.max(o.min, Math.min(o.max, x)) - o.min) / o.step) * o.step + o.min).toFixed(places);
      e.setAttribute("aria-valuenow", v); e.textContent = o.label + " " + (o.format ? o.format(v) : v); if (fire) o.onChange(v); };
    e.onkeydown = (k) => { const d = {ArrowRight: o.step, ArrowLeft: -o.step}[k.key]; if (d) { k.preventDefault(); set(v + d, true); } };
    set(o.value); return {el: e, get value() { return v; }, set: (x) => set(x)}; };
  const pick = (role, item) => (o) => { const e = el(role, o.label); let v = o.value;
    for (const row of o.options) { const b = document.createElement("button"); b.setAttribute("role", item); b.textContent = row.label;
      b.onclick = () => { v = row.value; o.onChange && o.onChange(v); }; e.append(b); }
    return {el: e, get value() { return v; }, set: (x) => { v = x; }}; };
  window.DuckyKit = {call, rpc, onEvent: (fn) => hears.push(fn), slider, dropdown: pick("listbox", "option"), segmented: pick("radiogroup", "radio"),
    esc: (t) => String(t ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";")};
})();""" % json.dumps(DARK)

VIEWER = """window.views = []; window.__duckyBobView = {createView(host, on) {
  const canvas = document.createElement("canvas"); canvas.style.cssText = "display:block;width:100%;height:100%"; canvas.tabIndex = 0; host.append(canvas);
  let rows = []; const v = {on, applied: 0, colors: null, team: null, shown: "", disposed: false,
    apply(s) { rows = s.objects; v.applied++; on.onParts(); }, setAgents() {}, setTeam(t) { v.team = t; }, setColors(c) { v.colors = c; },
    dispose() { v.disposed = true; canvas.remove(); }, showPart(id) { v.shown = id; }, spot: () => null, goBack() {},
    parts: () => rows.map((o) => ({id: o.id, tris: 1200, tool: o.tool})), loaded: () => 1, stats: () => ({objects: rows.length})};
  window.views.push(v); return v; }};"""

HOST = """<!doctype html><style>html,body{margin:0;height:100%}iframe{border:0;width:100vw;height:100vh;display:block}</style>
<iframe id="f" sandbox="allow-scripts" src="/plugin-ui/bob/ui/index.html"></iframe><script>
window.calls = []; window.confirmed = true; window.prefs = {};
addEventListener("message", async (e) => {
  const d = e.data, send = (more) => e.source.postMessage({channel: d.channel, id: d.id, ...more}, "*");
  if (!d) return;
  if (d.channel === "uefn-ducky-bob-team" && d.ask) return send({now: {running: ["c1"], helpers: []}});
  if (d.channel === "uefn-ducky-bob-notes") { window.calls.push(["notes", d]); return send(window.replies.notes || {ok: true, text: "Sent"}); }
  if (d.channel !== "uefn-plugin-ui" || !d.id) return;
  let result = {}, error = "";
  if (d.method === "plugin.call") {
    window.calls.push([d.params.method, d.params.params]);
    const r = window.replies[d.params.method];
    result = typeof r === "function" ? await r(d.params.params) : r || {ok: true};
  } else {
    window.calls.push([d.method, d.params]);
    if (d.method === "ui.confirm") result = {confirmed: window.confirmed};
    if (d.method === "prefs.get") result = {id: d.params.id, value: window.prefs[d.params.id]};
    if (d.method === "prefs.set") window.prefs[d.params.id] = d.params.value;
    if (d.method === "chat.open") result = {open: true, conv_id: "conv-1"};
    if (d.method === "files.get") result = {ok: true, b64: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="};
  }
  send({ok: !error, result, error});
});
window.push = (event) => document.getElementById("f").contentWindow.postMessage({channel: "uefn-plugin-ui", event}, "*");
</script>"""


class Handler(http.server.SimpleHTTPRequestHandler):
    kit = KIT
    viewer = VIEWER

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        made = {"/": (HOST, "text/html"), "/plugin-ui/_kit/ducky.js": (self.kit, "text/javascript"),
                "/plugin-ui/bob/ui/viewer.min.js": (self.viewer, "text/javascript")}
        if path.startswith("/plugin-ui/bob/") and path not in made:
            self.path = path.removeprefix("/plugin-ui/bob")
            return super().do_GET()
        body, kind = made.get(path, ("", "text/plain"))
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args: object) -> None:
        return


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 64  # a busy PC dropped one of the page's scripts with the default of 5


def now_ms() -> int:
    return int(time.time() * 1000)


def run_row(chat: str = "c1", **more) -> dict:
    return {"chat": chat, "title": f"Chat {chat}", "item": "", "script": "main.pipe", "at": now_ms(), "parts": 3, "running": True, "pid": 41, **more}


def snapshot(*names: str) -> dict:
    return {"ok": True, "rev": "r1", "ms": 1, "objects": [{"id": n} for n in names], "agents": []}


def answers(page, **values) -> None:
    """What the backend says from now on: a dict, or JavaScript (a function) as text."""
    for name, value in values.items():
        page.evaluate("([n, v, js]) => { window.replies[n] = js ? eval('(' + v + ')') : v; }", [name, value, isinstance(value, str)])


@pytest.fixture()
def tab():
    sync_api = pytest.importorskip("playwright.sync_api")
    server = Server(("127.0.0.1", 0), functools.partial(Handler, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as pw:
            try:
                # On a busy PC a headless Edge now and then stopped drawing, and Playwright waits for its frames.
                browser = pw.chromium.launch(channel="msedge", args=[
                    "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--disable-gpu"])
            except sync_api.Error:
                pytest.skip("no Microsoft Edge")
            errors: list[str] = []

            def open_tab(prefs: dict | None = None, **replies):
                page = browser.new_page(viewport={"width": 1280, "height": 760})
                page.set_default_timeout(10_000)
                page.on("pageerror", lambda e: errors.append(str(e.stack)))
                page.on("requestfailed", lambda r: errors.append(f"{r.url}: {r.failure}"))
                said = {"status": {"ok": True, "ready": True, "version": "1.3.3", "supported": True}, "studio": {"ok": True, "runs": [], "files": []},
                        "live_view": snapshot("body", "handle", "lid"), "live_team": {"ok": True, "team": [{"id": "c1", "name": "Mug", "active": True}]},
                        "projects": {"ok": True, "projects": []}, **replies}
                page.add_init_script("window.replies = window.replies || {};")
                page.route("**/plugin-ui/bob/ui/index.html", lambda r: (page.evaluate("p => { window.prefs = p; }", prefs or {}), answers(page, **said), r.continue_()))
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
                return page, page.frame_locator("#f")

            yield open_tab
            assert errors == []
            browser.close()
    finally:
        server.shutdown()


def calls(page, name: str) -> list:
    return [c[1] for c in page.evaluate("window.calls") if c[0] == name]


def push(page, **event) -> None:
    page.evaluate("e => window.push(e)", event)


# ------------------------------------------------------------------- first start
def test_the_first_start_has_one_button_shows_progress_and_opens_the_tab(tab) -> None:
    # A long download answers "running", and the same call again waits on.
    page, f = tab(status={"ok": True, "ready": False, "supported": True, "detail": "Bob isn't set up yet"},
                  setup="() => new Promise((done) => { window.answer = done; })")
    assert f.locator("#tabs").is_hidden()
    f.locator("#set-up").click()
    f.locator("#setup", has_text="Starting").wait_for()
    push(page, type="background_job", id="plugin:bob:setup", phase="working", percent=40, detail="Downloading Bob")
    f.locator("#setup [role=progressbar][aria-valuenow='40']").wait_for()
    push(page, type="background_job", id="plugin:other:setup", phase="working", percent=90, detail="not ours")
    page.evaluate("window.answer({ok: true, running: true, job_id: 'plugin:bob:setup'})")
    page.wait_for_timeout(200)
    assert len(calls(page, "setup")) == 2 and "Downloading Bob" in f.locator("#setup").inner_text()
    answers(page, status={"ok": True, "ready": True})
    page.evaluate("window.answer({ok: true, ready: true})")
    f.locator("#builds").wait_for()
    assert f.locator("#setup").is_hidden() and f.locator("#tab-builds").get_attribute("aria-selected") == "true"


def test_a_setup_that_fails_or_is_cancelled_can_be_tried_again(tab) -> None:
    page, f = tab(status={"ok": True, "ready": False, "supported": True}, setup={"ok": False, "error": "The download didn't match"})
    f.locator("#set-up").click()
    f.locator("#setup [role=alert]", has_text="didn't match").wait_for()
    answers(page, setup="() => new Promise((done) => { window.answer = done; })")
    f.locator("#set-up").click()
    page.wait_for_timeout(200)
    f.locator("#set-up-cancel").click()
    f.locator("#set-up").wait_for()
    page.evaluate("window.answer({ok: false, error: 'Cancelled.'})")
    page.wait_for_timeout(200)
    assert calls(page, "cancel_job") == [{"job_id": "plugin:bob:setup"}] and f.locator("#setup [role=alert]").count() == 0


def test_a_pc_that_cannot_run_bob_says_why(tab) -> None:
    _, f = tab(status={"ok": True, "ready": False, "supported": False, "detail": "There is no Bob for Linux on ARM"})
    f.locator("#setup", has_text="no Bob for Linux on ARM").wait_for()
    assert f.locator("#setup button").count() == 0


# ------------------------------------------------------------------------ builds
def test_a_running_build_opens_by_itself_with_its_parts(tab) -> None:
    page, f = tab(studio={"ok": True, "files": [], "runs": [run_row(item="Coffee mug"), run_row("c2", running=False)]})
    f.locator("#parts [data-key='handle']").wait_for()
    row = f.locator("#builds [data-key='c1']")
    assert row.locator("b").inner_text() == "Coffee mug"
    assert row.locator(".row__text span").inner_text() == "3 parts · Building · Chat c1"
    assert calls(page, "live_view")[0] == {"since": "", "source": "headless", "chat": "c1", "lean": True}
    assert f.locator("#title").inner_text() == "Coffee mug" and f.locator("#parts-title").inner_text() == "Parts · 3"
    f.locator("#parts [data-key='handle']").click()
    assert f.locator("body").evaluate("() => [views[0].shown, views[0].team.team[0].name]") == ["handle", "Mug"]

    # The person's own pick stays, even when another build is live.
    f.locator("#builds [data-key='c2']").click()
    page.wait_for_timeout(3300)
    assert f.locator("#title").inner_text() == "Chat c2" and f.locator("#stop").is_hidden()
    assert calls(page, "live_view")[-1]["chat"] == "c2" and f.locator("#stage canvas").count() == 1


def test_a_team_is_one_build_and_its_scene_never_starts_over(tab) -> None:
    team = run_row(chats=["c1", "c2", "c3"], agents=3, live=2, item="City")
    mixed = {**snapshot("body"), "objects": [{"id": "body", "tool": "Bob"}, {"id": "lid", "tool": "Blender"}]}
    page, f = tab(studio={"ok": True, "runs": [team], "files": []}, live_view=mixed)
    f.locator("#parts [data-key='lid']").wait_for()
    assert f.locator("#parts [data-key='lid'] span").last.inner_text() == "Blender · 1.2k"
    assert f.locator("#builds .row__text span").inner_text() == "3 parts · 2 building · 3 agents"
    assert f.locator("#stop").is_hidden(), "nobody could tell which of them it ends"
    answers(page, studio={"ok": True, "runs": [{**team, "chat": "c2"}], "files": []})
    page.wait_for_timeout(3300)
    assert f.locator("#builds [data-key]").get_attribute("aria-current") == "page"
    assert f.locator("body").evaluate("() => views.length") == 1


def test_stopping_asks_first_and_notes_go_out_through_the_apps_window(tab) -> None:
    page, f = tab(studio={"ok": True, "files": [], "runs": [run_row(item="Mug")]})
    page.evaluate("window.confirmed = false")
    f.locator("#stop").click()
    page.wait_for_timeout(200)
    assert calls(page, "ui.confirm") and not calls(page, "studio_stop")
    page.evaluate("window.confirmed = true")
    f.locator("#stop").click()
    page.wait_for_timeout(200)
    assert calls(page, "studio_stop") == [{"chat": "c1", "pid": 41}]
    said = f.locator("body").evaluate("() => views[0].on.onSend({to: 'c1', name: 'Chat c1', notes: []})")
    [sent] = calls(page, "notes")
    assert said == "Sent" and sent["item"] == "Mug" and sent["out"]["to"] == "c1"


def test_files_show_in_their_folder_and_names_are_escaped(tab) -> None:
    page, f = tab(studio={"ok": True, "runs": [], "files": [{"path": "C:\\out\\mug <1>.glb", "name": "mug <1>.glb", "size": 900, "at": now_ms()}]})
    f.locator("#files b", has_text="mug <1>.glb").wait_for()
    f.locator("#files .dk-nav-item").click()
    page.wait_for_timeout(200)
    assert calls(page, "studio_show_file") == [{"path": "C:\\out\\mug <1>.glb"}]
    assert "No builds yet" in f.locator("#note").inner_text()


def test_the_page_follows_a_light_and_a_dark_theme(tab) -> None:
    page, f = tab(studio={"ok": True, "files": [], "runs": [run_row()]})
    f.locator("#parts [data-key='lid']").wait_for()
    light = "() => [getComputedStyle(document.querySelector('.stage')).borderTopColor, views[0].colors.highlight]"
    assert f.locator("body").evaluate(light) == ["rgb(51, 56, 69)", "rgb(102, 170, 255)"]
    push(page, type="appearance_theme", vars=LIGHT)
    page.wait_for_timeout(300)
    assert f.locator("body").evaluate(light) == ["rgb(208, 208, 216)", "rgb(0, 85, 204)"]


# ---------------------------------------------------------------------- projects
GEAR = "teeth = 12\nsize = 1.0  # metres\ngear = cyl(size, 0.2, segs=teeth)\n"
# The backend's side of projects, as backend/projects.py and tools.py answer: a build with another
# script is a new version, "oops" is a word Bob doesn't know.
STORE = """(() => {
  window.db = {}; window.locked = "";
  const row = (r) => ({id: r.id, name: r.name, item: "", picture: r.picture, updated: r.updated, versions: r.versions.length});
  const add = (r, script, note) => { r.script = script; r.updated = Date.now(); const n = r.versions.length + 1;
    r.versions.push({id: r.id + "-v" + n, n, at: Date.now(), note: note || "", script}); };
  window.make = (id, name, scripts, picture = "") => { db[id] = {id, name, item: "", settings: {}, versions: [], picture}; scripts.forEach((s) => add(db[id], s)); };
  window.change = add;
  const get = (p) => db[p] || Object.values(db).find((r) => r.name === p);
  const lock = (fn) => (p) => window.locked ? {ok: false, error: window.locked} : get(p.project) || p.script ? fn(p, get(p.project)) : {ok: false, error: "There is no Bob project '" + p.project + "'."};
  Object.assign(window.replies, {
    projects: () => ({ok: true, projects: Object.values(db).sort((a, b) => b.updated - a.updated).map(row)}),
    project: (p) => get(p.project) ? {ok: true, project: structuredClone(get(p.project))} : {ok: false, error: "There is no Bob project '" + p.project + "'."},
    build: lock((p, r) => { if (!r) { const id = p.project.toLowerCase().replace(/ /g, "-") + "-1"; make(id, p.project, []); r = db[id]; }
      if (p.script && p.script !== r.script) add(r, p.script);
      const at = r.script.split("\\n").findIndex((l) => l.includes("oops")), said = {project: r.id, name: r.name, version: r.versions.length, warnings: r.script.includes("thin") ? ["thin: 2 pieces"] : [], changed: []};
      return at < 0 ? {ok: true, parts: [{name: "gear"}], ...said} : {ok: false, parts: [], error: {line: at + 1, column: 8, text: "unknown name 'oops'"}, ...said}; }),
    values: (p) => get(p.project).script.split("\\n").flatMap((l, i) => { const m = /^(\\w+) *= *(-?[\\d.]+) *(#.*)?$/.exec(l); return m ? [{name: m[1], value: +m[2], line: i + 1}] : []; }),
    project_rename: lock((p, r) => { r.name = p.name; return {ok: true}; }),
    project_duplicate: lock((p, r) => { make(r.id + "-2", r.name + " copy", [r.script]); return {ok: true}; }),
    project_delete: lock((p, r) => { window.bin = r; delete db[r.id]; return {ok: true}; }),
    project_restore: (p) => { if (!p.version) { db[bin.id] = bin; return {ok: true}; }
      const r = get(p.project), v = r.versions.find((v) => v.id === p.version); add(r, v.script, "Restored version " + v.n); return {ok: true}; },
  });
})()"""


@pytest.fixture()
def shop(tab):
    """The Projects tab with "Street lamp" (4 versions, a picture) and "Gear"."""

    def open_shop(prefs: dict | None = None):
        page, f = tab(prefs)
        page.evaluate(STORE)
        page.evaluate("""([gear]) => { make('gear-1', 'Gear', [gear]); make('lamp-1', 'Street lamp', ['pole = 3\\n', 'pole = 4\\n', 'pole = 5\\n', 'pole = 6\\n'], 'pictures/lamp-1.png');
            db['gear-1'].updated -= 3600e3 * 2; }""", [GEAR])
        f.locator("#tab-projects").click()
        f.locator(".card").first.wait_for()
        return page, f

    return open_shop


def open_project(f, name: str) -> None:
    f.locator(".card__open", has_text=name).click()
    f.locator("#p-status", has_text="1 part").wait_for()


def test_the_gallery_shows_pictures_names_and_times(shop) -> None:
    page, f = shop()
    assert f.locator(".card b").all_inner_texts() == ["Street lamp", "Gear"]
    assert f.locator(".card .row__text span").all_inner_texts() == ["just now · 4 versions", "2 h ago · 1 version"]
    f.locator(".card img[src^='data:image/png']").wait_for()
    assert calls(page, "files.get") == [{"path": "pictures/lamp-1.png"}]
    assert f.locator("body").get_attribute("data-live-view") == "all:projects"
    assert f.locator("[data-live-id='project-lamp-1']").count() == 1


def test_projects_are_made_renamed_copied_deleted_and_brought_back(shop) -> None:
    page, f = shop()
    f.locator("#new").click()
    f.locator("#new-name").fill("street LAMP")
    f.locator("#new-create").click()
    f.locator("#error", has_text="already a project named").wait_for()
    f.locator("#new-name").fill("Old crate")
    f.locator("#new-create").click()
    f.locator("#p-title", has_text="Old crate").wait_for()
    assert "crate = box(" in f.locator("#script").input_value()
    f.locator("#back").click()
    f.locator(".card", has_text="Old crate").wait_for()

    f.locator("[data-key='rename:gear-1']").click(force=True)
    f.locator("#rename").fill("Big gear")
    f.locator("#rename").press("Enter")
    f.locator(".card b", has_text="Big gear").wait_for()
    f.locator("[data-key='duplicate:gear-1']").click(force=True)
    f.locator(".card b", has_text="Big gear copy").wait_for()

    page.evaluate("window.confirmed = false")
    f.locator("[data-key='delete:lamp-1']").click(force=True)
    page.wait_for_timeout(200)
    assert not calls(page, "project_delete")
    page.evaluate("window.confirmed = true")
    f.locator("[data-key='delete:lamp-1']").click(force=True)
    f.locator("#undelete").click()
    f.locator(".card b", has_text="Street lamp").wait_for()
    assert calls(page, "project_restore") == [{"project": "lamp-1"}] and f.locator("#undelete").is_hidden()


def test_an_older_version_comes_back_as_the_newest(shop) -> None:
    page, f = shop()
    open_project(f, "Street lamp")
    assert f.locator("#versions-title").inner_text() == "Versions · 4" and f.locator(".version button").count() == 3
    f.locator("[data-live-id='version-lamp-1-v2'] button").click(force=True)
    f.locator(".version", has_text="Restored version 2").wait_for()
    f.locator("#p-status", has_text="Version 5").wait_for()
    assert f.locator("#script").input_value() == "pole = 4\n"


def test_a_teammates_change_keeps_the_open_project_and_the_scroll(shop) -> None:
    page, f = shop()
    page.evaluate("() => { for (let i = 0; i < 40; i++) make('p' + i, 'P ' + i, ['a = 1']); }")
    push(page, type="plugin_scope_changed", reason="synced")
    f.locator(".card").nth(41).wait_for()
    f.locator("#gallery-page").evaluate("n => { n.scrollTop = 600; }")
    page.evaluate("() => make('new-1', 'Zed', ['a = 1'])")
    push(page, type="plugin_scope_changed", reason="synced", keys=["project.new-1"])
    f.locator(".card b", has_text="Zed").wait_for()
    assert f.locator("#gallery-page").evaluate("n => n.scrollTop") == 600
    open_project(f, "Gear")
    assert f.locator("body").get_attribute("data-live-view") == "gear-1:project"

    # Another project changes: nothing happens here. This one: its script comes in and is built.
    builds = len(calls(page, "build"))
    page.evaluate("() => change(db['lamp-1'], 'pole = 9')")
    push(page, type="plugin_scope_changed", reason="synced", keys=["project.lamp-1"])
    page.wait_for_timeout(500)
    assert len(calls(page, "build")) == builds
    page.evaluate("() => change(db['gear-1'], db['gear-1'].script.replace('12', '16'))")
    push(page, type="plugin_scope_changed", reason="synced", keys=["project.gear-1"])
    f.locator("#p-status", has_text="Version 2").wait_for()
    assert f.locator("#script").input_value().startswith("teeth = 16") and f.locator("#p-title").inner_text() == "Gear"

    # While the person types, theirs waits for an answer.
    f.locator("#script").fill("teeth = 5\n")
    page.evaluate("() => change(db['gear-1'], 'teeth = 30')")
    push(page, type="bob_changed", project="gear-1")
    f.locator("#notice").wait_for()
    assert f.locator("#script").input_value() == "teeth = 5\n"
    f.locator("#take-theirs").click()
    f.locator("#p-status", has_text="Version 3").wait_for()
    assert f.locator("#script").input_value() == "teeth = 30" and f.locator("#notice").is_hidden()

    # The whole copy changed: start over.
    push(page, type="plugin_scope_changed", reason="switched")
    f.locator("#gallery-page").wait_for()
    assert f.locator("#project-page").is_hidden()


def test_a_locked_project_shows_its_message_and_keeps_the_text(shop) -> None:
    page, f = shop()
    open_project(f, "Gear")
    page.evaluate("window.locked = 'Gear is locked by Ana since 3:02 PM. Your change was not saved.'")
    f.locator("#script").fill("teeth = 20\n")
    f.locator("#build").click()
    f.locator("#error", has_text="locked by Ana").wait_for()
    assert f.locator("#script").input_value() == "teeth = 20\n" and f.locator("#p-status").inner_text() == "Not built yet"
    page.evaluate("window.confirmed = false")
    f.locator("#back").click()
    page.wait_for_timeout(200)
    assert calls(page, "ui.confirm") and f.locator("#project-page").is_visible(), "unbuilt changes are not thrown away"


def test_a_live_group_and_a_moved_tab_open_the_same_screen(shop, tab) -> None:
    page, f = shop()
    goto = "(_, v) => window.dispatchEvent(new CustomEvent('ducky-live-goto', {detail: {view: v}}))"
    f.locator("body").evaluate(goto, "gear-1:project")
    f.locator("#p-status", has_text="1 part").wait_for()
    assert page.evaluate("window.prefs.screen") == "gear-1:project"
    f.locator("#script").fill("teeth = 7\n")
    f.locator("body").evaluate(goto, "lamp-1:project")
    page.wait_for_timeout(200)
    assert f.locator("#p-title").inner_text() == "Gear", "a teammate never takes unbuilt changes away"
    _, again = tab({"screen": "all:projects"})
    again.locator("#gallery-page").wait_for()


def test_models_go_to_files_uefn_and_blender(shop) -> None:
    page, f = shop()
    open_project(f, "Gear")
    answers(page, export={"ok": True, "file": "C:\\out\\gear.stl"}, to_uefn={"ok": False, "error": "Open your island in UEFN first"}, to_blender={"ok": True, "file": "C:\\out\\gear.blend"})
    f.locator("#export [role=option]", has_text="STL").click()
    f.locator("#p-status", has_text="Saved gear.stl").wait_for()
    f.locator("#show-file").click()
    f.locator("#to-uefn").click()
    f.locator("#error", has_text="Open your island").wait_for()
    f.locator("#to-blender").click()
    f.locator("#p-status", has_text="Ready for Blender").wait_for()
    assert calls(page, "export") == [{"project": "gear-1", "format": "stl"}] and calls(page, "studio_show_file") == [{"path": "C:\\out\\gear.stl"}]


# ------------------------------------------------------------------------ editor
def test_a_slider_changes_the_scripts_line_and_builds_once(shop) -> None:
    page, f = shop()
    open_project(f, "Gear")
    teeth = f.locator("#values [role=slider][aria-label=teeth]")
    teeth.wait_for()
    before = len(calls(page, "build"))
    for _ in range(8):
        teeth.press("ArrowRight")
    assert f.locator("#script").input_value() == GEAR.replace("teeth = 12", "teeth = 20")
    f.locator("#p-status", has_text="Version 2").wait_for()
    assert [c["script"] for c in calls(page, "build")[before:]] == [GEAR.replace("teeth = 12", "teeth = 20")]
    f.locator("#values [aria-label=size]").press("ArrowRight")
    assert "size = 1.01  # metres" in f.locator("#script").input_value(), "the comment stays"
    assert teeth.get_attribute("aria-valuenow") == "20" and f.locator("#values [role=slider]").count() == 2


def test_an_error_shows_its_line_over_the_last_good_model(shop) -> None:
    page, f = shop()
    open_project(f, "Gear")
    f.locator("#script").fill("teeth = 12\nthin = 1\ngear = oops(1)\n")
    f.locator("#script").press("Control+Enter")
    f.locator("#problem b", has_text="Line 3").wait_for()
    assert "unknown name 'oops'" in f.locator("#problem").inner_text() and f.locator("#lines .is-bad").inner_text() == "3"
    assert f.locator("#bad-line").is_visible() and f.locator("#warnings").inner_text() == "thin: 2 pieces"
    assert f.locator("#p-stage canvas").count() == 1 and f.locator("#p-status").inner_text() == "The last good model is shown"
    f.locator("#problem").click()
    assert f.locator("#script").evaluate("n => n.selectionStart") == len("teeth = 12\nthin = 1\ngear = ")
    f.locator("#to-uefn").click()
    page.wait_for_timeout(200)
    assert not calls(page, "to_uefn"), "a model that isn't what the script says never goes out"
    f.locator("#script").fill(GEAR)
    f.locator("#script").press("Control+s")
    f.locator("#problem").wait_for(state="hidden")
    assert f.locator("#lines .is-bad").count() == 0


def test_a_picture_shows_progress_and_can_be_cancelled(shop) -> None:
    page, f = shop()
    open_project(f, "Gear")
    answers(page, render="() => new Promise((done) => { window.finish = () => { db['gear-1'].picture = 'pictures/gear-1.png'; done({ok: true}); }; })")
    f.locator("#render-go").click()
    push(page, type="background_job", id="plugin:bob:render-lamp-1", phase="working", percent=90, detail="another project")
    push(page, type="background_job", id="plugin:bob:render-gear-1", phase="working", percent=55, detail="Sample 9 of 16")
    f.locator("#render [aria-valuenow='55']").wait_for()
    f.locator("#render-stop").click()
    f.locator("#render-go").wait_for()
    assert calls(page, "cancel_job") == [{"job_id": "plugin:bob:render-gear-1"}] and f.locator("#error").is_hidden()
    f.locator("#render [role=radio]", has_text="Full").click()
    f.locator("#render-go").click()
    page.wait_for_timeout(200)
    page.evaluate("window.finish()")
    f.locator("#shot img[src^='data:image/png']").wait_for()
    assert calls(page, "render") == [{"project": "gear-1", "preview": True}, {"project": "gear-1", "preview": False, "width": 1280, "height": 720}]
    f.locator("#shot-close").click()

    # A long one answers "running" first, and the same call again brings how it ended.
    answers(page, render="() => (window.asked = (window.asked || 0) + 1) < 3 ? {ok: true, running: true} : {ok: false, error: 'It took too long'}")
    f.locator("#render-go").click()
    f.locator("#error", has_text="It took too long").wait_for()
    assert page.evaluate("window.asked") == 3 and f.locator("#render-go").is_visible()


def test_a_wish_goes_to_a_chat_with_the_projects_name(shop) -> None:
    page, f = shop()
    open_project(f, "Gear")
    f.locator("#script").fill("teeth = 14\n")
    f.locator("#wish").fill("Make it thicker")
    f.locator("#wish").press("Enter")
    page.wait_for_timeout(500)
    assert f.locator("#wish").input_value() == "" and f.locator("#error").inner_text() == ""
    [dock], [sent] = calls(page, "chat.open"), calls(page, "notes")
    assert dock["key"] == "project-gear-1" and "gear-1" in dock["brief"]
    assert sent["out"]["to"] == "conv-1" and sent["out"]["notes"][0]["text"] == "Make it thicker" and "Gear" in sent["item"]
    assert page.evaluate("db['gear-1'].script") == "teeth = 14\n", "the ducky reads what is on screen"
    answers(page, notes={"ok": False, "text": "update UEFN Ducky"})
    f.locator("#wish").fill("Rounder")
    f.locator("#wish").press("Enter")
    page.wait_for_timeout(400)
    assert calls(page, "chat.open")[-1]["draft"] == "Bob project Gear (gear-1): Rounder"


def test_the_page_uses_only_the_themes_colors() -> None:
    not_ours = {"boot.js", "viewer.min.js"}
    for path in (p for p in UI.iterdir() if p.suffix in {".html", ".css", ".js"} and p.name not in not_ours):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{6}\b|\b(?:rgba?|hsla?|oklch)\(\s*\d|<select|type=\"(?:range|checkbox|radio)\"", text), path.name
        assert not re.search(r"border-left(?:-\w+)?\s*:", text), f"{path.name}: never a line only at the left"
