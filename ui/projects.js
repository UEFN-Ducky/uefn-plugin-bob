/**
 * Projects of the Bob tab: the gallery, the open project's versions, and where its model goes
 * (files, UEFN, Blender). The script, values and pictures of the open one are in editor.js.
 */
(function () {
  "use strict";

  const { $, esc, rpc, call, ago, count, draw, fail, act, confirm, pages, place, editor } = window.BobTab;
  const STARTER = [
    "# Change a number, or ask a ducky for what you want",
    "width = 1.2",
    "height = 0.8",
    "rim = 0.06",
    "crate = box(width, width, height, at=(0, 0, height / 2)) | cut(box(width - 2 * rim, width - 2 * rim, height, at=(0, 0, height / 2 + rim)))",
    "",
  ].join("\n");
  const FORMATS = [["glb", "GLB"], ["stl", "STL"], ["obj", "OBJ"], ["3mf", "3MF"], ["step", "STEP"], ["usdz", "USDZ"]];
  const svg = (path) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
  const CUBE = svg("M12 3 4 7.5v9L12 21l8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9");
  const TOOLS = [
    ["rename", "Rename", svg("M4 20h4L19 9l-4-4L4 16zM13 7l4 4")],
    ["duplicate", "Duplicate", svg("M9 9h11v11H9zM5 15H4V4h11v1")],
    ["delete", "Delete", svg("M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13")],
  ];

  let list = null; // {id, name, item, picture, updated, versions} of every project
  let open = null; // the whole record of the open one
  let opening = "", renaming = "", deleted = "", saved = "", listing = 0;

  // ---------------------------------------------------------------- pictures
  const pictures = new Map(); // path in the plugin's files -> its data address

  /** Pictures come after the cards, each read once until it changes. */
  async function fill() {
    for (const img of $("gallery").querySelectorAll("img[data-picture]:not([src])")) {
      const path = img.dataset.picture;
      if (!pictures.has(path)) {
        const got = await call("files.get", { path }).catch(() => null);
        if (!got?.b64) continue; // still on its way from a teammate: the next change brings it
        pictures.set(path, `data:image/png;base64,${got.b64}`);
      }
      img.src = pictures.get(path);
    }
  }

  // ----------------------------------------------------------------- gallery
  function card(p) {
    const name = p.id === renaming
      ? `<div class="card__text"><input class="dk-input" id="rename" maxlength="80" value="${esc(p.name)}" aria-label="New name of ${esc(p.name)}"></div>` : "";
    const text = `<span class="row__text card__text"><b>${esc(p.name)}</b><span>${esc(`${ago(p.updated)} · ${count(p.versions, "version")}`)}</span></span>`;
    return `<article class="dk-card dk-card--interactive card" data-live-id="project-${esc(p.id)}">
      <button class="card__open" data-do="open" data-id="${esc(p.id)}" data-key="open:${esc(p.id)}" aria-label="Open ${esc(p.name)}">
        <span class="card__picture">${p.picture ? `<img alt="" data-picture="${esc(p.picture)}">` : CUBE}</span>${name ? "" : text}</button>${name}
      <div class="card__tools">${TOOLS.map(([what, label, icon]) => `<button class="dk-btn dk-btn--ghost dk-btn--icon" data-do="${what}" data-id="${esc(p.id)}" data-key="${what}:${esc(p.id)}" title="${label}" aria-label="${label} ${esc(p.name)}">${icon}</button>`).join("")}</div>
    </article>`;
  }

  function paint(force) {
    if (!force && renaming && $("rename")) return; // the person is typing in it
    draw("gallery", list.map(card).join("")
      || '<div class="dk-empty"><div class="dk-empty__title">No projects yet</div>Start one here, or ask a ducky to build something with Bob</div>');
    $("undelete").hidden = !deleted;
    fill();
  }

  async function read() {
    try {
      list = (await rpc("projects")).projects;
    } catch (err) {
      if (list) fail(err);
      else draw("gallery", `<div class="dk-error"><div class="dk-error__title">Couldn't read the projects</div>${esc(err.message)}</div>`);
      return;
    }
    paint();
  }

  function rename(id) {
    renaming = id;
    paint(true);
    const input = $("rename"), was = input.value;
    let over = false;
    const end = async (keep) => {
      if (over) return;
      over = true;
      const name = input.value.trim();
      renaming = "";
      if (keep && name && name !== was) await act(input, () => rpc("project_rename", { project: id, name }));
      await read();
    };
    input.onkeydown = (e) => {
      if (e.key === "Enter") end(true);
      if (e.key === "Escape") end(false);
    };
    input.onblur = () => end(true);
    input.select();
  }

  const DO = {
    open: (id) => openProject(id),
    rename,
    async duplicate(id, button) {
      await act(button, () => rpc("project_duplicate", { project: id, name: "" }));
      await read();
    },
    async delete(id, button) {
      const { name } = list.find((p) => p.id === id);
      const yes = await confirm({ title: `Delete ${name}?`, message: "It goes away for everyone who shares it, with all its versions.", confirm: "Delete", danger: true });
      if (!yes || !await act(button, () => rpc("project_delete", { project: id }))) return;
      deleted = id;
      $("gallery-status").textContent = `Deleted ${name}`;
      await read();
    },
  };

  $("gallery").onclick = (e) => {
    const b = e.target.closest("[data-do]");
    if (b) DO[b.dataset.do](b.dataset.id, b);
  };
  $("undelete").onclick = async () => {
    if (!await act($("undelete"), () => rpc("project_restore", { project: deleted }))) return;
    deleted = "";
    $("gallery-status").textContent = "";
    await read();
  };

  function starting(on) {
    $("new-form").hidden = !on;
    $("new").hidden = on;
    if (on) $("new-name").focus();
  }
  $("new").onclick = () => starting(true);
  $("new-cancel").onclick = () => starting(false);
  $("new-name").onkeydown = (e) => {
    if (e.key === "Enter") $("new-create").click();
    if (e.key === "Escape") starting(false);
  };
  $("new-create").onclick = async () => {
    const name = $("new-name").value.trim();
    if (!name) return $("new-name").focus();
    // A name that exists would get a new version instead of a new project.
    const same = (list || []).some((p) => p.name.toLowerCase() === name.toLowerCase());
    if (same) return fail(`There is already a project named ${name}`);
    const made = await act($("new-create"), () => rpc("build", { project: name, script: STARTER }));
    if (!made) return;
    $("new-name").value = "";
    starting(false);
    await openProject(made.project);
  };

  // ------------------------------------------------------------ one project
  function screen() {
    $("gallery-page").hidden = Boolean(open);
    $("project-page").hidden = !open;
    place();
  }

  /** ``mine``: the person asked. A teammate's click never takes unbuilt changes away. */
  async function openProject(id, mine = true) {
    if (!id || open?.id === id) return;
    if (editor.dirty() && !(mine && await leaving())) return;
    opening = id;
    let record;
    try {
      record = (await rpc("project", { project: id })).project;
    } catch (err) {
      return fail(err);
    }
    if (opening !== id) return; // another one was picked meanwhile
    fail(null);
    open = record;
    screen();
    paintProject();
    done("", "");
    editor.open(record);
  }

  const leaving = () => confirm({ title: "Leave without building?", message: "Your last changes in the script are not saved yet.", confirm: "Leave", danger: true });

  async function close(mine = true) {
    opening = "";
    if (!open) return;
    if (editor.dirty() && !(mine && await leaving())) return;
    open = null;
    editor.close();
    screen();
    await read();
  }

  function paintProject() {
    $("p-title").textContent = open.name;
    const rows = [...open.versions].reverse();
    $("versions-title").textContent = `Versions · ${rows.length}`;
    draw("versions", rows.map((v, i) => `<div class="version" data-live-id="version-${esc(v.id)}"><span class="row__text"><b>Version ${esc(v.n)}</b><span>${
      esc([ago(v.at), v.note].filter(Boolean).join(" · "))}</span></span>${i ? `<button class="dk-btn dk-btn--ghost" data-key="${esc(v.id)}" aria-label="Restore version ${esc(v.n)}">Restore</button>` : ""}</div>`).join(""));
  }

  /** Reads the open project again: after a build here, or a change by an agent or a teammate. */
  async function reread() {
    const id = open?.id;
    if (!id) return;
    let record;
    try {
      record = (await rpc("project", { project: id })).project;
    } catch (err) {
      return fail(err); // deleted or out of reach: what is on screen stays
    }
    if (open?.id !== id) return;
    open = record;
    paintProject();
    editor.changed(record);
  }

  $("back").onclick = () => close();
  $("versions").onclick = async (e) => {
    const b = e.target.closest("[data-key]");
    if (!b || (editor.dirty() && !await leaving())) return;
    if (await act(b, () => rpc("project_restore", { project: open.id, version: b.dataset.key }))) {
      editor.discard();
      await reread();
    }
  };

  // -------------------------------------------------------- where models go
  function done(text, path) {
    saved = path || "";
    $("show-file").hidden = !saved;
    if (text) $("p-status").textContent = text;
  }

  const fileName = (path) => String(path).replace(/^.*[\\/]/, "");

  async function send(button, working, method, params, said) {
    if (!await editor.settle()) return; // what goes out is what the script says now
    done(working, "");
    const out = await act(button, () => rpc(method, { project: open.id, ...params }));
    if (out) done(said(out), out.file || out.path);
    else editor.status();
  }

  const formats = DuckyKit.dropdown({
    label: "Export", placeholder: "Export", value: "", options: FORMATS.map(([value, label]) => ({ value, label })),
    onChange(format) {
      formats.set("");
      send(formats.el.querySelector("button"), "Exporting", "export", { format }, (out) => `Saved ${fileName(out.file || out.path || format)}`);
    },
  });
  $("export").append(formats.el);
  $("to-uefn").onclick = () => send($("to-uefn"), "Importing into UEFN", "to_uefn", {}, () => "Imported into UEFN");
  $("to-blender").onclick = () => send($("to-blender"), "Making a Blender file", "to_blender", {}, () => "Ready for Blender");
  $("show-file").onclick = () => act($("show-file"), () => rpc("studio_show_file", { path: saved }));

  // -------------------------------------------------------------------- page
  pages.projects = {
    look() {
      if (open) editor.wake();
      else read();
    },
    tick() { if (open) editor.wake(); },
    live: () => (open ? `${open.id}:project` : ""),
    open: (id) => openProject(id, false),
    close: () => close(false),
    /** Records changed: here (``project``), by a teammate (``keys``; none: anything), or the whole copy. */
    changed({ reason, keys, project }) {
      if (reason === "switched") {
        open = list = null;
        opening = renaming = deleted = "";
        pictures.clear();
        $("gallery-status").textContent = "";
        editor.close();
        screen();
        return read();
      }
      const hit = (id) => (project ? project === id : !keys || keys.includes(`project.${id}`) || keys.includes(`pictures/${id}.png`));
      for (const path of pictures.keys()) if (hit(path.slice("pictures/".length, -".png".length))) pictures.delete(path);
      if (open && hit(open.id)) reread();
      clearTimeout(listing);
      listing = setTimeout(() => { if (!open && list) refresh(); }, 300); // a team's builds come in bursts
    },
  };

  /** The list again, with the pictures that changed, at the place the person had scrolled to. */
  async function refresh() {
    const at = $("gallery-page").scrollTop;
    await read();
    for (const img of $("gallery").querySelectorAll("img[src]")) if (!pictures.has(img.dataset.picture)) img.removeAttribute("src");
    await fill();
    $("gallery-page").scrollTop = at;
  }

  editor.onSaved = reread;
})();
