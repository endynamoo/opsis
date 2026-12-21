/* Opsis launcher, project view and the cockpit. No framework, no build step. */
const $ = (sel) => document.querySelector(sel);

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = response.statusText;
    try { const body = await response.json(); detail = body.detail || detail; } catch (e) { /* empty body */ }
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

function say(el, text, kind) {
  el.textContent = text;
  el.className = "status" + (kind ? " " + kind : "");
}

function mediaUrl(pid, partId, rel) {
  return `/api/media?pid=${encodeURIComponent(pid)}&part_id=${encodeURIComponent(partId)}`
    + `&rel=${encodeURIComponent(rel)}`;
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

/* Times are always m:ss so a timeline number never needs a unit guess. */
function clock(secs) {
  const total = Math.max(0, Math.round(Number(secs) || 0));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function ago(moment) {
  if (!moment) return "";
  const then = Date.parse(moment);
  if (Number.isNaN(then)) return "";
  const mins = Math.round((Date.now() - then) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  return `${Math.round(mins / 60)} h ago`;
}

/* What stretching means, in words, for one beat. */
function handlingLine(beat) {
  const handling = beat.handling || {};
  const clip = beat.clip_secs;
  const wanted = beat.wanted_secs;
  if (!beat.clip) return `no clip yet; needs ${wanted.toFixed(1)} s`;
  if (clip === null || clip === undefined) return `${wanted.toFixed(1)} s wanted`;
  const ratio = clip / wanted;
  if (handling.kind === "freeze") {
    return `${clip.toFixed(1)} s clip for ${wanted.toFixed(1)} s; holds its last frame`;
  }
  if (handling.kind === "fits" || ratio >= 0.95) {
    return `${clip.toFixed(1)} s clip for ${wanted.toFixed(1)} s; fits`;
  }
  if (handling.kind === "pingpong") {
    return `${clip.toFixed(1)} s clip for ${wanted.toFixed(1)} s; plays forward, then back`;
  }
  return `${clip.toFixed(1)} s clip for ${wanted.toFixed(1)} s; slowed to fit`;
}

/* ---------------------------------------------------------------- health */
const ENGINE_LABEL = {
  working: "Working",
  error: "Error",
  idle: "Idle · loaded",
  unloaded: "Idle · unloaded",
  offline: "Worker offline",
};

function engineLine(body) {
  if (body.state === "working") {
    const job = body.job || {};
    const what = job.kind ? `${job.kind}` : "job";
    const targets = (job.targets || []).length;
    const mins = job.elapsed != null ? Math.max(1, Math.round(job.elapsed / 60)) : null;
    return `${what}${targets ? " × " + targets : ""}${mins ? " · " + mins + " min" : ""}` +
      (body.queued ? ` · ${body.queued} waiting` : "");
  }
  if (body.state === "error") {
    const failure = body.error || {};
    const when = failure.ago != null
      ? (failure.ago < 90 ? "just now" : `${Math.round(failure.ago / 60)} min ago`)
      : "";
    return `${failure.kind || "a job"} failed${when ? " " + when : ""}`;
  }
  if (body.state === "idle") {
    const up = Object.entries(body.models || {}).filter(([, m]) => m.up).map(([k]) => k);
    return up.length ? up.join(" + ") + " resident" : "";
  }
  if (body.state === "unloaded") return "nothing loaded";
  if (body.state === "offline") {
    return body.queued ? `${body.queued} job(s) waiting, no worker` : "start the worker to render";
  }
  return "";
}

async function pollEngine() {
  const pill = $("#engine-pill");
  if (!pill) return;
  try {
    const body = await api("/api/engine");
    pill.dataset.state = body.state;
    pill.querySelector(".state").textContent = ENGINE_LABEL[body.state] || body.state;
    pill.querySelector(".note").textContent = engineLine(body);
    cockpit.engine = body;
    renderEngineSheet(body);
  } catch (err) {
    pill.dataset.state = "offline";
    pill.querySelector(".state").textContent = "Engine unknown";
    pill.querySelector(".note").textContent = err.message;
  }
}

function renderEngineSheet(body) {
  const sheet = $("#engine-sheet");
  if (!sheet || !sheet.classList.contains("open")) return;
  const models = Object.entries(body.models || {}).map(([name, model]) =>
    `<div class="kv"><span>${name}</span><b class="${model.up ? "ok" : ""}">` +
    `${model.up ? "loaded" : "unloaded"}</b><span class="dim">:${model.port}</span></div>`).join("");
  const worker = body.worker || {};
  const job = body.job;
  const error = body.error;
  const checked = body.checked_at
    ? Math.max(0, Math.round((Date.now() - Date.parse(body.checked_at)) / 1000)) : null;
  sheet.innerHTML = `
    <div class="pane-head"><span>Engine · ${ENGINE_LABEL[body.state] || body.state}</span>
      <button class="chev" id="e-close" title="close (Esc)">✕</button></div>
    <div class="pane-body">
      <div class="kv"><span>worker</span><b class="${worker.alive ? "ok" : "warn"}">${
        worker.alive ? "alive" : "not running"}</b></div>
      ${worker.name ? `<div class="kv"><span>process</span><b>${escapeHtml(worker.name)}</b></div>` : ""}
      ${models}
      <div class="kv"><span>queue</span><b>${body.queued || 0} waiting</b></div>
      ${job ? `<div class="kv"><span>now</span><b>${escapeHtml(job.kind)} · ${(job.targets || []).length} target(s)</b></div>
        <div class="beat-text">${escapeHtml(job.detail || "running")}</div>` : ""}
      ${error ? `<div class="cont-block"><div class="cont-head">Last failure</div>
        <div class="finding bad">${escapeHtml(error.detail || "")}</div></div>` : ""}
      <p class="sub" style="padding:8px 12px 0">${
        checked === null ? "" : `checked ${checked} s ago`}</p>
    </div>`;
  $("#e-close").onclick = () => closeEngineSheet();
}

function openEngineSheet() {
  $("#engine-sheet").classList.add("open");
  $("#e-scrim").classList.add("on");
  pollEngine();
}

function closeEngineSheet() {
  $("#engine-sheet").classList.remove("open");
  $("#e-scrim").classList.remove("on");
}

async function loadHealth() {
  try {
    const h = await api("/api/health");
    cockpit.health = h;
    if (!$("#part-size").value || $("#part-size").value === "13") $("#part-size").value = h.part_size;
  } catch (err) {
    console.error("opsis: health failed:", err.message);
  }
  await pollEngine();
}

/* -------------------------------------------------------------- projects */
async function loadProjects() {
  const box = $("#projects");
  try {
    const projects = await api("/api/projects");
    rail.films = projects;
    renderRail();
    if (!box) return;              // the rail is the film list on the front door
    box.innerHTML = "";
    if (!projects.length) {
      box.innerHTML = `<p class="empty">Nothing yet. Make one on the left.</p>`;
      return;
    }
    projects.forEach((p) => {
      const row = document.createElement("div");
      row.className = "project";
      row.innerHTML = `
        <div class="t">${escapeHtml(p.title)}${p.author ? ` <span class="m">· ${escapeHtml(p.author)}</span>` : ""}</div>
        <div class="m">${p.chapter_count} chapter${p.chapter_count === 1 ? "" : "s"} ·
          ${p.paragraph_count} paragraphs · ${p.parts.length} part${p.parts.length === 1 ? "" : "s"} ·
          ${p.part_size}/part</div>`;
      row.onclick = () => openProject(p.id);
      box.appendChild(row);
    });
  } catch (err) {
    box.innerHTML = `<p class="empty">Could not list projects: ${escapeHtml(err.message)}</p>`;
  }
}

async function createProject() {
  const status = $("#status");
  const file = $("#file").files[0];
  const text = $("#text").value.trim();
  const url = $("#url").value.trim();
  const title = $("#title").value.trim();
  if (!title) { say(status, "A title is needed.", "bad"); return; }
  if (!file && !text && !url) { say(status, "Give a file, some text, or a link.", "bad"); return; }

  const form = new FormData();
  form.append("title", title);
  form.append("author", $("#author").value.trim());
  form.append("part_size", $("#part-size").value || "13");
  if (file) form.append("file", file);
  else if (text) form.append("text", text);
  else form.append("url", url);

  $("#create").disabled = true;
  say(status, file ? `Reading ${file.name}…` : "Working…");
  try {
    const project = await api("/api/projects", { method: "POST", body: form });
    say(status, `Made “${project.title}” — ${project.chapter_count} chapters, ${project.parts.length} parts.`, "ok");
    ["#title", "#author", "#text", "#url", "#file"].forEach((sel) => { $(sel).value = ""; });
    $("#dropLabel").textContent = "Drop a book here, or click to choose";
    await loadProjects();
    openProject(project.id);
  } catch (err) {
    say(status, err.message, "bad");
  } finally {
    $("#create").disabled = false;
  }
}

/* ---------------------------------------------------------------- detail */
let current = null;

function show(view) {
  ["#launcher", "#detail", "#cockpit", "#board"].forEach((sel) => { $(sel).hidden = sel !== view; });
  const cockpitView = view === "#cockpit";
  const boardView = view === "#board";
  $("#c-tabs").hidden = !cockpitView;
  $("#nowbar").hidden = !cockpitView;
  $("#c-back").hidden = !(cockpitView || boardView);
  if (boardView) return;                 // the board writes its own title and meta
  if (!cockpitView) {
    const titles = view === "#detail"
      ? [current ? current.title : "Project", current ? projectMeta(current) : ""]
      : ["", ""];           // the front door has its own heading
    $("#c-title").textContent = titles[0];
    $("#c-meta").textContent = titles[1];
  }
}

function projectMeta(p) {
  const parts = (p.parts || []).length;
  return `${(p.chapters || []).length} chapters · ${p.paragraph_count || 0} paragraphs`
    + ` · ${parts} part${parts === 1 ? "" : "s"} · ${p.part_size}/part`;
}

/* ------------------------------------------------------------------- rail */
/* Two panels in one rail: the films you have, and the parts of the one you opened.
   Navigation lives here so the stage never has to be a navigation screen. */
const rail = { tab: "films", films: [], chapter: null };

function renderRail() {  const host = $("#rail-body");
  if (!host) return;
  $("#rail-tabs").querySelectorAll("button").forEach((button) => {
    button.classList.toggle("on", button.dataset.rail === rail.tab);
  });
  if (rail.tab === "films") {
    if (!rail.films.length) {
      host.innerHTML = `<p class="empty">No films yet. Make one.</p>`;
      return;
    }
    host.innerHTML = rail.films.map((p) => {
      const on = current && current.id === p.id ? " on" : "";
      return `<button class="rail-row${on}" data-film="${escapeHtml(p.id)}">
        <span class="t">${escapeHtml(p.title)}</span>
        <span class="m">${(p.parts || []).length} part${(p.parts || []).length === 1 ? "" : "s"} · ${p.paragraph_count || 0} ¶</span>
      </button>`;
    }).join("");
    host.querySelectorAll("[data-film]").forEach((row) => {
      row.onclick = () => { location.hash = `#/b/${row.dataset.film}`; };
    });
    return;
  }
  if (!current) {
    host.innerHTML = `<p class="empty">Open a film first.</p>`;
    return;
  }
  const parts = current.parts || [];
  const chapters = current.chapters || [];
  if (!parts.length) {
    host.innerHTML = `<p class="empty">This film has no parts yet.</p>`;
    return;
  }
  const rows = [];
  const previews = current.previews || {};
  if (!rail.chapter) rail.chapter = chapters[0] ? chapters[0].id : null;
  chapters.forEach((chapter) => {
    const mine = parts.filter((part) => part.chapter === chapter.id);
    if (!mine.length) return;
    const open = rail.chapter === chapter.id;
    const title = escapeHtml(String(chapter.title || chapter.id).replace(/[_*`]/g, ""));
    rows.push(`<button class="rail-row chapter${open ? " open" : ""}" data-chapter="${escapeHtml(chapter.id)}">
      <span class="t">${title}</span><span class="m">${mine.length}</span></button>`);
    if (!open) return;
    mine.forEach((part) => {
      rows.push(partCard(part, previews, cockpit.partId === part.id,
        (current.workspaces || {})[part.id]));
    });
  });
  // A part whose chapter is not listed still has to be reachable.
  parts.filter((part) => !chapters.some((chapter) => chapter.id === part.chapter))
    .forEach((part) => {
      rows.push(partCard(part, previews, cockpit.partId === part.id,
        (current.workspaces || {})[part.id]));
    });
  host.innerHTML = rows.join("");
  host.querySelectorAll("[data-chapter]").forEach((row) => {
    row.onclick = () => {
      rail.chapter = row.dataset.chapter;
      renderRail();
      renderChapters(current);       // the stage follows the rail, one chapter at a time
    };
  });
  host.querySelectorAll(".bundle").forEach((row) => {
    row.onclick = () => {
      openCockpit(current.id, row.dataset.part).catch((error) => {
        say($("#d-status") || $("#rail-status"), `Could not open that part: ${error.message}`, "bad");
      });
    };
  });
}

/* A part is a stack of pages: "¶105–117" is eleven numerals and eleven numerals are not
   recognisable, so the front page shows the paragraph you would actually read and the
   sheets behind it say how many more there are. */
function partCard(part, previews, on, attached) {
  const range = part.label || part.id;
  const label = part.from ? String(part.from) : range;   // the page you land on, not the range
  const count = Number(part.count || 0) || 0;
  const opening = (previews || {})[part.id]
    || `${count} paragraph${count === 1 ? "" : "s"}`;
  const more = count > 1 ? `+${count - 1}` : "";
  return `<button class="bundle${on ? " on" : ""}${attached ? " attached" : ""}"
      data-part="${escapeHtml(part.id)}" title="${escapeHtml(range)} — ${escapeHtml(opening)}">
    <span class="sheet s1"></span><span class="sheet s2"></span>
    <span class="face">
      <span class="head"><b>${escapeHtml(label)}</b>${more ? `<i>${more}</i>` : ""}</span>
      <span class="line">${escapeHtml(opening)}</span>
    </span>
  </button>`;
}

async function openProject(id) {
  const p = await api(`/api/projects/${id}`);
  current = p;
  show("#detail");
  rail.tab = "parts";
  rail.chapter = (p.parts[0] && p.parts[0].chapter) || null;
  renderRail();
  setHash(`#/p/${id}`);
  $("#d-title").textContent = p.title;
  // The topbar already carries chapters/paragraphs/parts; repeating them here was noise.
  $("#d-meta").textContent = [p.author,
    p.source && p.source.kind ? `from a ${p.source.kind}` : null].filter(Boolean).join(" · ");
  $("#d-part-size").value = p.part_size;
  $("#look-subject").value = (p.look || {}).subject || "";
  $("#look-identity").value = (p.look || {}).identity || "";
  $("#look-style").value = (p.look || {}).style || "";
  const lookStatus = $("#look-status");
  if (!((p.look || {}).identity || "").trim()) {
    say(lookStatus, "Empty: keyframes and motion fall back to a generic figure.", "bad");
  } else {
    say(lookStatus, "");
  }

  const select = $("#ws-part");
  select.innerHTML = p.parts.map((part) =>
    `<option value="${escapeHtml(part.id)}">${escapeHtml(part.chapter)} ${escapeHtml(part.label)}</option>`).join("");

  renderChapters(p);
}

function renderChapters(p) {
  const byChapter = new Map();
  p.parts.forEach((part) => {
    if (!byChapter.has(part.chapter)) byChapter.set(part.chapter, []);
    byChapter.get(part.chapter).push(part);
  });
  const previews = p.previews || {};
  const chapters = p.chapters.filter((chapter) => (byChapter.get(chapter.id) || []).length);
  if (!rail.chapter || !chapters.some((chapter) => chapter.id === rail.chapter)) {
    rail.chapter = chapters.length ? chapters[0].id : null;
  }

  /* One chapter at a time. All 191 bundles at once was a wall you scrolled through; six
     titles and the chapter you are in is a shelf you read. */
  const strip = chapters.map((chapter) => {
    const on = chapter.id === rail.chapter ? " on" : "";
    const title = escapeHtml(String(chapter.title || chapter.id).replace(/[_*`]/g, ""));
    const count = (byChapter.get(chapter.id) || []).length;
    return `<button class="chapter-tab${on}" data-chapter="${escapeHtml(chapter.id)}">
      ${title}<i>${count}</i></button>`;
  }).join("");

  const chapter = chapters.find((entry) => entry.id === rail.chapter);
  const parts = chapter ? byChapter.get(chapter.id) : [];
  const cells = parts.map((part) => {
    const attached = Boolean((p.workspaces || {})[part.id]);
    const range = part.label || part.id;
    const label = part.from ? String(part.from) : range;
    const count = Number(part.count || 0) || 0;
    const opening = previews[part.id] || `${count} paragraphs`;
    const more = count > 1 ? `+${count - 1}` : "";
    return `<button class="bundle${attached ? " attached" : ""}" data-part="${escapeHtml(part.id)}"
        ${attached ? `data-open="${escapeHtml(part.id)}"` : `data-pick="${escapeHtml(part.id)}"`}
        title="${escapeHtml(range)} — ${escapeHtml(opening)}${attached ? "" : " (attach a workspace)"}">
      <span class="sheet s1"></span><span class="sheet s2"></span>
      <span class="face">
        <span class="head"><b>${escapeHtml(label)}</b>${more ? `<i>${more}</i>` : ""}</span>
        <span class="line">${escapeHtml(opening)}</span>
      </span>
    </button>`;
  }).join("");

  $("#d-chapters").innerHTML = `<nav class="chapter-strip">${strip}</nav>
    <div class="bundles">${cells || `<p class="empty">no parts</p>`}</div>`;

  $("#d-chapters").querySelectorAll("[data-chapter]").forEach((button) => {
    button.onclick = () => {
      rail.chapter = button.dataset.chapter;
      renderRail();
      renderChapters(current);
    };
  });
  $("#d-chapters").querySelectorAll("button[data-open]").forEach((button) => {
    button.onclick = () => openCockpit(current.id, button.dataset.open);
  });
  $("#d-chapters").querySelectorAll("button[data-pick]").forEach((button) => {
    button.onclick = () => {
      $("#d-setup").open = true;
      $("#ws-part").value = button.dataset.pick;
      $("#ws-path").focus();
      say($("#ws-status"), "Paste the workspace folder, then Attach.");
    };
  });
}

async function saveLook() {
  if (!current) return;
  const status = $("#look-status");
  const form = new FormData();
  form.append("subject", $("#look-subject").value);
  form.append("identity", $("#look-identity").value);
  form.append("style", $("#look-style").value);
  say(status, "Saving…");
  try {
    current = await api(`/api/projects/${current.id}/look`,
      { method: "PATCH", body: form });
    say(status, "Saved. New renders use these words.", "ok");
    await loadProjects();
  } catch (err) {
    say(status, err.message, "bad");
  }
}

async function attachWorkspace() {  const status = $("#ws-status");
  const form = new FormData();
  form.append("part_id", $("#ws-part").value);
  form.append("path", $("#ws-path").value.trim());
  const copy = $("#ws-copy").checked;
  form.append("copy_in", copy ? "true" : "false");
  say(status, copy ? "Copying into the project…" : "Attaching…");
  try {
    current = await api(`/api/projects/${current.id}/workspaces`, { method: "POST", body: form });
    say(status, copy ? "Copied in and attached. The original folder is untouched." : "Attached.", "ok");
    renderChapters(current);
    await loadProjects();
  } catch (err) {
    say(status, err.message, "bad");
  }
}

async function replan() {
  if (!current) return;
  const form = new FormData();
  form.append("part_size", $("#d-part-size").value);
  say($("#d-status"), "Re-planning…");
  try {
    current = await api(`/api/projects/${current.id}/parts`, { method: "POST", body: form });
    say($("#d-status"), `${current.parts.length} parts.`, "ok");
    $("#ws-part").innerHTML = current.parts.map((part) =>
      `<option value="${escapeHtml(part.id)}">${escapeHtml(part.chapter)} ${escapeHtml(part.label)}</option>`).join("");
    renderChapters(current);
    await loadProjects();
  } catch (err) {
    say($("#d-status"), err.message, "bad");
  }
}

/* --------------------------------------------------------------- cockpit */
const cockpit = {
  projectId: null, partId: null, timeline: null, flat: [],
  selected: -1, anchor: -1, selection: new Set(),
  jobs: [], continuity: { findings: [], by_beat: {}, checked: 0 }, timer: null,
};
let dragging = false;

function flattenBeats(timeline) {
  const flat = [];
  timeline.shots.forEach((shot) => {
    shot.beats.forEach((beat) => { flat.push({ shot, beat }); });
  });
  return flat;
}

function targetOf(entry) {
  return `${String(entry.shot.i).padStart(2, "0")}_${entry.beat.k}`;
}

async function openCockpit(projectId, partId, tab) {
  const timeline = await api(`/api/projects/${projectId}/parts/${partId}/timeline`);
  if (!current || current.id !== projectId) current = await api(`/api/projects/${projectId}`);
  Object.assign(cockpit, {
    projectId, partId, timeline, flat: flattenBeats(timeline),
    selected: 0, anchor: 0, selection: new Set([0]), jobs: [],
  });
  show("#cockpit");
  setHash(`#/p/${projectId}/c/${partId}/${tab || "story"}`);
  $("#c-tabs").hidden = false;
  if (!rail.films.length) await loadProjects();   // the rail needs the film list even on a deep link
  const opened = (current && current.parts || []).find((part) => part.id === partId);
  rail.tab = "parts";
  if (opened && opened.chapter) rail.chapter = opened.chapter;
  renderRail();

  $("#c-title").textContent = current.title;
  $("#c-meta").textContent = [
    `${timeline.part.chapter} ${timeline.part.label || ""}`.trim(),
    `${timeline.shots.length} shots`,
    `${timeline.beat_count} beats`,
    clock(timeline.total_secs),
  ].filter(Boolean).join(" · ");

  renderStage("timeline", renderTimeline);
  renderStage("actions", renderActions);
  renderStage("story", renderStory);
  renderStage("film", renderFilm);
  renderStage("tabs", () => showTab(tab || "story"));
  selectBeat(0);
  await refreshJobs();
  await refreshContinuity();
  startPolling();
}

const TABS = ["story", "timeline", "takes", "film"];

function renderStage(name, fn) {
  try {
    fn();
  } catch (error) {
    console.error(`opsis: ${name} failed:`, error.message, error.stack);
    throw error;
  }
}

function showTab(name) {
  if (!TABS.includes(name)) name = "story";
  const changed = cockpit.tab !== name;
  cockpit.tab = name;
  TABS.forEach((tab) => {
    const section = $(`#tab-${tab}`);
    const on = tab === name;
    section.hidden = !on;
    section.classList.toggle("on", on);
    if (on && changed) {
      section.classList.remove("enter");
      void section.offsetWidth;      // restart the animation
      section.classList.add("enter");
    }
    const button = $(`#c-tabs button[data-tab="${tab}"]`);
    if (button) button.classList.toggle("on", on);
  });
  if (name !== "timeline") closeSheet();
  if (name === "takes") renderTakesTab();
  setHash(`#/p/${cockpit.projectId}/c/${cockpit.partId}/${name}`);
}

function openSheet() {
  $("#c-pane").classList.add("open");
  $("#c-scrim").classList.add("on");
}

/* ------------------------------------------------------------------ story */
function renderStory() {
  const host = $("#c-shots");
  if (!host) return;
  const shots = cockpit.timeline.shots;
  if (!cockpit.storyShot || !shots.some((shot) => shot.i === cockpit.storyShot)) {
    cockpit.storyShot = shots.length ? shots[0].i : 1;
  }

  const rail = $("#c-rail");
  if (rail) {
    rail.innerHTML = shots.map((shot) => {
      const beats = shot.beats || [];
      const secs = beats.reduce((sum, beat) => sum + beat.wanted_secs, 0);
      return `<button class="shot-chip${shot.i === cockpit.storyShot ? " on" : ""}"
        data-shot="${shot.i}" title="${beats.length} beat${beats.length === 1 ? "" : "s"} · ${secs.toFixed(0)} s">
        ${String(shot.i).padStart(2, "0")}
      </button>`;
    }).join("");
    rail.querySelectorAll(".shot-chip").forEach((chip) => {
      chip.onclick = () => {
        cockpit.storyShot = Number(chip.dataset.shot);
        renderStory();
      };
    });
  }

  const shot = shots.find((entry) => entry.i === cockpit.storyShot);
  if (!shot) {
    host.innerHTML = `<p class="sub">This part has no shots yet.</p>`;
    return;
  }
  const beats = shot.beats || [];
  const secs = beats.reduce((sum, beat) => sum + beat.wanted_secs, 0);
  host.innerHTML = `<article class="shot-card enter" data-shot="${shot.i}">
    <header>
      <b>Shot ${String(shot.i).padStart(2, "0")}</b>
      <span class="m">${beats.length} beat${beats.length === 1 ? "" : "s"} · ${escapeHtml(shot.camera || "static")} · ${secs.toFixed(1)} s</span>
      <span class="status"></span>
    </header>
    ${beats.length
      ? beats.map((beat) => `<label class="beat-row"><span class="beat-n">${beat.k + 1}</span>
          <textarea class="beat-input" data-k="${beat.k}" rows="3">${escapeHtml(beat.text || "")}</textarea></label>`).join("")
      : `<p class="sub">No beats yet — write them, or let the Director rewrite this shot.</p>`}
    <div class="row">
      <button class="ghost save-shot">Save beats</button>
      <button class="ghost direct-shot">Director</button>
    </div>
  </article>`;

  host.querySelector(".save-shot").onclick = () => saveShotBeats(host.querySelector(".shot-card"), shot.i);
  host.querySelector(".direct-shot").onclick = () => queueJob("director", [`${String(shot.i).padStart(2, "0")}_all`]);
  $("#s-director").onclick = () => queueJob("director", ["all"]);
}

async function saveShotBeats(card, shot) {
  const status = card.querySelector(".status");
  const beats = [...card.querySelectorAll(".beat-input")]
    .map((el) => el.value.trim()).filter(Boolean);
  if (!beats.length) {
    say(status, "a shot needs at least one beat", "bad");
    return;
  }
  say(status, "saving…");
  try {
    const body = await api(
      `/api/projects/${cockpit.projectId}/parts/${cockpit.partId}/shots/${shot}/beats`,
      { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify(beats) });
    const artifacts = body.artifacts || {};
    const stale = (artifacts.frames || []).length + (artifacts.clips || []).length;
    say(status, `saved${stale ? ` — ${stale} frame(s)/clip(s) now predate it` : ""}`, "ok");
  } catch (err) {
    say(status, err.message, "bad");
  }
}

/* ------------------------------------------------------------------- film */
function renderFilm() {
  const host = $("#c-film");
  if (!host) return;
  const { timeline, projectId, partId } = cockpit;
  const film = timeline.film;
  host.innerHTML = `
    <div class="film-head">
      <button id="f-assemble" class="primary">Assemble the film</button>
      <span id="f-status" class="status"></span>
    </div>
    ${film ? `<video id="f-video" controls preload="metadata"
        src="${mediaUrl(projectId, partId, film.name)}"></video>
      <div class="film-transport">
        <button id="f-play" class="mini">▶ Play the film</button>
        <button id="f-stop" class="mini">⏹ Stop</button>
      </div>
      <p class="sub">${escapeHtml(film.name)} · ${(film.bytes / 1048576).toFixed(1)} MB</p>`
      : `<p class="sub">No film yet. Every beat needs a take before assembling.</p>`}`;
  $("#f-assemble").onclick = () => queueJob("assemble", [partId]);
  // The film is one continuous timeline, so it gets play and stop but no scene
  // stepping: seeking "to the next scene" would need offsets the film does not carry.
  const filmPlay = $("#f-play");
  const filmStop = $("#f-stop");
  if (filmPlay) filmPlay.onclick = () => {
    const video = $("#f-video");
    playVideo(undefined, video);
    filmPlay.textContent = video && !video.paused ? "⏸ Pause" : "▶ Play the film";
  };
  if (filmStop) filmStop.onclick = () => {
    const video = $("#f-video");
    stopVideo(video);
    if (video) video.pause();
    filmPlay.textContent = "▶ Play the film";
  };
}


function renderTimeline() {
  const { timeline } = cockpit;
  const total = timeline.total_secs || 1;
  const ruler = [];
  const step = total > 240 ? 60 : total > 60 ? 30 : 10;
  for (let t = 0; t < total; t += step) {
    ruler.push(`<span style="left:${(t / total) * 100}%">${clock(t)}</span>`);
  }

  let index = 0;
  let elapsed = 0;
  const separators = [];
  const blocks = timeline.shots.map((shot) => {
    const start = elapsed;
    const beats = shot.beats.map((beat) => {
      const width = (beat.wanted_secs / total) * 100;
      elapsed += beat.wanted_secs;
      const cls = ["tl-beat", beat.clip ? "" : "missing"].filter(Boolean).join(" ");
      // A narrow beat cannot carry text, so only wide beats get a label. The
      // tooltip and the line above the player carry the detail either way.
      const label = width >= 7.5 ? `<div class="lbl">${beat.wanted_secs.toFixed(1)}s</div>` : "";
      const title = `shot ${shot.i} beat ${beat.k + 1} · ${beat.wanted_secs.toFixed(1)} s`
        + (beat.clip ? "" : " · no clip");
      const at = index;
      index += 1;
      return `<div class="${cls}" data-beat="${at}" title="${escapeHtml(title)}"
        style="width:${width}%">${label}</div>`;
    }).join("");
    if ((elapsed - start) / total * 100 >= 3.5) {
      separators.push(`<span class="tl-shot-sep" style="left:${(start / total) * 100}%">`
        + `${String(shot.i).padStart(2, "0")}</span>`);
    }
    return beats;
  }).join("");

  $("#c-timeline").innerHTML = `
    <div class="tl-ruler">${ruler.join("")}</div>
    <div class="tl-lane">${blocks}${separators.join("")}</div>`;

  $("#c-timeline").querySelectorAll(".tl-beat").forEach((block) => {
    const at = Number(block.dataset.beat);
    block.onpointerdown = (event) => {
      if (event.button) return;
      cockpit.anchor = at;
      cockpit.selection = new Set([at]);
      dragging = true;
      selectBeat(at);
    };
    block.onpointerenter = () => {
      if (!dragging) return;
      const [from, to] = [Math.min(cockpit.anchor, at), Math.max(cockpit.anchor, at)];
      cockpit.selection = new Set();
      for (let i = from; i <= to; i += 1) cockpit.selection.add(i);
      cockpit.selected = to;
      paintSelection();
    };
  });
  paintSelection();
}

function renderActions() {
  const actions = $("#c-actions");
  actions.innerHTML = `
    <label class="kind">Regenerate
      <select id="j-kind" aria-label="what to regenerate">
        <option value="motion">motion</option>
        <option value="keyframes">keyframes</option>
        <option value="voice">voice</option>
      </select>
    </label>
    <button id="j-run" class="primary">Regenerate</button>
    <span id="j-note" class="status"></span>`;
  $("#j-run").onclick = () => queueJob($("#j-kind").value);
  paintSelection();
}

function paintSelection() {
  const count = cockpit.selection.size;
  const run = $("#j-run");
  if (run) {
    run.disabled = count === 0;
    run.textContent = count ? `Regenerate ${count} beat${count === 1 ? "" : "s"}` : "Regenerate";
  }
  const note = $("#j-note");
  if (note) note.textContent = count ? "" : "click a beat, or drag across a range";
  const details = $("#c-details");
  if (details) details.disabled = cockpit.selected < 0;
  document.querySelectorAll(".tl-beat").forEach((block) => {
    block.classList.toggle("sel", cockpit.selection.has(Number(block.dataset.beat)));
  });
}

function selectBeat(index) {
  const entry = cockpit.flat[index];
  if (!entry) return;
  cockpit.selected = index;
  paintSelection();

  const video = $("#c-video");
  const empty = $("#c-empty");
  if (entry.beat.clip) {
    video.src = mediaUrl(cockpit.projectId, cockpit.partId, `motion/${entry.beat.clip}`);
    video.hidden = false;
    empty.hidden = true;
  } else {
    video.removeAttribute("src");
    video.load();
    video.hidden = true;
    empty.textContent = `No clip for shot ${String(entry.shot.i).padStart(2, "0")}, `
      + `beat ${entry.beat.k + 1} yet. Render it below.`;
    empty.hidden = false;
  }

  const id = $("#c-beat-id");
  if (id) id.textContent = `Shot ${String(entry.shot.i).padStart(2, "0")} · beat ${entry.beat.k + 1}`;
  updateTransport();
  const line = $("#c-beat-line");
  if (line) line.textContent = handlingLine(entry.beat);
  const details = $("#c-details");
  if (details) {
    const takes = (entry.beat.takes || []).length;
    details.textContent = takes ? `takes · ${takes}` : "details";
  }
  renderBeatPane();
}

function renderBeatPane() {
  const entry = cockpit.flat[cockpit.selected];
  if (!entry) return;

  const target = targetOf(entry);
  const job = latestJobFor(target);
  const findings = (cockpit.continuity.by_beat || {})[target] || [];
  $("#c-pane-title").textContent =
    `Shot ${String(entry.shot.i).padStart(2, "0")} · beat ${entry.beat.k + 1}`;
  $("#c-pane-body").innerHTML = `
    ${takesLine(entry)}
    <p class="pane-line">${escapeHtml(handlingLine(entry.beat))}</p>
    <div class="kv">camera<b>${escapeHtml(entry.shot.camera || "static")}</b></div>
    ${entry.beat.has_keyframe ? "" : `<div class="kv">keyframe<b class="warn">missing</b></div>`}
    ${job ? `<div class="kv">last job<b class="job-${job.state}">${job.kind} · ${job.state}</b></div>` : ""}
    <div class="beat-text">${escapeHtml(entry.beat.text || entry.shot.narration || "")}</div>
    ${findings.length ? `<div class="cont-block"><div class="cont-head">Continuity</div>
      ${findings.map((finding) => findingHtml(finding)).join("")}</div>` : ""}`;

  const open = $("#c-pane-body .takes-open");
  if (open) {
    open.onclick = () => {
      cockpit.takesShot = entry.shot.i;
      showTab("takes");
      const row = document.querySelector(`#k-beats .take-row[data-beat="${entry.beat.k}"]`);
      if (row) row.scrollIntoView({ block: "start" });
    };
  }
  wireFindingLinks($("#c-pane-body"));
}

/* Picking a take lives in the Takes tab. The sheet used to repeat the whole grid, so the
   same decision had two homes and the smaller one was always out of date. */
function takesLine(entry) {
  const takes = entry.beat.takes || [];
  if (!takes.length) {
    return `<p class="pane-line">No takes rendered yet.</p>`;
  }
  const current = entry.beat.current_take || 0;
  return `<p class="pane-line takes-line">${takes.length} take${takes.length === 1 ? "" : "s"}
    · using take ${current}
    <button class="mini takes-open">open takes</button></p>`;
}

/* ----------------------------------------------------------- continuity */
function sourceLabel(fact) {
  const p = (fact && fact.provenance) || {};
  // Provenance comes from a model's reply, so it is text, never markup.
  return escapeHtml(`${p.chapter || "?"} s${String(p.shot || 0).padStart(2, "0")} b${p.beat || 0}`);
}

function findingHtml(finding, withTarget) {
  const fact = finding.fact || {};
  const provenance = fact.provenance || {};
  const label = sourceLabel(fact);
  const why = fact.statement ? `<b>${escapeHtml(fact.statement)}</b>` : "";
  const cross = provenance.part === cockpit.partId
    ? `<a href="#" data-src="${escapeHtml(`${String(provenance.shot || 0).padStart(2, "0")}_${provenance.beat || 0}`)}">${label}</a>`
    : `<span class="xref">${label}</span>`;
  const target = withTarget
    ? ` data-target="${escapeHtml(finding.target || "")}" class="finding ${escapeHtml(finding.severity)} clickable"`
    : ` class="finding ${escapeHtml(finding.severity)}"`;
  return `<div${target}>
    <div class="fhead"><span class="sev">${escapeHtml(finding.severity)}</span>
      <span class="expl">${escapeHtml(finding.explanation || "")}</span></div>
    <div class="fsrc">conflicts with ${why} ${cross}</div>
    ${finding.span ? `<div class="fspan">“${escapeHtml(finding.span)}”</div>` : ""}
  </div>`;
}

function wireFindingLinks(root) {
  if (!root) return;
  root.querySelectorAll("a[data-src]").forEach((link) => {
    link.onclick = (event) => {
      event.preventDefault();
      event.stopPropagation();
      selectTarget(link.dataset.src);
    };
  });
  root.querySelectorAll(".finding.clickable[data-target]").forEach((row) => {
    row.onclick = () => selectTarget(row.dataset.target);
  });
}

function selectTarget(target) {
  const index = cockpit.flat.findIndex((entry) => targetOf(entry) === target);
  if (index < 0) return;
  cockpit.anchor = index;
  cockpit.selection = new Set([index]);
  selectBeat(index);
}

function paintContinuity() {
  // Continuity is advice about the words, not a state of the render, so it does
  // not paint the timeline. One count on the Story button, and the findings for
  // the selected beat in the details sheet.
  const findings = (cockpit.continuity.findings || []).length;
  const button = $("#s-continuity");
  if (button) button.textContent = findings ? `Continuity · ${findings}` : "Continuity";
}

function paintFindingsStrip() {
  const strip = $("#c-continuity");
  if (!strip) return;
  const data = cockpit.continuity || {};
  const findings = data.findings || [];
  const checked = data.checked || 0;
  const errors = data.errors || 0;
  const head = !checked
    ? "Continuity"
    : findings.length
      ? `Continuity · ${findings.length} across ${checked} checked`
      : `Continuity · ${checked} checked, nothing contradicts`;
  const body = !checked
    ? `<p class="empty">Nothing checked yet. A check reads every beat and reports where
        two of them contradict each other; it never blocks a render.</p>`
    : findings.length
      ? findings.map((finding) => findingHtml(finding, true)).join("")
      : `<p class="empty">Nothing contradicts yet.</p>`;
  strip.innerHTML = `<div class="pane-head"><span>${escapeHtml(head)}</span>
      <button class="mini" id="cont-run">${checked ? "Re-check" : "Check continuity"}</button>
      <button class="chev" data-close="cont" title="close (Esc)">✕</button></div>
    <div class="pane-body">${body}
      ${errors ? `<p class="empty">${errors} beat(s) could not be judged.</p>` : ""}
    </div>`;
  $("#cont-run").onclick = async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    button.textContent = "Queueing…";
    await queueJob("continuity", ["all"], { force: true });
    button.textContent = "Queued";
  };
  wireSheet(strip, "cont");
  wireFindingLinks(strip);
}

function wireSheet(sheet, which) {
  const close = sheet.querySelector("[data-close]");
  if (close) close.onclick = () => closeSheet(which);
}

function openContinuity() {
  $("#c-continuity").classList.add("open");
  $("#s-scrim").classList.add("on");
}

function closeSheet(which) {
  if (!which || which === "beat") {
    $("#c-pane").classList.remove("open");
    $("#c-scrim").classList.remove("on");
  }
  if (!which || which === "cont") {
    $("#c-continuity").classList.remove("open");
    $("#s-scrim").classList.remove("on");
  }
}

async function refreshContinuity() {
  const before = JSON.stringify(cockpit.continuity);
  try {
    const data = await api(`/api/projects/${cockpit.projectId}/parts/${cockpit.partId}/continuity`);
    cockpit.continuity = data;
  } catch (err) {
    cockpit.continuity = { findings: [], by_beat: {}, checked: 0 };
  }
  paintContinuity();
  paintFindingsStrip();
  if (JSON.stringify(cockpit.continuity) !== before) renderBeatPane();
}

/* ------------------------------------------------------------------ takes */
/* Every take of the selected shot, as tiles. The review screen stays available on its own
   URL for a wall of the whole part; this tab is for deciding, so it stays on one shot. */
function renderTakesTab() {
  const host = $("#k-beats");
  if (!host || !cockpit.timeline) return;
  const shots = cockpit.timeline.shots || [];
  if (!cockpit.takesShot || !shots.some((shot) => shot.i === cockpit.takesShot)) {
    cockpit.takesShot = cockpit.storyShot || (shots.length ? shots[0].i : 1);
  }

  const rail = $("#k-rail");
  if (rail) {
    rail.innerHTML = shots.map((shot) => {
      const count = (shot.beats || []).reduce((sum, beat) => sum + (beat.takes || []).length, 0);
      const cls = shot.i === cockpit.takesShot ? " on" : "";
      return `<button class="shot-chip${cls}" data-shot="${shot.i}"
        title="${count} take${count === 1 ? "" : "s"}">${String(shot.i).padStart(2, "0")}</button>`;
    }).join("");
    rail.querySelectorAll(".shot-chip").forEach((chip) => {
      chip.onclick = () => {
        cockpit.takesShot = Number(chip.dataset.shot);
        renderTakesTab();
      };
    });
  }

  const shot = shots.find((entry) => entry.i === cockpit.takesShot);
  const beats = (shot && shot.beats) || [];
  const total = beats.reduce((sum, beat) => sum + (beat.takes || []).length, 0);
  const summary = $("#k-summary");
  if (summary) {
    summary.textContent = shot
      ? `Shot ${String(shot.i).padStart(2, "0")} · ${beats.length} beat`
        + `${beats.length === 1 ? "" : "s"} · ${total} take${total === 1 ? "" : "s"}`
      : "This part has no shots yet.";
  }
  if (!shot) { host.innerHTML = ""; return; }

  host.innerHTML = beats.map((beat) => {
    const takes = beat.takes || [];
    const current = beat.current_take || 0;
    const tiles = takes.length
      ? takes.map((take) => {
        const url = mediaUrl(cockpit.projectId, cockpit.partId, `motion/${take.file}`);
        const secs = take.secs !== null && take.secs !== undefined
          ? `${Number(take.secs).toFixed(1)} s` : "—";
        const on = take.index === current;
        return `<figure class="take-tile${on ? " on" : ""}${take.exists ? "" : " gone"}"
            data-beat="${beat.k}" data-index="${take.index}"
            title="${escapeHtml(on ? "current take" : "make this the current take")}">
          <video data-src="${url}#t=0.4" preload="none" muted playsinline
            data-beat="${beat.k}" data-index="${take.index}"></video>
          <figcaption><span>take ${take.index}${on ? " · current" : ""}</span><b>${secs}</b></figcaption>
        </figure>`;
      }).join("")
      : `<p class="empty">No take rendered for this beat${beat.clip
        ? " - the clip below is the only file" : ""}.</p>`;
    return `<article class="take-row" data-beat="${beat.k}">
      <header>
        <b>Beat ${beat.k}</b>
        <span class="sub">${Number(beat.wanted_secs).toFixed(1)} s wanted${
          beat.clip ? ` · ${escapeHtml(beat.clip)}` : " · no clip yet"}</span>
      </header>
      <div class="take-tiles">${tiles}</div>
    </article>`;
  }).join("");

  host.querySelectorAll(".take-tile").forEach((tile) => {
    tile.onclick = async () => {
      const status = $("#k-status");
      if (status) { status.textContent = "switching…"; status.className = "status"; }
      try {
        await switchTake(shot.i, Number(tile.dataset.beat), Number(tile.dataset.index));
        if (status) {
          status.textContent = `beat ${tile.dataset.beat} now uses take ${tile.dataset.index}`;
          status.className = "status ok";
        }
        renderTakesTab();
      } catch (error) {
        if (status) {
          status.textContent = `could not switch: ${error.message}`;
          status.className = "status bad";
        }
      }
    };
  });

  /* Fourteen <video> elements asking for bytes at once saturate the browser's connection
     pool, and the next API call then waits behind them - a deep link to this tab once came
     up blank because of exactly that. Load them a few at a time, and ask for no bytes at
     all until the tile is worth drawing. */
  loadTakeThumbs(host);
}

function loadTakeThumbs(host) {
  const queue = [...host.querySelectorAll("video[data-src]")];
  const take = () => {
    const batch = queue.splice(0, 3);
    batch.forEach((video) => {
      video.preload = "metadata";
      video.src = video.dataset.src;
      delete video.dataset.src;
    });
    if (queue.length) setTimeout(take, 120);
  };
  take();
}

async function switchTake(shot, beat, index) {
  const form = new FormData();
  form.append("shot", shot);
  form.append("beat", beat);
  form.append("index", index);
  const view = await api(
    `/api/projects/${cockpit.projectId}/parts/${cockpit.partId}/takes/current`,
    { method: "POST", body: form });
  const entry = cockpit.flat.find((item) => item.shot.i === shot && item.beat.k === beat);
  if (entry && view) {
    entry.beat.takes = view.takes || entry.beat.takes;
    entry.beat.current_take = view.current_take;
    entry.beat.clip = view.file || entry.beat.clip;
  }
  return view;
}

function paneError(message) {
  const body = $("#c-pane-body");
  if (!body) return;
  const note = document.createElement("p");
  note.className = "empty bad";
  note.textContent = message;
  body.prepend(note);
}

/* jobs: queue a region, show its state on the beats */
function latestJobFor(target) {
  const hits = cockpit.jobs.filter((job) => (job.targets || []).includes(target));
  return hits.length ? hits[hits.length - 1] : null;
}

function jobStates() {
  const states = new Map();
  cockpit.flat.forEach((entry) => {
    const job = latestJobFor(targetOf(entry));
    if (job) states.set(targetOf(entry), job.state);
  });
  return states;
}

function paintJobStates() {
  const states = jobStates();
  document.querySelectorAll(".tl-beat").forEach((block) => {
    const entry = cockpit.flat[Number(block.dataset.beat)];
    if (!entry) return;
    const state = states.get(targetOf(entry));
    ["queued", "running", "done", "failed", "cancelled"]
      .forEach((name) => block.classList.remove(`job-${name}`));
    if (state) block.classList.add(`job-${state}`);
  });
}

async function refreshJobs() {
  cockpit.jobs = await api(`/api/projects/${cockpit.projectId}/jobs`);
  paintJobStates();
  paintJobStrip();
}

function paintJobStrip() {
  const strip = $("#c-jobs");
  if (!strip) return;
  const jobs = cockpit.jobs || [];
  const active = jobs.filter((job) => job.state === "queued" || job.state === "running");
  const latest = jobs.length ? jobs[jobs.length - 1] : null;
  const beats = (cockpit.timeline.shots || []).flatMap((shot) => shot.beats);
  const missing = beats.filter((beat) => !beat.clip).length;
  const coverage = missing
    ? `<span class="warn">${missing} of ${beats.length} beats have no clip</span>`
    : `<span class="ok">every beat has a clip</span>`;
  let line = `<span class="dot"></span>no jobs run yet`;
  if (active.length) {
    const job = active[active.length - 1];
    const count = (job.targets || []).length;
    line = `<span class="dot job-${job.state}"></span>${escapeHtml(job.kind)} · `
      + `${count} beat${count === 1 ? "" : "s"} · ${job.state}`;
  } else if (latest) {
    const count = (latest.targets || []).length;
    line = `<span class="dot job-${latest.state}"></span>last: ${escapeHtml(latest.kind)} · `
      + `${count} beat${count === 1 ? "" : "s"} · ${latest.state} `
      + `${escapeHtml(ago(latest.ended || latest.finished || latest.started || latest.created))}`;
    if (latest.detail) strip.title = latest.detail;
  }
  strip.innerHTML = `<span class="job-now">${line}</span><span class="coverage">${coverage}</span>`;
}

async function queueJob(kind, targets, params) {
  const list = targets || Array.from(cockpit.selection)
    .map((index) => targetOf(cockpit.flat[index]));
  const form = new FormData();
  form.append("kind", kind);
  form.append("targets", list.join(","));
  if (params) form.append("params", JSON.stringify(params));
  try {
    await api(`/api/projects/${cockpit.projectId}/parts/${cockpit.partId}/jobs`,
      { method: "POST", body: form });
    await refreshJobs();
  } catch (err) {
    const note = !$("#tab-timeline").hidden ? $("#j-note") : $("#s-status");
    if (note) say(note, `Could not queue that job: ${err.message}`, "bad");
    else console.error("opsis: queue failed:", err.message);
  }
}

function startPolling() {
  if (cockpit.timer) clearInterval(cockpit.timer);
  cockpit.timer = setInterval(async () => {
    if (document.hidden) return;          // a hidden window asks for nothing
    if ($("#cockpit").hidden) { clearInterval(cockpit.timer); cockpit.timer = null; return; }
    const active = cockpit.jobs.some((job) => job.state === "queued" || job.state === "running");
    await refreshContinuity();
    if (active) await refreshJobs();
  }, 3000);
}

function stepBeat(delta) {
  if (!cockpit.flat.length) return;
  const next = Math.max(0, Math.min(cockpit.flat.length - 1, cockpit.selected + delta));
  cockpit.anchor = next;
  cockpit.selection = new Set([next]);
  selectBeat(next);
}

/* ------------------------------------------------------------- transport */
/* A scene is a shot. Stepping beats is for fixing one beat; moving scene to scene is
   for watching the film, so these also start playback when there is something to play. */

function sceneList() {
  const seen = new Map();
  cockpit.flat.forEach((entry, index) => {
    if (!seen.has(entry.shot.i)) seen.set(entry.shot.i, index);
  });
  return [...seen.entries()].map(([shot, index]) => ({ shot, index }));
}

function currentScene() {
  const entry = cockpit.flat[cockpit.selected];
  if (!entry) return -1;
  return sceneList().findIndex((scene) => scene.shot === entry.shot.i);
}

function gotoScene(delta, { autoplay = true } = {}) {
  const scenes = sceneList();
  const here = currentScene();
  if (here < 0) return;
  const target = here + delta;
  if (target < 0 || target >= scenes.length) return;
  const index = scenes[target].index;
  cockpit.anchor = index;
  cockpit.selection = new Set([index]);
  selectBeat(index);
  updateTransport();
  if (autoplay) playVideo(true);
}

function playVideo(force, element) {
  const video = element || $("#c-video");
  if (!video || video.hidden || !video.getAttribute("src")) return false;
  const shouldPlay = force === undefined ? video.paused : Boolean(force);
  if (!shouldPlay) { video.pause(); updateTransport(); return true; }
  const started = video.play();
  if (started && started.catch) started.catch(() => { /* autoplay policy: the play button is the fallback */ });
  updateTransport();
  return true;
}

function stopVideo(element) {
  const video = element || $("#c-video");
  if (!video) return;
  video.pause();
  try { video.currentTime = 0; } catch { /* metadata not loaded yet */ }
  updateTransport();
}

function updateTransport() {
  const video = $("#c-video");
  const play = $("#t-play");
  const scenes = sceneList();
  const here = currentScene();
  if (play) play.textContent = video && !video.paused ? "⏸ Pause" : "▶ Play";
  const prev = $("#t-prev");
  const next = $("#t-next");
  if (prev) prev.disabled = here <= 0;
  if (next) next.disabled = here < 0 || here >= scenes.length - 1;
  const stop = $("#t-stop");
  if (stop) stop.disabled = !video || video.hidden || !video.getAttribute("src");
}

function wireTransport() {
  const prev = $("#t-prev");
  const play = $("#t-play");
  const stop = $("#t-stop");
  const next = $("#t-next");
  if (!prev || !play || !stop || !next) return;
  prev.onclick = () => gotoScene(-1);
  next.onclick = () => gotoScene(1);
  play.onclick = () => playVideo();
  stop.onclick = () => stopVideo();
  const video = $("#c-video");
  if (video && !video.dataset.wired) {
    video.dataset.wired = "1";
    video.addEventListener("play", updateTransport);
    video.addEventListener("pause", updateTransport);
    video.addEventListener("ended", updateTransport);
    video.addEventListener("loadedmetadata", updateTransport);
  }
  updateTransport();
}

/* ------------------------------------------------------------------ route */
/* #/  |  #/p/<project>  |  #/p/<project>/c/<part>/<tab> — a refresh lands where you were. */
function setHash(hash) {
  if (location.hash !== hash) history.replaceState(null, "", hash);
}

function route() {
  const path = location.hash.replace(/^#/, "");
  const board = path.match(/^\/b\/([^/]+)$/);
  if (board) {
    show("#board");
    if (window.OpsisBoard) {
      window.OpsisBoard.wire();
      if (!rail.films.length) loadProjects().catch(() => {});
      window.OpsisBoard.open(board[1])
        .catch((error) => console.error("opsis: board failed:", error));
    }
    return;
  }
  const match = path.match(/^\/p\/([^/]+)(?:\/c\/([^/]+)(?:\/([a-z]+))?)?$/);
  window.__opsis_route = path;
  if (!match) { show("#launcher"); loadProjects(); return; }
  window.__opsis_match = match.slice(1);
  if (match[2]) {
    openCockpit(match[1], match[2], match[3]).catch((error) => {
      window.__opsis_error = String(error && error.message || error);
      console.error("opsis: cockpit failed:", error && error.message, error && error.stack);
      // Say it on the screen: a failed fetch must never leave the old layout standing.
      show("#cockpit");
      $("#c-tabs").hidden = true;
      TABS.forEach((tab) => { $(`#tab-${tab}`).hidden = true; });
      $("#c-title").textContent = "Could not open this part";
      const meta = $("#c-meta");
      meta.textContent = window.__opsis_error;
      meta.className = "sub bad";
    });
  } else {
    openProject(match[1]).catch((error) => console.error("opsis: project failed:", error));
  }
}

/* ------------------------------------------------------------------ wire */
function setRailHidden(hidden) {
  $("#shell").classList.toggle("rail-hidden", hidden);
  $("#rail-show").hidden = !hidden;
  try { localStorage.setItem("opsis.rail", hidden ? "hidden" : "shown"); } catch (e) { /* private mode */ }
}

function wireRailToggle() {
  const stored = (() => {
    try { return localStorage.getItem("opsis.rail"); } catch (e) { return null; }
  })();
  setRailHidden(stored === "hidden");
  $("#rail-toggle").onclick = () => setRailHidden(true);
  $("#rail-show").onclick = () => setRailHidden(false);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "[" || event.ctrlKey || event.metaKey) return;
    const target = event.target;
    if (target instanceof Element && target.closest("input, textarea, select")) return;
    const hidden = $("#shell").classList.contains("rail-hidden");
    setRailHidden(!hidden);
    event.preventDefault();
  });
}

function wire() {
  wireRailToggle();
  $("#rail-tabs").querySelectorAll("button").forEach((button) => {
    button.onclick = () => { rail.tab = button.dataset.rail; renderRail(); };
  });
  $("#rail-new").onclick = () => { setHash("#/"); show("#launcher"); loadProjects(); };
  const boardButton = $("#d-board");
  if (boardButton) {
    boardButton.onclick = () => {
      if (!current) return;
      rail.tab = "parts";
      renderRail();
      location.hash = `#/b/${current.id}`;
    };
  }
  $("#engine-pill").onclick = openEngineSheet;  $("#e-scrim").onclick = closeEngineSheet;
  $("#create").onclick = createProject;
  $("#replan").onclick = replan;
  $("#attach").onclick = attachWorkspace;
  $("#look-save").onclick = saveLook;
  $("#back").onclick = () => { setHash("#/"); show("#launcher"); loadProjects(); };
  $("#c-back").onclick = () => {
    if (!$("#board").hidden && current) {
      setHash(`#/p/${current.id}`);
      openProject(current.id);
      return;
    }
    setHash(`#/p/${cockpit.projectId || current.id}`);
    openProject(cockpit.projectId || current.id);
  };

  $("#c-collapse").onclick = () => closeSheet("beat");
  $("#c-scrim").onclick = () => closeSheet("beat");
  $("#c-details").onclick = () => openSheet();
  window.addEventListener("pointerup", () => {
    if (!dragging) return;
    dragging = false;
    selectBeat(cockpit.selected);
  });
  window.addEventListener("pointercancel", () => { dragging = false; });
  $("#s-continuity").onclick = () => openContinuity();
  $("#s-scrim").onclick = () => closeSheet("cont");

  $("#c-tabs").querySelectorAll("button").forEach((button) => {
    button.onclick = () => showTab(button.dataset.tab);
  });
  wireTransport();

  document.addEventListener("keydown", (event) => {
    if ($("#cockpit").hidden) return;
    const target = event.target;
    if (target instanceof Element && target.closest("input, textarea, select")) return;
    if (event.key === "ArrowRight" || event.key === ".") { stepBeat(1); event.preventDefault(); }
    if (event.key === "ArrowLeft" || event.key === ",") { stepBeat(-1); event.preventDefault(); }
    if (event.key === "n" || event.key === "N") { gotoScene(1); event.preventDefault(); }
    if (event.key === "b" || event.key === "B") { gotoScene(-1); event.preventDefault(); }
    if (event.key === "s" || event.key === "S") { stopVideo(); event.preventDefault(); }
    if (event.key === " ") {
      playVideo();
      event.preventDefault();
    }
    if (event.key === "Escape") { closeSheet(); closeEngineSheet(); }
  });

  const drop = $("#drop");
  const fileInput = $("#file");
  fileInput.onchange = () => {
    const file = fileInput.files[0];
    if (!file) return;
    $("#dropLabel").textContent = file.name;
    if (!$("#title").value) $("#title").value = file.name.replace(/\.[^.]+$/, "");
  };
  ["dragenter", "dragover"].forEach((evt) => drop.addEventListener(evt, (e) => {
    e.preventDefault(); drop.classList.add("hot");
  }));
  ["dragleave", "drop"].forEach((evt) => drop.addEventListener(evt, (e) => {
    e.preventDefault(); drop.classList.remove("hot");
  }));
  drop.addEventListener("drop", (e) => {
    if (e.dataTransfer.files.length) {
      fileInput.files = e.dataTransfer.files;
      fileInput.onchange();
    }
  });
}

/* -------------------------------------------------------------- boot */
/* Opening web/index.html straight from disk is a page with no server behind it: every
   fetch fails, so no book, no clips, nothing plays. Say that instead of showing an app
   that looks broken. */
const LIVE_URL = "http://127.0.0.1:8792/";

function bootNote(title, detail, href) {
  const box = document.createElement("div");
  box.className = "boot-note";
  box.innerHTML = `<div class="boot-card"><h2>${escapeHtml(title)}</h2>
    <p>${escapeHtml(detail)}</p>
    ${href ? `<p><a href="${href}">${href}</a></p>` : ""}</div>`;
  document.body.prepend(box);
  document.body.classList.add("has-boot-note");
}

if (location.protocol === "file:") {
  bootNote("This is the source file, not the app",
    "Opsis is served by its Python process - the page on disk has no API, so nothing "
    + "loads and no clip can play. Open the address below. The server runs as a "
    + "scheduled task called OpsisServer; if that address is not answering, run "
    + "scripts\\install_server_task.ps1.", LIVE_URL);
} else {
  wire();
  loadHealth();
  setInterval(() => { if (!document.hidden) pollEngine(); }, 5000);
  document.addEventListener("visibilitychange", () => {
    document.documentElement.classList.toggle("doc-hidden", document.hidden);
    if (!document.hidden) pollEngine();
  });
  window.addEventListener("hashchange", route);
  // A rejected promise used to leave the screen blank with no clue; say it out loud.
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason || {};
    console.error("opsis:", reason.message || reason);
    const status = document.querySelector("#c-meta, #status");
    if (status) status.textContent = `failed: ${reason.message || reason}`;
  });
  route();
}
