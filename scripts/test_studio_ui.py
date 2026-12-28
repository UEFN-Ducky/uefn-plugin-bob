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
    parts: () => rows.map((o) => ({id: o.id, tris: 1200})), loaded: () => 1, stats: () => ({objects: rows.length})};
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
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge")
            except sync_api.Error:
                pytest.skip("no Microsoft Edge")
            errors: list[str] = []

            def open_tab(prefs: dict | None = None, **replies):
                page = browser.new_page(viewport={"width": 1280, "height": 760})
                page.on("pageerror", lambda e: errors.append(str(e)))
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
    page, f = tab(status={"ok": True, "ready": False, "supported": True, "detail": "Bob isn't set up yet"}, setup={"ok": True, "job_id": "plugin:bob:setup"})
    assert f.locator("#tabs").is_hidden()
    f.locator("#set-up").click()
    f.locator("#setup", has_text="Starting").wait_for()
    push(page, type="background_job", id="plugin:bob:setup", phase="working", percent=40, detail="Downloading Bob")
    f.locator("#setup [role=progressbar][aria-valuenow='40']").wait_for()
    push(page, type="background_job", id="plugin:other:setup", phase="error", detail="not ours")
    answers(page, status={"ok": True, "ready": True})
    push(page, type="background_job", id="plugin:bob:setup", phase="done")
    f.locator("#builds").wait_for()
    assert f.locator("#setup").is_hidden() and f.locator("#tab-builds").get_attribute("aria-selected") == "true"


def test_a_setup_that_fails_or_is_cancelled_can_be_tried_again(tab) -> None:
    page, f = tab(status={"ok": True, "ready": False, "supported": True}, setup={"ok": False, "error": "The download didn't match"})
    f.locator("#set-up").click()
    f.locator("#setup [role=alert]", has_text="didn't match").wait_for()
    answers(page, setup={"ok": True, "job_id": "plugin:bob:setup-2"})
    f.locator("#set-up").click()
    page.wait_for_timeout(200)
    f.locator("#set-up-cancel").click()
    f.locator("#set-up").wait_for()
    assert calls(page, "cancel_job") == [{"job_id": "plugin:bob:setup-2"}]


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
    page, f = tab(studio={"ok": True, "runs": [team], "files": []})
    f.locator("#parts [data-key='lid']").wait_for()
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


def test_the_page_uses_only_the_themes_colors() -> None:
    not_ours = {"boot.js", "viewer.min.js"}
    for path in (p for p in UI.iterdir() if p.suffix in {".html", ".css", ".js"} and p.name not in not_ours):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{6}\b|\b(?:rgba?|hsla?|oklch)\(\s*\d|<select|type=\"(?:range|checkbox|radio)\"", text), path.name
        assert not re.search(r"border-left(?:-\w+)?\s*:", text), f"{path.name}: never a line only at the left"
