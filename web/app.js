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
  return String(text).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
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
  if (body.state === "error") return (body.error && body.error.detail || "a render failed").slice(0, 90);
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
  if (!sheet) return;
  const models = Object.entries(body.models || {}).map(([name, model]) =>
    `<div class="kv"><span>${name}</span><b class="${model.up ? "ok" : ""}">` +
    `${model.up ? "loaded" : "unloaded"}</b><span class="dim">:${model.port}</span></div>`).join("");
  const worker = body.worker || {};
  const job = body.job;
  const error = body.error;
  sheet.innerHTML = `
    <div class="pane-head"><span>Engine · ${ENGINE_LABEL[body.state] || body.state}</span>
      <button class="chev" id="e-close">✕</button></div>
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
      <p class="sub" style="padding:8px 10px 0">Checked ${escapeHtml(body.checked_at || "")}</p>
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
    box.innerHTML = `<p class="empty">Could not list projects: ${err.message}</p>`;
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
  ["#launcher", "#detail", "#cockpit"].forEach((sel) => { $(sel).hidden = sel !== view; });
}

async function openProject(id) {
  const p = await api(`/api/projects/${id}`);
  current = p;
  show("#detail");
  setHash(`#/p/${id}`);
  $("#d-title").textContent = p.title;
  $("#d-meta").textContent = [p.author,
    `${p.chapter_count} chapters`, `${p.paragraph_count} paragraphs`,
    p.source && p.source.kind ? `source: ${p.source.kind}` : null].filter(Boolean).join(" · ");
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
    `<option value="${part.id}">${part.chapter} ${part.label}</option>`).join("");

  renderChapters(p);
}

function renderChapters(p) {
  const byChapter = new Map();
  p.parts.forEach((part) => {
    if (!byChapter.has(part.chapter)) byChapter.set(part.chapter, []);
    byChapter.get(part.chapter).push(part);
  });
  const rows = p.chapters.map((chapter) => {
    const parts = byChapter.get(chapter.id) || [];
    const cells = parts.map((part) => {
      const attached = Boolean((p.workspaces || {})[part.id]);
      const action = attached
        ? `<button data-open="${part.id}">open</button>`
        : `<button data-pick="${part.id}">attach</button>`;
      return `<div class="part">${part.label} · ${part.count}¶ ${action}</div>`;
    }).join("");
    return `<tr>
      <td class="num">${chapter.id}</td>
      <td>${escapeHtml(chapter.title || chapter.id)}</td>
      <td class="num">${chapter.paragraphs}</td>
      <td>${cells || "–"}</td>
    </tr>`;
  }).join("");
  $("#d-chapters").innerHTML =
    `<tr><th>id</th><th>chapter</th><th>¶</th><th>parts</th></tr>${rows}`;

  $("#d-chapters").querySelectorAll("button[data-open]").forEach((button) => {
    button.onclick = () => openCockpit(current.id, button.dataset.open);
  });
  $("#d-chapters").querySelectorAll("button[data-pick]").forEach((button) => {
    button.onclick = () => {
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
  say(status, "Attaching…");
  try {
    current = await api(`/api/projects/${current.id}/workspaces`, { method: "POST", body: form });
    say(status, "Attached.", "ok");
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
      `<option value="${part.id}">${part.chapter} ${part.label}</option>`).join("");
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

  $("#c-title").textContent = `${current.title} — ${timeline.part.chapter} ${timeline.part.label || ""}`;
  $("#c-meta").textContent = [
    `${timeline.shots.length} shots`,
    `${timeline.beat_count} beats`,
    `${timeline.total_secs.toFixed(1)}s`,
    timeline.missing_clips ? `${timeline.missing_clips} without a clip` : "every beat has a clip",
    timeline.stretched ? `${timeline.stretched} stretched` : null,
    timeline.film ? `film ${Math.round(timeline.film.bytes / 1048576)} MB` : "not assembled yet",
  ].filter(Boolean).join(" · ");

  renderStage("timeline", renderTimeline);
  renderStage("actions", renderActions);
  renderStage("story", renderStory);
  renderStage("film", renderFilm);
  renderStage("tabs", () => showTab(tab || "story"));
  selectBeat(0);
  await refreshJobs();
  await refreshContinuity();
  await refreshWorker();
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
  if (name === "takes") {
    const frame = $("#c-takes");
    const want = `/review?pid=${encodeURIComponent(cockpit.projectId)}`
      + `&part_id=${encodeURIComponent(cockpit.partId)}`;
    if (!frame.src || !frame.src.endsWith(want)) frame.src = want;
  }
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
    ${film ? `<video controls preload="metadata"
        src="${mediaUrl(projectId, partId, film.name)}"></video>
      <p class="sub">${escapeHtml(film.name)} · ${(film.bytes / 1048576).toFixed(1)} MB</p>`
      : `<p class="sub">No film yet. Every beat needs a take before assembling.</p>`}`;
  $("#f-assemble").onclick = () => queueJob("assemble", [partId]);
}


function renderTimeline() {
  const { timeline } = cockpit;
  const total = timeline.total_secs || 1;
  const ruler = [];
  const step = total > 240 ? 60 : total > 60 ? 30 : 10;
  for (let t = 0; t < total; t += step) {
    ruler.push(`<span style="left:${(t / total) * 100}%">`
      + `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}</span>`);
  }

  let index = 0;
  const blocks = timeline.shots.map((shot) => shot.beats.map((beat) => {
    const width = (beat.wanted_secs / total) * 100;
    const cls = ["tl-beat", beat.clip ? "" : "missing"].filter(Boolean).join(" ");
    const label = escapeHtml(`s${String(shot.i).padStart(2, "0")}b${beat.k} ${beat.wanted_secs.toFixed(1)}s`);
    const block = `<div class="${cls}" data-beat="${index}" style="width:${width}%">
      <div class="lbl">${label}</div></div>`;
    index += 1;
    return block;
  }).join("")).join("");

  $("#c-timeline").innerHTML = `
    <div class="tl-ruler">${ruler.join("")}</div>
    <div class="tl-lane">${blocks}</div>`;

  $("#c-timeline").querySelectorAll(".tl-beat").forEach((block) => {
    block.onclick = (event) => clickBeat(Number(block.dataset.beat), event.shiftKey);
  });
}

function renderActions() {
  const actions = $("#c-actions");
  actions.innerHTML = `
    <button id="j-motion" class="primary">Regenerate motion</button>
    <button id="j-keyframes">Keyframes</button>
    <button id="j-voice">Voice</button>
    <button id="j-director">Rewrite beats</button>
    <button id="j-continuity">Check continuity</button>
    <button id="j-assemble">Assemble</button>`;
  $("#j-motion").onclick = () => queueJob("motion");
  $("#j-keyframes").onclick = () => queueJob("keyframes");
  $("#j-voice").onclick = () => queueJob("voice");
  $("#j-director").onclick = () => queueJob("director", selectedShots());
  $("#j-continuity").onclick = () => queueJob("continuity", ["all"], { force: true });
  $("#j-assemble").onclick = () => queueJob("assemble", [cockpit.partId]);
  paintSelection();
}

function selectedShots() {
  const shots = new Set();
  cockpit.selection.forEach((index) => {
    const entry = cockpit.flat[index];
    if (entry) shots.add(String(entry.shot.i));
  });
  return Array.from(shots);
}

function paintSelection() {
  const count = cockpit.selection.size;
  $("#c-actions").querySelectorAll("button").forEach((button) => {
    if (button.id === "j-assemble" || button.id === "j-continuity") return;
    button.disabled = count === 0;
  });
  document.querySelectorAll(".tl-beat").forEach((block) => {
    block.classList.toggle("sel", cockpit.selection.has(Number(block.dataset.beat)));
  });
}

function clickBeat(index, extend) {
  if (extend && cockpit.anchor >= 0) {
    cockpit.selection = new Set();
    const [from, to] = [Math.min(cockpit.anchor, index), Math.max(cockpit.anchor, index)];
    for (let i = from; i <= to; i += 1) cockpit.selection.add(i);
  } else {
    cockpit.anchor = index;
    cockpit.selection = new Set([index]);
  }
  selectBeat(index);
}

function selectBeat(index) {
  const entry = cockpit.flat[index];
  if (!entry) return;
  cockpit.selected = index;
  paintSelection();

  const video = $("#c-video");
  if (entry.beat.clip) {
    video.src = mediaUrl(cockpit.projectId, cockpit.partId, `motion/${entry.beat.clip}`);
  } else {
    video.removeAttribute("src");
    video.load();
  }
  renderBeatPane();
  if (cockpit.tab === "timeline") openSheet();
}

function renderBeatPane() {
  const entry = cockpit.flat[cockpit.selected];
  if (!entry) return;

  const handling = entry.beat.handling;
  const kindClass = handling.kind === "fits" ? "ok" : "warn";
  const target = targetOf(entry);
  const job = latestJobFor(target);
  const findings = (cockpit.continuity.by_beat || {})[target] || [];
  $("#c-pane-title").textContent = `Shot ${entry.shot.i} · beat ${entry.beat.k}`;
  $("#c-pane-body").innerHTML = `
    <div class="takes">${renderTakes(entry)}</div>
    <div class="kv">wanted<b>${entry.beat.wanted_secs.toFixed(2)} s</b></div>
    <div class="kv">clip<b class="${entry.beat.clip ? "" : "warn"}">${entry.beat.clip || "none"}</b></div>
    <div class="kv">clip length<b>${entry.beat.clip_secs !== null ? entry.beat.clip_secs.toFixed(2) + " s" : "—"}</b></div>
    <div class="kv">handling<b class="${kindClass}">${handling.label}</b></div>
    <div class="kv">keyframe<b>${entry.beat.has_keyframe ? "yes" : "missing"}</b></div>
    <div class="kv">camera<b>${escapeHtml(entry.shot.camera)}</b></div>
    ${job ? `<div class="kv">last job<b class="job-${job.state}">${job.kind} · ${job.state}</b></div>` : ""}
    <div class="beat-text">${escapeHtml(entry.beat.text || entry.shot.narration || "")}</div>
    ${findings.length ? `<div class="cont-block"><div class="cont-head">Continuity</div>
      ${findings.map((finding) => findingHtml(finding)).join("")}</div>` : ""}`;

  const grid = $("#c-pane-body .takes");
  if (grid) {
    grid.querySelectorAll(".take").forEach((cell) => {
      cell.onclick = () => pickTake(entry, Number(cell.dataset.index));
    });
  }
  wireFindingLinks($("#c-pane-body"));
}

/* ----------------------------------------------------------- continuity */
function sourceLabel(fact) {
  const p = (fact && fact.provenance) || {};
  return `${p.chapter || "?"} s${String(p.shot || 0).padStart(2, "0")} b${p.beat || 0}`;
}

function findingHtml(finding, withTarget) {
  const fact = finding.fact || {};
  const provenance = fact.provenance || {};
  const label = sourceLabel(fact);
  const why = fact.statement ? `<b>${escapeHtml(fact.statement)}</b>` : "";
  const cross = provenance.part === cockpit.partId
    ? `<a href="#" data-src="${String(provenance.shot || 0).padStart(2, "0")}_${provenance.beat || 0}">${label}</a>`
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
  const byBeat = cockpit.continuity.by_beat || {};
  document.querySelectorAll(".tl-beat").forEach((block) => {
    const entry = cockpit.flat[Number(block.dataset.beat)];
    ["high", "medium", "low"].forEach((name) => block.classList.remove(`cont-${name}`));
    if (!entry) return;
    const items = byBeat[targetOf(entry)] || [];
    if (!items.length) return;
    const worst = items.some((f) => f.severity === "high") ? "high"
      : items.some((f) => f.severity === "medium") ? "medium" : "low";
    block.classList.add(`cont-${worst}`);
  });
}

function paintFindingsStrip() {
  const strip = $("#c-continuity");
  if (!strip) return;
  const data = cockpit.continuity || {};
  const findings = data.findings || [];
  const checked = data.checked || 0;
  const errors = data.errors || 0;
  if (!findings.length && !checked) {
    strip.innerHTML = `<div class="pane-head"><span>Continuity</span>
      <button class="chev" data-close="cont">✕</button></div>
      <div class="pane-body"><p class="empty">Nothing checked yet — press Check continuity on the
      Timeline tab, or let a Director run finish.</p></div>`;
    wireSheet(strip, "cont");
    return;
  }
  const head = findings.length
    ? `Continuity · ${findings.length} finding${findings.length === 1 ? "" : "s"} across ${checked} checked beat${checked === 1 ? "" : "s"}${errors ? ` · ${errors} could not be judged` : ""}`
    : `Continuity · ${checked} beat${checked === 1 ? "" : "s"} checked, nothing contradicts${errors ? ` · ${errors} could not be judged` : ""}`;
  strip.innerHTML = `<div class="pane-head"><span>${escapeHtml(head)}</span>
      <button class="chev" data-close="cont">✕</button></div>
    <div class="pane-body">${findings.map((finding) => findingHtml(finding, true)).join("")}
    </div>`;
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

function renderTakes(entry) {
  const takes = entry.beat.takes || [];
  if (!takes.length) return `<p class="empty">no takes rendered yet</p>`;
  const current = entry.beat.current_take || 0;
  return takes.map((take) => {
    const url = mediaUrl(cockpit.projectId, cockpit.partId, `motion/${take.file}`);
    const secs = take.secs !== null && take.secs !== undefined ? `${Number(take.secs).toFixed(2)} s` : "";
    return `<div class="take${take.index === current ? " on" : ""}${take.exists ? "" : " gone"}"
        data-index="${take.index}">
      <video src="${url}#t=0.3" preload="metadata" muted playsinline></video>
      <div class="meta"><span>take ${take.index}${take.implicit ? " · file" : ""}</span><b>${secs}</b></div>
    </div>`;
  }).join("");
}

async function pickTake(entry, index) {
  const form = new FormData();
  form.append("shot", entry.shot.i);
  form.append("beat", entry.beat.k);
  form.append("index", index);
  try {
    const view = await api(
      `/api/projects/${cockpit.projectId}/parts/${cockpit.partId}/takes/current`,
      { method: "POST", body: form });
    entry.beat.takes = view.takes;
    entry.beat.current_take = view.current;
    const chosen = view.takes[view.current];
    entry.beat.clip = chosen ? chosen.file : null;
    entry.beat.clip_secs = chosen && chosen.secs !== null ? Number(chosen.secs) : entry.beat.clip_secs;
    selectBeat(cockpit.selected);
  } catch (err) {
    window.alert(`Could not switch take: ${err.message}`);
  }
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
  const recent = cockpit.jobs.slice(-6).reverse();
  if (!recent.length) { strip.innerHTML = ""; return; }
  strip.innerHTML = recent.map((job) => `
    <span class="job-chip job-${job.state}" title="${escapeHtml(job.detail || "")}">
      ${job.kind} · ${job.targets.length} beat${job.targets.length === 1 ? "" : "s"} · ${job.state}
    </span>`).join("");
}

async function refreshWorker() {
  const pill = $("#worker-pill");
  if (!pill) return;
  try {
    const status = await api("/api/worker");
    pill.className = "pill" + (status.alive ? " good" : " bad");
    pill.textContent = status.alive ? "worker: running" : "worker: off";
  } catch (err) {
    pill.textContent = "worker: ?";
  }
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
    window.alert(`Could not queue that job: ${err.message}`);
  }
}

function startPolling() {
  if (cockpit.timer) clearInterval(cockpit.timer);
  cockpit.timer = setInterval(async () => {
    if ($("#cockpit").hidden) { clearInterval(cockpit.timer); cockpit.timer = null; return; }
    const active = cockpit.jobs.some((job) => job.state === "queued" || job.state === "running");
    await refreshContinuity();
    if (active) { await refreshJobs(); await refreshWorker(); }
  }, 3000);
}

function stepBeat(delta) {
  if (!cockpit.flat.length) return;
  const next = Math.max(0, Math.min(cockpit.flat.length - 1, cockpit.selected + delta));
  cockpit.anchor = next;
  cockpit.selection = new Set([next]);
  selectBeat(next);
}

/* ------------------------------------------------------------------ route */
/* #/  |  #/p/<project>  |  #/p/<project>/c/<part>/<tab> — a refresh lands where you were. */
function setHash(hash) {
  if (location.hash !== hash) history.replaceState(null, "", hash);
}

function route() {
  const path = location.hash.replace(/^#/, "");
  const match = path.match(/^\/p\/([^/]+)(?:\/c\/([^/]+)(?:\/([a-z]+))?)?$/);
  window.__opsis_route = path;
  if (!match) { show("#launcher"); loadProjects(); return; }
  window.__opsis_match = match.slice(1);
  if (match[2]) {
    openCockpit(match[1], match[2], match[3]).catch((error) => {
      window.__opsis_error = String(error && error.message || error);
      console.error("opsis: cockpit failed:", error && error.message, error && error.stack);
      const meta = document.querySelector("#c-meta");
      if (meta) meta.textContent = `could not open this part: ${error && error.message}`;
    });
  } else {
    openProject(match[1]).catch((error) => console.error("opsis: project failed:", error));
  }
}

/* ------------------------------------------------------------------ wire */
function wire() {
  $("#engine-pill").onclick = openEngineSheet;
  $("#e-scrim").onclick = closeEngineSheet;
  $("#create").onclick = createProject;
  $("#replan").onclick = replan;
  $("#attach").onclick = attachWorkspace;
  $("#look-save").onclick = saveLook;
  $("#back").onclick = () => { setHash("#/"); show("#launcher"); loadProjects(); };
  $("#c-back").onclick = () => {
    setHash(`#/p/${cockpit.projectId || current.id}`);
    openProject(cockpit.projectId || current.id);
  };

  $("#c-collapse").onclick = () => closeSheet("beat");
  $("#c-scrim").onclick = () => closeSheet("beat");
  $("#s-continuity").onclick = () => openContinuity();
  $("#s-scrim").onclick = () => closeSheet("cont");

  $("#c-tabs").querySelectorAll("button").forEach((button) => {
    button.onclick = () => showTab(button.dataset.tab);
  });

  document.addEventListener("keydown", (event) => {
    if ($("#cockpit").hidden) return;
    if (event.target.matches("input, textarea, select")) return;
    if (event.key === "ArrowRight" || event.key === ".") { stepBeat(1); event.preventDefault(); }
    if (event.key === "ArrowLeft" || event.key === ",") { stepBeat(-1); event.preventDefault(); }
    if (event.key === " ") {
      const video = $("#c-video");
      if (video.paused) video.play(); else video.pause();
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

wire();
loadHealth();
setInterval(pollEngine, 5000);
window.addEventListener("hashchange", route);
// A rejected promise used to leave the screen blank with no clue; say it out loud.
window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason || {};
  console.error("opsis:", reason.message || reason);
  const status = document.querySelector("#c-meta, #status");
  if (status) status.textContent = `failed: ${reason.message || reason}`;
});
route();
