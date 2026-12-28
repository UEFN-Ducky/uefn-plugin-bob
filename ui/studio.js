/**
 * The Bob tab (the header button): what the whole page shares (window.BobTab), the one Set up
 * button, and Builds: who is building now, a 3D view of the picked build, its parts and files.
 * projects.js and editor.js add the Projects tab.
 */
(function () {
  "use strict";

  const { call, rpc, onEvent, esc } = DuckyKit;
  const $ = (id) => document.getElementById(id);
  const NOTES = "uefn-ducky-bob-notes", TEAM = "uefn-ducky-bob-team"; // ui/boot.js answers both
  const JOB = "plugin:bob:";
  const LOOK_MS = 3000; // how often the open tab asks for news
  const POLL_MS = 700; // how often the 3D view asks for new parts
  const PARK_MS = 30 * 1000; // a view nobody sees gives its scene's memory back after this
  const NOTES_MS = 60 * 1000;
  const FILE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 4 7.5v9L12 21l8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9"/></svg>';

  // ------------------------------------------------------------------ helpers
  function ago(at) {
    const s = Math.max(0, (Date.now() - at) / 1000);
    return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} d ago`;
  }

  const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const size = (bytes) => (bytes < 1048576 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`);
  const hidden = () => document.documentElement.hasAttribute("data-dk-hidden");

  const drawn = {};
  /** Repaints a list only when it changed, so hover, focus and scroll survive the next look. */
  function draw(id, html) {
    const box = $(id);
    if (drawn[id] === html && box.childNodes.length) return;
    drawn[id] = html;
    const focused = box.contains(document.activeElement) && document.activeElement.dataset.key;
    box.innerHTML = html;
    if (focused) [...box.querySelectorAll("[data-key]")].find((n) => n.dataset.key === focused)?.focus({ preventScroll: true });
  }

  function fail(err) {
    $("error").textContent = err ? err.message || String(err) : "";
    $("error").hidden = !err;
  }

  /** Runs what a button does: off meanwhile, and its error in the page's error line. */
  async function act(button, work) {
    button.disabled = true;
    fail(null);
    try {
      return await work();
    } catch (err) {
      fail(err);
      return null;
    } finally {
      button.disabled = false;
    }
  }

  const confirm = async (ask) => Boolean((await call("ui.confirm", ask))?.confirmed);

  /** ``fn(row)`` hears how far the plugin's long work is. Its end is the answer of ``finish``. */
  const onJob = (fn) => onEvent((e) => {
    if (e.type === "background_job" && e.phase === "working" && String(e.id).startsWith(JOB)) fn(e);
  });

  /** Long work answers ``running`` after a while; the same call again waits on. ``wanted()``: still. */
  async function finish(method, params, wanted) {
    for (;;) {
      const out = await rpc(method, params);
      if (!out?.running || !wanted()) return out;
    }
  }

  function progressBar(percent) {
    const known = typeof percent === "number";
    return `<div class="progress${known ? "" : " is-open"}" role="progressbar" aria-valuemin="0" aria-valuemax="100"${known ? ` aria-valuenow="${Math.round(percent)}"` : ""}><i${known ? ` style="width:${Math.max(0, Math.min(100, percent))}%"` : ""}></i></div>`;
  }

  // ---------------------------------------------------------------------- 3D
  function color(name) {
    const probe = document.createElement("i");
    probe.style.cssText = `display:none;color:var(${name})`;
    document.body.appendChild(probe);
    const c = getComputedStyle(probe).color;
    probe.remove();
    return c;
  }

  const scenes = [];
  let asked = 0;

  /**
   * A 3D view in ``host`` that follows the builds of one chat ("": those of this page); ``note`` is the
   * text over it.
   * ``chat()``: {id, name} that notes on the model go to. ``item()``: what the build is called.
   * ``onChange()``: another agent works, or more of the scene is here. ``onParts()``: other parts.
   */
  function scene(host, note, { chat, item, onChange, onParts, empty }) {
    let view = null, key = null, since = "", polling = false, timer = 0, away = 0, parked = null, working = [];
    const unseen = () => hidden() || !host.offsetParent;

    function say(title, text) {
      note.hidden = !title;
      note.innerHTML = title ? `<div class="dk-empty__title">${esc(title)}</div>${esc(text || "")}` : "";
    }

    function recolor() {
      view?.setColors({ highlight: color("--accent"), agents: ["--purple", "--green", "--amber", "--blue", "--red"].map(color) });
    }

    function drop() {
      view?.dispose();
      view = null;
      working = [];
      since = "";
    }

    /** A fresh view for every pick: its own camera, and the parts build themselves again. */
    function start() {
      const back = parked?.spot;
      drop();
      parked = null;
      away = 0;
      say("Loading the scene");
      const from = key;
      try {
        view = window.__duckyBobView.createView(host, {
          key: `run:${from}`,
          getPiece: (piece, at) => rpc("live_piece", { key: piece, at, source: "headless", chat: from }),
          getShapes: (keys) => rpc("live_shapes", { keys, chat: from }),
          getHistory: () => rpc("live_history", { source: "headless", chat: from }),
          getLook: (want) => rpc("live_look", { view: want }),
          chat,
          onParts: () => { if (view) onParts?.(); onChange?.(); },
          onWork: (list) => { working = list; onChange?.(); },
          onSend: (out) => sendNotes(out, item()),
          onError: () => {
            drop();
            say("The 3D view stopped", "Open this again to start it");
          },
        });
      } catch (err) {
        return say("This PC can't show 3D here", err.message);
      }
      recolor();
      view.goBack(back);
      onParts?.();
      poll(0);
    }

    function poll(wait) {
      clearTimeout(timer);
      timer = setTimeout(ask, wait);
    }

    async function ask() {
      if (!view || polling) return;
      if (unseen()) {
        away = away || Date.now();
        if (Date.now() - away < PARK_MS) return poll(600);
        const spot = view.spot();
        drop(); // nobody sees it: its scene leaves the memory
        parked = { spot };
        return;
      }
      away = 0;
      const mine = view;
      let wait = POLL_MS;
      polling = true;
      try {
        const out = await rpc("live_view", { since, source: "headless", chat: key, lean: true });
        if (mine !== view) return;
        view.setAgents(out.agents || []);
        if (!out.same) {
          view.apply(out);
          since = out.pending ? "" : out.rev;
          wait = out.pending ? 0 : Math.max(wait, (out.ms || 0) * 10);
        }
        const any = view.stats().objects;
        if (any || out.same || !out.pending) say(any ? "" : "Nothing built yet", empty);
      } catch (err) { // also a scene it can't draw: ask again, never stand still
        if (mine !== view) return;
        since = "";
        if (!view.stats().objects) say("Nothing built yet", err.message);
        wait = LOOK_MS;
      } finally {
        polling = false;
        poll(mine === view ? wait : 0);
      }
    }

    const it = {
      /** Shows the builds of ``chat``. The one already on screen stays as it is. */
      open(next) {
        if (next === key && (view || parked)) return it.wake();
        key = next;
        parked = null;
        start();
      },
      close() {
        clearTimeout(timer);
        drop();
        key = null;
        parked = null;
      },
      /** The page is on screen again. */
      wake() {
        if (parked && !unseen()) start();
        else if (view) poll(0);
      },
      say,
      recolor,
      get view() { return view; },
      get key() { return key; },
      get working() { return working; },
      parts: () => (view ? view.parts() : []),
      loaded: () => (view ? view.loaded() : 1),
      /** Who works on this build. The app's own window knows who runs (ui/boot.js answers). */
      askTeam() { if (view) parent.postMessage({ channel: TEAM, id: `run:${key}`, ask: true }, "*"); },
      async team(now) {
        const mine = view;
        const { team = [] } = await rpc("live_team", { chat: key, running: now.running });
        if (view && view === mine) view.setTeam({ team, helpers: now.helpers.filter((h) => team.some((t) => t.id === h.chat)) });
      },
    };
    scenes.push(it);
    return it;
  }

  window.addEventListener("message", (ev) => {
    const d = ev.data;
    if (ev.source !== parent || !d || d.channel !== TEAM || !d.now) return;
    scenes.find((s) => s.view && `run:${s.key}` === d.id)?.team(d.now).catch(() => { /* the next look has it */ });
  });

  /** This page can't reach the chats: ui/boot.js in the app's own window sends the notes. */
  function sendNotes(out, item) {
    const id = `notes-${++asked}`;
    return new Promise((resolve, reject) => {
      const late = setTimeout(() => end(reject, new Error("the app didn't answer")), NOTES_MS);
      function end(how, value) {
        clearTimeout(late);
        window.removeEventListener("message", hear);
        how(value);
      }
      function hear(ev) {
        const d = ev.data;
        if (ev.source !== parent || !d || d.channel !== NOTES || d.id !== id || !("ok" in d)) return;
        if (d.ok) end(resolve, d.text);
        else end(reject, new Error(d.text));
      }
      window.addEventListener("message", hear);
      parent.postMessage({ channel: NOTES, id, out, item }, "*");
    });
  }

  // ------------------------------------------------------------------- pages
  // name -> {look(): it came on screen, tick(): every 3 s while it is, live(): the screen's name for live editing}
  const pages = {};
  let tab = "builds", ready = false, ticking = 0;

  /** Names what is on screen: teammates in a live group follow it, and a moved tab comes back to it. */
  function place() {
    const at = pages[tab]?.live?.() || `all:${tab}`;
    if (document.body.dataset.liveView === at) return;
    document.body.dataset.liveView = at;
    call("prefs.set", { id: "screen", value: at }).catch(() => { /* only a convenience */ });
  }

  function show(name) {
    tab = name;
    for (const b of document.querySelectorAll("[data-tab]")) {
      const on = b.dataset.tab === name;
      b.setAttribute("aria-selected", on);
      b.tabIndex = on ? 0 : -1;
      $(`${b.dataset.tab}-page`).hidden = !on;
    }
    fail(null);
    place();
    look();
  }

  function look() {
    if (ready && !hidden()) pages[tab].look();
    clearTimeout(ticking);
    ticking = setTimeout(tick, LOOK_MS);
  }

  function tick() {
    if (!hidden()) pages[tab].tick();
    ticking = setTimeout(tick, LOOK_MS);
  }

  /** Opens a screen by the name ``place`` gave it. */
  function goTo(at) {
    const cut = String(at || "").lastIndexOf(":"), id = String(at).slice(0, cut), what = String(at).slice(cut + 1);
    if (what === "project") {
      show("projects");
      pages.projects.open(id);
    } else if (pages[what]) {
      if (what === "projects") pages.projects.close();
      show(what);
    }
  }

  $("tabs").onclick = (e) => { const b = e.target.closest("[data-tab]"); if (b) show(b.dataset.tab); };
  $("tabs").onkeydown = (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const next = document.querySelector('[data-tab][aria-selected="false"]');
    show(next.dataset.tab);
    next.focus();
  };
  window.addEventListener("ducky-live-goto", (e) => { if (ready) goTo(e.detail?.view); });

  // ------------------------------------------------------------- first start
  let settingUp = false;

  function gate(html) {
    $("setup").innerHTML = html;
    $("setup").hidden = false;
  }

  function offer(problem) {
    gate(`<div class="dk-empty__title">Set up Bob</div>
      <p>Bob is a small program that builds 3D models from short scripts. Ducky downloads it once and checks it before it runs.</p>
      ${problem ? `<div class="dk-error" role="alert">${esc(problem)}</div>` : ""}
      <button class="dk-btn dk-btn--primary" id="set-up">Set up</button>`);
  }

  function working(job) {
    gate(`<div class="dk-empty__title">Setting up Bob</div><p>${esc(job.detail || "Starting")}</p>${progressBar(job.percent)}
      <button class="dk-btn dk-btn--secondary" id="set-up-cancel">Cancel</button>`);
  }

  async function check() {
    let now;
    try {
      now = await rpc("status");
    } catch (err) {
      return gate(`<div class="dk-empty__title">Bob didn't answer</div><p>${esc(err.message)}</p><button class="dk-btn dk-btn--secondary" id="set-up-again">Try again</button>`);
    }
    if (now.ready) return enter();
    if (now.supported === false) return gate(`<div class="dk-empty__title">Bob doesn't run on this PC</div><p>${esc(now.detail)}</p>`);
    offer();
  }

  async function setUp() {
    settingUp = true;
    working({});
    try {
      await finish("setup", {}, () => settingUp);
      if (settingUp) await check();
    } catch (err) {
      if (settingUp) offer(err.message);
    }
    settingUp = false;
  }

  onJob((job) => { if (settingUp && job.id === `${JOB}setup`) working(job); });

  $("setup").onclick = (e) => {
    if (e.target.id === "set-up") setUp();
    if (e.target.id === "set-up-again") check();
    if (e.target.id === "set-up-cancel") {
      rpc("cancel_job", { job_id: `${JOB}setup` }).catch(fail);
      settingUp = false;
      offer();
    }
  };

  async function enter() {
    if (ready) return;
    ready = true;
    $("setup").hidden = true;
    $("tabs").hidden = false;
    show("builds");
    const last = await call("prefs.get", { id: "screen" }).catch(() => null);
    if (last?.value && last.value !== "all:builds" && tab === "builds") goTo(last.value);
  }

  // ------------------------------------------------------------------ builds
  let state = { runs: [], files: [] };
  let pick = null, chosen = false; // chosen: the person picked it, so a new build doesn't take over

  /** The build a chat works on. A team is one build: whichever of its agents is named, it is this row. */
  const rowOf = (chat) => state.runs.find((r) => (r.chats || [r.chat]).includes(chat));
  const run = () => rowOf(pick);
  const nameOf = (r) => r.item || r.title;

  const stage = scene($("stage"), $("note"), {
    chat: () => { const r = run(); return r ? { id: r.chat, name: r.title } : null; },
    item: () => { const r = run(); return r ? nameOf(r) : ""; },
    onChange: () => paint(),
    onParts: () => parts(),
    empty: "Parts show up here as they are made",
  });

  /** "Working on cowl", or for a team "3 agents: cowl, seat, wheel_FL". */
  function workText(list) {
    return list.length === 1 ? `Working on ${list[0].part}` : `${list.length} agents: ${list.map((w) => w.part).join(", ")}`;
  }

  function rowText(r) {
    const team = r.agents > 1;
    return [
      count(r.parts, "part"),
      r.running ? (team ? `${r.live} building` : "Building") : `Finished ${ago(r.at)}`,
      team ? `${r.agents} agents` : r.item ? r.title : "",
    ].filter(Boolean).join(" · ");
  }

  function paint() {
    draw("builds", state.runs.map((r) => `<div class="row"><button class="dk-nav-item" data-key="${esc(r.chat)}" data-live-id="build-${esc(r.chat)}"${r === run() ? ' aria-current="page"' : ""}>
      <span class="dot${r.running ? " is-live" : ""}"></span><span class="row__text"><b>${esc(nameOf(r))}</b><span>${esc(rowText(r))}</span></span></button></div>`).join("")
      || '<div class="none">Nothing built yet</div>');

    draw("files", (state.files || []).map((f) => `<div class="row"><button class="dk-nav-item" data-key="${esc(f.path)}" title="${esc(`Show in folder: ${f.path}`)}">${FILE}
      <span class="row__text"><b>${esc(f.name)}</b><span>${esc([size(f.size), ago(f.at), f.project].filter(Boolean).join(" · "))}</span></span></button></div>`).join("")
      || '<div class="none">The model files of your projects show up here</div>');

    const r = run(), share = stage.loaded();
    $("title").textContent = r ? nameOf(r) : "Bob";
    $("dot").className = `dot${r?.running ? " is-live" : ""}`;
    $("status").textContent = share > 0 && share < 1 ? `Loading the scene, ${Math.floor(share * 100)}%`
      : stage.working.length ? workText(stage.working)
      : r ? (r.running ? "Building" : `Finished ${ago(r.at)}`) : "";
    $("stop").hidden = !(r?.running && (r.live || 1) === 1); // of several, nobody could tell which one it ends
  }

  const byName = new Intl.Collator(undefined, { numeric: true }).compare; // ``localeCompare`` makes one for every pair

  function parts() {
    const list = stage.parts().sort((a, b) => byName(a.id, b.id));
    $("parts-title").textContent = list.length ? `Parts · ${list.length}` : "Parts";
    draw("parts", list.slice(0, 400).map((p) => `<button class="dk-nav-item" data-key="${esc(p.id)}" title="${esc(`Show ${p.id}`)}"><span>${esc(p.id)}</span><span>${p.tool ? `${esc(p.tool)} · ` : ""}${
      p.tris < 1000 ? p.tris : `${(p.tris / 1000).toFixed(p.tris < 10000 ? 1 : 0)}k`}</span></button>`).join("") || '<div class="none">Nothing built yet</div>');
  }

  function choose(chat, byPerson) {
    chosen = chosen || byPerson;
    const same = chat === pick || (rowOf(chat) && rowOf(chat) === run());
    if (same && (stage.view || !byPerson)) return; // a view that stopped starts again with a press
    pick = chat;
    fail(null);
    stage.open(chat);
    paint();
  }

  pages.builds = {
    look: () => pages.builds.tick(),
    async tick() {
      stage.wake();
      try {
        const out = await rpc("studio");
        state = { runs: out.runs || [], files: out.files || [] };
      } catch (err) {
        if (!state.runs.length) draw("builds", `<div class="dk-error">${esc(err.message)}</div>`);
        return;
      }
      const live = state.runs.find((r) => r.running), last = live || state.runs[0]; // newest first
      if (last && (!run() || (!chosen && live))) choose(last.chat, false);
      if (!last) stage.say("No builds yet", "Ask a ducky to make something with Bob, or start a project");
      stage.askTeam();
      paint();
    },
  };

  $("builds").onclick = (e) => { const b = e.target.closest("[data-key]"); if (b) choose(b.dataset.key, true); };
  $("files").onclick = (e) => {
    const b = e.target.closest("[data-key]");
    if (b) act(b, () => rpc("studio_show_file", { path: b.dataset.key }));
  };
  $("parts").onclick = (e) => { const b = e.target.closest("[data-key]"); if (b) stage.view?.showPart(b.dataset.key); };
  $("stop").onclick = async () => {
    const r = run();
    if (r && await confirm({ title: "Stop this build?", message: "Bob ends right away. The last finished model stays.", confirm: "Stop it", danger: true })) {
      await act($("stop"), () => rpc("studio_stop", { chat: r.chat, pid: r.pid }));
      look();
    }
  };

  onEvent((e) => {
    if (e.type === "appearance_theme") setTimeout(() => scenes.forEach((s) => s.recolor()), 50);
    if (e.type === "panel.visibility" && e.visible) look();
    if (e.type === "bob_activity" && tab === "builds") look();
    if (ready && (e.type === "plugin_scope_changed" || e.type === "bob_changed")) pages.projects.changed(e);
  });
  call("plugin.subscribe", { types: ["background_job", "bob_activity", "bob_changed"] }).catch(() => { /* status and the look ask anyway */ });

  window.BobTab = { $, esc, rpc, call, ago, count, draw, fail, act, confirm, JOB, onJob, finish, progressBar, scene, sendNotes, pages, place };
  document.addEventListener("DOMContentLoaded", check); // the other scripts of the page are in by then
})();
