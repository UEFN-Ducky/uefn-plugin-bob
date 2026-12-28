/**
 * The open project's script beside its model: build on Ctrl+Enter or Ctrl+S, a slider for every
 * ``name = number`` line, pictures with progress, and "Ask a ducky". projects.js opens and closes it.
 */
(function () {
  "use strict";

  const { $, esc, rpc, call, count, draw, fail, act, JOB, onJob, finish, progressBar, scene, sendNotes } = window.BobTab;
  const SLIDE_MS = 300; // a slider that stands still this long builds
  const LINE_PX = 20, PAD_PX = 8; // as --line and the padding in studio.css
  const SIZES = [[1280, 720], [1920, 1080], [1080, 1080], [800, 600]];

  const field = $("script");
  let project = null; // the record on screen
  let kept = ""; // the script the project has
  let sent = null; // the script of the build that runs
  let building = null, soon = 0, problem = null, conv = null;

  const view = scene($("p-stage"), $("p-note"), {
    chat: () => (conv ? { id: conv, name: project.name } : null),
    item: () => (project ? project.name : ""),
    empty: "",
  });

  const dirty = () => Boolean(project) && field.value !== kept;
  const status = (text) => { $("p-status").textContent = text ?? standing(); };
  let last = null; // what the last good build said

  function standing() {
    if (problem) return "The last good model is shown";
    if (dirty()) return "Not built yet";
    return last ? `Version ${last.version} · ${count(last.parts.length, "part")}` : "";
  }

  // ------------------------------------------------------------------ script
  function numbers() {
    const n = field.value.split("\n").length, bad = problem?.line || 0;
    draw("lines", Array.from({ length: n }, (_, i) => (i + 1 === bad ? `<span class="is-bad">${i + 1}</span>` : i + 1)).join("\n"));
    $("bad-line").hidden = !bad;
    follow();
  }

  function follow() {
    $("lines").scrollTop = field.scrollTop;
    $("bad-line").style.transform = `translateY(${((problem?.line || 1) - 1) * LINE_PX - field.scrollTop}px)`;
  }

  /** Puts another text in, and leaves the person's cursor and place where they are. */
  function write(text) {
    const { selectionStart, selectionEnd, scrollTop, scrollLeft } = field;
    field.value = text;
    if (document.activeElement === field) field.setSelectionRange(selectionStart, selectionEnd);
    field.scrollTop = scrollTop;
    field.scrollLeft = scrollLeft;
    numbers();
  }

  function blame(error) {
    problem = error;
    $("problem").hidden = !error;
    $("problem").innerHTML = error ? `<b>${error.line ? `Line ${error.line}` : "Bob couldn't build this"}</b>${esc(error.text)}` : "";
    numbers();
  }

  $("problem").onclick = () => {
    if (!problem?.line) return field.focus();
    const rows = field.value.split("\n"), start = rows.slice(0, problem.line - 1).join("\n").length + (problem.line > 1 ? 1 : 0);
    const at = start + Math.max(0, (problem.column || 1) - 1);
    field.focus();
    field.setSelectionRange(at, at);
    field.scrollTop = (problem.line - 1) * LINE_PX + PAD_PX - field.clientHeight / 2;
    follow();
  };

  field.onscroll = follow;
  field.oninput = () => {
    clearTimeout(soon);
    if (problem) problem = { ...problem, line: 0 }; // its line may have moved
    numbers();
    if (!building) status();
  };
  $("project-page").addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || (e.key !== "Enter" && e.key.toLowerCase() !== "s")) return;
    e.preventDefault();
    build();
  });
  $("build").onclick = () => build();

  // ------------------------------------------------------------------- build
  /** Builds what the script says now, one build after the other. True when the model is up to date. */
  async function build() {
    clearTimeout(soon);
    while (building) await building;
    if (!project) return false;
    building = run(project.id, field.value);
    try {
      return await building;
    } finally {
      building = null;
    }
  }

  async function run(id, text) {
    if (!text.trim()) {
      fail("The script is empty");
      return false;
    }
    sent = text;
    status("Building");
    let out;
    try { // not ``rpc``: a script that fails answers with the line, which an Error can't carry
      out = await call("plugin.call", { method: "build", params: { project: id, script: text } });
    } catch (err) {
      out = { ok: false, error: err.message };
    }
    sent = null;
    if (project?.id !== id) return false;
    const refused = !out?.ok && typeof out?.error !== "object";
    fail(refused ? out?.error || "Bob didn't answer" : null); // locked, or no Bob: nothing was saved
    if (refused) {
      status();
      return false;
    }
    kept = text;
    blame(out.ok ? null : out.error);
    if (out.ok) {
      last = out;
      view.open(""); // the builds of this page
    } else if (view.key === null) view.say("No model yet", "Fix the script and build it again");
    hints(out.warnings || []);
    status();
    editor.onSaved();
    sliders(id);
    return Boolean(out.ok);
  }

  function hints(list) {
    $("warnings-box").hidden = !list.length;
    draw("warnings", list.map((text) => `<p>${esc(text)}</p>`).join(""));
  }

  // ------------------------------------------------------------------ values
  const NUMBER = "([+-]?(?:\\d+\\.?\\d*|\\.\\d+)(?:[eE][+-]?\\d+)?)";
  let shown = []; // [{name, text, slider, max, step}]

  /** Where the script sets ``name``: the line's number and the number as it is written. */
  function find(name) {
    const line = new RegExp(`^(${name}[ \\t]*=[ \\t]*)${NUMBER}(?=[ \\t]*(?:#.*)?$)`);
    const rows = field.value.split("\n");
    for (let i = 0; i < rows.length; i++) {
      const m = line.exec(rows[i]);
      if (m) return { rows, i, head: m[1], text: m[2] };
    }
    return null;
  }

  const places = (text) => (/^[^eE]*\.(\d*)/.exec(text)?.[1] || "").length;

  /** A slider from nothing to twice the number, fine enough to hit it and to be worth dragging. */
  function range(text) {
    const size = Math.abs(Number(text)), whole = !/[.eE]/.test(text);
    if (whole) return { step: 1, max: Math.max(10, size * 2) };
    let digits = Math.min(6, places(text));
    while (digits < 6 && (size * 2 || 1) * 10 ** digits < 50) digits += 1;
    const step = Number((10 ** -digits).toFixed(digits));
    return { step, max: size ? Math.ceil((size * 2) / step) * step : 1 };
  }

  function set(name, value) {
    const at = find(name);
    if (!at) return;
    const whole = !/[.eE]/.test(at.text);
    const text = !whole && Number.isInteger(value) ? value.toFixed(1) : String(value);
    at.rows[at.i] = at.rows[at.i].replace(at.head + at.text, () => at.head + text);
    write(at.rows.join("\n"));
    status();
  }

  async function sliders(id) {
    let rows;
    try {
      rows = await rpc("values", { project: id });
    } catch (err) {
      return fail(err);
    }
    if (project?.id !== id || dirty()) return; // newer numbers are on their way
    const now = rows.map(({ name }) => ({ name, at: find(name) })).filter((r) => r.at);
    const fits = now.length === shown.length && now.every(({ name, at }, i) => {
      const s = shown[i], v = Number(at.text);
      return s.name === name && Math.abs(v) <= s.max && v >= s.min && places(at.text) <= places(String(s.step));
    });
    if (fits) return now.forEach(({ at }, i) => { if (shown[i].slider.value !== Number(at.text)) shown[i].slider.set(Number(at.text)); });
    $("values").innerHTML = now.length ? "" : '<div class="none">Lines like width = 1.2 in the script get a slider here</div>';
    shown = now.map(({ name, at }) => {
      const { step, max } = range(at.text), min = Number(at.text) < 0 ? -max : 0;
      const slider = DuckyKit.slider({
        label: name, min, max, step, value: Number(at.text), format: String,
        onInput: (v) => { clearTimeout(soon); set(name, v); },
        onChange: (v) => {
          set(name, v);
          clearTimeout(soon);
          soon = setTimeout(() => { if (dirty()) build(); }, SLIDE_MS);
        },
      });
      slider.el.dataset.liveId = `value-${name}`;
      $("values").append(slider.el);
      return { name, min, max, step, slider };
    });
  }

  // ---------------------------------------------------------------- pictures
  let kind = "preview", size = SIZES[0].join("x");
  let job = null; // {id} of the picture that is made

  const quality = DuckyKit.segmented({
    label: "Quality", value: kind, options: [{ value: "preview", label: "Preview" }, { value: "full", label: "Full" }],
    onChange(v) { kind = v; sizes.el.hidden = v === "preview"; },
  });
  const sizes = DuckyKit.dropdown({
    label: "Size", value: size, options: SIZES.map(([w, h]) => ({ value: `${w}x${h}`, label: `${w} × ${h}` })), onChange(v) { size = v; },
  });
  sizes.el.hidden = true;
  $("render").innerHTML = `<div id="render-now" hidden></div>
    <button class="dk-btn dk-btn--secondary" id="render-go">Make a picture</button>
    <button class="dk-btn dk-btn--ghost" id="render-stop" hidden>Cancel</button>
    <button class="dk-btn dk-btn--ghost" id="render-show" hidden>Show the picture</button>`;
  $("render").prepend(quality.el, sizes.el);

  function rendering(row) {
    $("render-now").hidden = $("render-stop").hidden = !row;
    $("render-go").hidden = Boolean(row);
    $("render-show").hidden = Boolean(row) || !project?.picture;
    if (row) $("render-now").innerHTML = `${progressBar(row.percent)}<div class="dk-muted">${esc(row.detail || "Making the picture")}</div>`;
  }

  onJob((row) => { if (job?.id === row.id) rendering(row); });

  $("render-go").onclick = async () => {
    if (!await settle()) return;
    const { id } = project, mine = job = { id: `${JOB}render-${id}` };
    const [width, height] = size.split("x").map(Number);
    rendering({});
    fail(null);
    try {
      await finish("render", { project: id, preview: kind === "preview", ...(kind === "full" ? { width, height } : {}) }, () => job === mine);
      if (job !== mine) return;
      job = null;
      await editor.onSaved();
      await show();
    } catch (err) {
      if (job === mine) fail(err);
    } finally {
      if (job === mine) job = null;
      if (!job) rendering(null);
    }
  };

  $("render-stop").onclick = () => {
    rpc("cancel_job", { job_id: job.id }).catch(fail);
    job = null;
    rendering(null);
  };

  async function show() {
    if (!project?.picture) return;
    const got = await call("files.get", { path: project.picture }).catch(() => null);
    if (!got?.b64) return fail("The picture isn't on this PC yet");
    $("shot").querySelector("img").src = `data:image/png;base64,${got.b64}`;
    $("shot").hidden = false;
    $("shot-close").focus();
  }
  $("render-show").onclick = show;
  $("shot-close").onclick = () => { $("shot").hidden = true; };

  // ------------------------------------------------------------- ask a ducky
  $("wish").onkeydown = (e) => { if (e.key === "Enter") $("ask").click(); }; // the app's frame lets no form be sent
  $("ask").onclick = async () => {
    const wish = $("wish").value.trim();
    if (!wish) return $("wish").focus();
    if (dirty()) await build(); // the ducky reads the project, not this page
    if (!project || dirty()) return;
    const { id, name } = project;
    const dock = {
      key: `project-${id}`, title: name, place: "bottom", expanded: true,
      brief: `The person has the Bob project "${name}" (id ${id}) open in the Bob tab. Read it with bob_project and change it with bob_build(project="${id}", edits=[...]). Every build shows up in the tab at once.`,
    };
    await act($("ask"), async () => {
      const chat = await call("chat.open", dock);
      try {
        await sendNotes({ to: chat.conv_id, name, notes: [{ part: "", maker: "", at: [0, 0, 0], text: wish, files: [] }] }, `the Bob project ${name} (${id})`);
      } catch { // the wish waits in the chat's own box instead
        await call("chat.open", { ...dock, conv_id: chat.conv_id, draft: `Bob project ${name} (${id}): ${wish}` });
      }
      conv = chat.conv_id;
      $("wish").value = "";
    });
  };

  // ------------------------------------------------ for projects.js
  /** Builds unbuilt changes. False when the model isn't what the script says. */
  async function settle() {
    if (dirty() || building) return build();
    if (problem) status("Fix the script first");
    return !problem;
  }

  const notice = (on) => { $("notice").hidden = !on; };
  $("take-theirs").onclick = () => {
    editor.discard();
    build();
  };
  $("keep-mine").onclick = () => notice(false); // the next build makes it the newest version; theirs stays in Versions

  const editor = window.BobTab.editor = {
    onSaved: () => {}, // set by projects.js: the record has changed
    dirty,
    settle,
    status: () => status(),
    open(record) {
      editor.close();
      project = record;
      field.value = kept = record.script;
      field.scrollTop = 0;
      numbers();
      rendering(null);
      view.say("Building the model", "");
      build();
    },
    close() {
      clearTimeout(soon);
      if (project && conv) call("chat.close").catch(() => { /* it was closed by hand */ });
      project = last = conv = null;
      shown = [];
      field.value = kept = "";
      $("values").textContent = "";
      $("shot").hidden = true;
      hints([]);
      blame(null);
      notice(false);
      view.close();
      job = null; // a picture goes on, in the app's list of running work
    },
    /** The record is newer. A script someone else changed comes in, unless the person is typing. */
    changed(record) {
      project = record;
      if (!job) rendering(null);
      if (record.script === kept) return;
      if (record.script === sent || record.script === field.value) {
        kept = record.script;
        return;
      }
      const typing = dirty() || building;
      kept = record.script;
      if (typing) return notice(true);
      write(kept);
      build();
    },
    /** Lets the person's unbuilt changes go. */
    discard() {
      notice(false);
      write(kept);
      blame(null);
    },
    wake: () => view.wake(),
  };
})();
