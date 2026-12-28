"""Bob's 3D view in a real (headless) browser: a stand-in for the app's chat page, its push bus and its
plugin host, with ui/boot.js and ui/viewer.min.js as shipped. What the view itself can do is tested in
the Blender plugin, where it comes from; here is what is Bob's, and the script that brings it."""

from __future__ import annotations

import base64
import functools
import http.server
import json
import shutil
import struct
import subprocess
import threading
from pathlib import Path

import pytest
import viewer_sync

ROOT = Path(__file__).resolve().parents[1]

PAGE = """<!doctype html><meta charset="utf-8"><style>
:root{--bg:#15161a;--card:#1e2026;--card-hover:#262932;--bg-hover:#2a2d36;--fg:#eee;--fg-dim:#aab;--muted:#778;
--border:#333845;--border-light:#445;--border-focus:#6af;--accent:#6af;--green:#4c8;--radius:12px;--radius-sm:8px;
--font-ui:system-ui;--shadow-md:0 4px 12px #0006;--shadow-lg:0 12px 32px #0008}
body{margin:0;background:var(--bg);color:var(--fg);font:14px system-ui}
.editor-group{position:absolute;inset:0;display:flex;flex-direction:column}
.chat-pane-root{flex:1;display:flex;flex-direction:column}
.log{flex:1}.chat-pane-input-area{padding:0 24px 24px}.chat-pane-textarea{width:100%;height:80px;box-sizing:border-box}
</style><div class="editor-group is-focused"><div class="editor-tab is-active" data-tab-id="chat:c1">Chat</div>
<div class="chat-pane-root"><div class="log"></div><div class="chat-pane-input-area"><div id="t" class="chat-pane-textarea" role="textbox" contenteditable="true"></div></div></div></div>
<script>
window.__pushes = []; window.__calls = []; window.sent = []; window.saved = [];
window.__uefnPanelPush = (e) => window.__pushes.push(e.type);
window.__reply = () => ({ok: false, error: "Nothing built yet"});
window.__duckyPluginHost = {forPlugin: (id) => ({call: async (m, p) => { window.__calls.push([id, m, p]);
  return m === 'live_view' ? window.__reply(p) : m === 'live_source' ? {ok: true} : {ok: false}; }})};
window.pywebview = {api: {save_chat_file: async (...a) => { window.saved.push(a); return {ok: true, path: 'C:/chat/' + a[1]}; },
  send_message: async (...a) => { window.sent.push(a); return {run_id: 'r1'}; }}};
window.activity = (phase, extra = {}) => window.__uefnPanelPush(
  {type: "bob_activity", plugin_id: "bob", conv_id: "c1", phase, summary: "", at: Date.now(), ...extra});
document.getElementById('t').addEventListener('keydown', (e) => { if (e.key === 'Enter') window.sent.push(e.target.textContent); });
</script><script src="/ui/boot.js?t=1"></script>"""


def scene(rev: str = "run:1", objects: int = 2) -> dict:
    """A build of Bob as the view gets it: a square plate per part."""
    b64 = lambda raw: base64.b64encode(raw).decode()  # noqa: E731
    mesh = {"verts": 4, "tris": 2, "groups": [[0, 6, 0]], "uvs": "",
            "pos": b64(struct.pack("<12f", -1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0)),
            "nor": b64(struct.pack("16b", *(0, 0, 127, 0) * 4)), "idx": b64(struct.pack("<6I", 0, 1, 2, 0, 2, 3))}
    return {"ok": True, "same": False, "rev": rev, "pending": 0, "skipped": 0, "ms": 1, "running": True, "script": "mug.pipe",
            "agents": [{"id": "c1", "name": "Mug ducky", "running": True}],
            "objects": [{"id": f"part{i}", "mesh": "mesh:a", "materials": ["Clay"], "wire": False, "by": "c1", "tool": "Bob",
                         "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, i, 1]} for i in range(objects)],
            "materials": {"Clay": {"color": [0.8, 0.3, 0.1], "metal": 0, "rough": 0.7, "alpha": 1}}, "meshes": {"mesh:a": mesh}, "images": {}}


class _Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/":
            return super().do_GET()
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture()
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Handler, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", args=["--enable-unsafe-swiftshader"])
            except sync_api.Error:
                pytest.skip("no Microsoft Edge")
            tab = browser.new_page(viewport={"width": 1100, "height": 800})
            errors: list[str] = []
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(f"http://127.0.0.1:{server.server_address[1]}/")
            tab.evaluate("""() => { let lib; Object.defineProperty(window, "__duckyBobView", {configurable: true, get: () => lib,
                set: (v) => { lib = {createView: (...a) => (window.__view = v.createView(...a))}; }}); }""")
            yield tab
            assert errors == []
            browser.close()
    finally:
        server.shutdown()


def _build(page, snap: dict) -> None:
    page.evaluate("s => { window.__reply = (p) => p.since === s.rev ? {ok: true, same: true, rev: s.rev, running: false, agents: []} : s; }", snap)


def test_a_build_shows_bobs_button_and_opens_the_run_of_that_chat(page) -> None:
    _build(page, scene())
    page.evaluate("activity('start')")
    pill = page.locator(".dbl-pill")
    pill.wait_for()
    assert pill.inner_text() == "Watch Bob in 3D" and "is-running" in pill.get_attribute("class")
    page.evaluate("activity('done')")
    assert "is-running" not in pill.get_attribute("class")
    pill.click()
    page.wait_for_function("window.__view && window.__view.stats().objects === 2")
    assert page.get_by_label("Bob live view").is_visible()
    asked = page.evaluate("window.__calls")
    assert {c[0] for c in asked} == {"bob"}
    views = [c[2] for c in asked if c[1] == "live_view"]
    assert views and all((v["source"], v["chat"]) == ("headless", "c1") for v in views), "there is no open program to ask"
    assert page.evaluate("window.__view.parts().map(p => p.tool)") == ["Bob", "Bob"]
    assert page.evaluate("window.__pushes") == ["bob_activity", "bob_activity"], "every push still reaches the app"


def test_the_commands_are_bobs_and_another_plugins_are_left_alone(page) -> None:
    _build(page, scene())
    box, panel = page.locator("#t"), page.locator(".dbl-panel")
    box.fill("/blender watch")
    box.press("Enter")
    assert page.evaluate("window.sent") == ["/blender watch"] and page.locator(".dbl-root").count() == 0
    box.fill("/bob watch")
    box.press("Enter")
    panel.wait_for()
    assert box.inner_text() == "" and page.evaluate("window.sent.length") == 1, "the agent never gets the command"
    page.wait_for_function("document.activeElement.tagName === 'CANVAS'")  # the view has the keys once it is loaded
    box.fill("/bob close")
    box.press("Enter")
    panel.wait_for(state="hidden")
    page.wait_for_timeout(400)
    assert page.locator(".dbl-pill").is_hidden()
    assert page.evaluate("Object.keys(localStorage)") == ["uefn-ducky-bob-live"]
    page.evaluate("window.__uefnPanelPush({type: 'blender_activity', conv_id: 'c1', phase: 'start', show: true, at: Date.now()})")
    page.wait_for_timeout(400)
    assert page.locator(".dbl-pill").is_hidden(), "Blender's work is not Bob's"


def test_a_note_tells_the_agent_the_place_in_bobs_numbers(page) -> None:
    _build(page, scene(objects=1))
    page.evaluate("activity('start')")
    page.click(".dbl-pill")
    page.wait_for_function("window.__view && window.__view.stats().objects === 1")
    page.evaluate("window.__view.camera([0, 4, 0.01], [0, 0, 0])")
    page.wait_for_timeout(300)
    b = page.locator(".dbl-stage").bounding_box()
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.locator(".dbl-notebox textarea").fill("rounder")
    page.click(".dbl-go-send")
    page.locator(".dbl-said").wait_for()
    [sent] = page.evaluate("window.sent")
    assert sent[0] == "c1" and "Part `part0`" in sent[1] and "in Bob (metres, Z up)" in sent[1] and "Blender" not in sent[1]


# ------------------------------------------------------------------------- viewer_sync.py
def test_the_viewer_here_is_the_blender_plugins_with_bobs_brand() -> None:
    assert viewer_sync.check(ROOT) == []
    config = viewer_sync.read_config(ROOT)
    brand, boot = config["brand"], (ROOT / "ui" / "boot.js").read_text(encoding="utf-8")
    assert (brand["id"], brand["global"], brand["event"], brand["store"], brand["command"], brand["app"]) == (
        "bob", "__duckyBobView", "bob_activity", "uefn-ducky-bob-live", "bob", False)
    assert (brand["notes"], brand["team"]) == ("uefn-ducky-bob-notes", "uefn-ducky-bob-team")
    assert json.loads(viewer_sync.BOOT_BRAND.search(boot)[0].removeprefix("var BRAND = ").rstrip(";")) == brand
    bundle = (ROOT / "ui" / "viewer.min.js").read_text(encoding="utf-8")
    assert "__duckyBobView" in bundle and "__duckyBlenderView" not in bundle + boot
    assert len(config["commit"]) == 40


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def plugins(tmp_path: Path) -> tuple[Path, Path]:
    """A tiny Blender plugin with one commit, and a Bob plugin that has nothing of it yet."""
    if not shutil.which("git"):
        pytest.skip("no git")
    blender, bob = tmp_path / "blender", tmp_path / "bob"
    (blender / "scripts" / "viewer").mkdir(parents=True)
    (blender / "ui").mkdir()
    (blender / "scripts" / "viewer" / "viewer.js").write_bytes(b"view\n")
    (blender / "scripts" / "viewer" / "brand.json").write_bytes(b'{"id": "blender"}\n')
    (blender / "ui" / "boot.js").write_bytes(b'(function () {\n  var BRAND = {\n    "id": "blender"\n  };\n})();\n')
    (blender / "ui" / "studio.js").write_bytes(b"not for Bob\n")
    _git(blender, "init", "-q")
    _git(blender, "add", ".")
    _git(blender, "commit", "-qm", "one")
    (bob / "ui").mkdir(parents=True)
    viewer_sync.write_config(bob, {"repo": "", "commit": "HEAD", "brand": {"id": "bob"}})
    return blender, bob


def _fake_build(root: Path) -> None:
    (root / "ui" / "viewer.min.js").write_bytes(b"built " + (root / "scripts" / "viewer" / "viewer.js").read_bytes())


def test_a_sync_copies_the_commit_and_the_check_tells_every_edit(plugins) -> None:
    blender, bob = plugins
    commit = viewer_sync.sync(bob, source=blender, build=_fake_build)
    assert commit == _git(blender, "rev-parse", "HEAD") == viewer_sync.read_config(bob)["commit"]
    assert viewer_sync.check(bob) == []
    assert viewer_sync.copies(bob) == ["scripts/viewer/brand.json", "scripts/viewer/viewer.js", "ui/boot.js", "ui/viewer.min.js"]
    assert '"id": "bob"' in (bob / "ui" / "boot.js").read_text() and "blender" not in (bob / "ui" / "boot.js").read_text()

    view = bob / "scripts" / "viewer" / "viewer.js"
    view.write_bytes(b"view\r\n")
    assert viewer_sync.check(bob) == [], "Windows line ends are no edit"
    view.write_bytes(b"mine\n")
    (view.parent / "extra.js").write_bytes(b"x")
    (view.parent / "node_modules").mkdir()
    (view.parent / "node_modules" / "three.js").write_bytes(b"x")
    (bob / "ui" / "viewer.min.js").unlink()
    assert viewer_sync.check(bob) == ["ui/viewer.min.js: missing", "scripts/viewer/extra.js: not from the Blender plugin", "scripts/viewer/viewer.js: edited here"]

    # The next commit there: what it no longer has goes here too, and a hand edit is gone.
    (blender / "scripts" / "viewer" / "viewer.js").write_bytes(b"better\n")
    _git(blender, "commit", "-qam", "two")
    viewer_sync.sync(bob, "HEAD", blender, _fake_build)
    assert viewer_sync.check(bob) == [] and view.read_bytes() == b"better\n" and not (view.parent / "extra.js").exists()
    assert (bob / "ui" / "viewer.min.js").read_bytes() == b"built better\n"

    config = viewer_sync.read_config(bob)
    viewer_sync.write_config(bob, {**config, "commit": commit, "brand": {"id": "other"}})
    assert len(viewer_sync.check(bob)) == 2, "a new commit or brand in viewer.json is not built yet"


def test_a_commit_from_before_the_brand_setting_is_refused(plugins) -> None:
    blender, bob = plugins
    (blender / "ui" / "boot.js").write_bytes(b"no brand here\n")
    _git(blender, "commit", "-qam", "old")
    with pytest.raises(SystemExit, match="BRAND"):
        viewer_sync.sync(bob, source=blender, build=_fake_build)
    assert not (bob / "scripts").exists(), "nothing is half copied"
