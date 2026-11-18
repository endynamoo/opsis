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
async function loadHealth() {
  const strip = $("#health");
  try {
    const h = await api("/api/health");
    const missing = Object.entries(h.paths).filter(([, v]) => !v.ok).map(([k]) => k);
    strip.innerHTML = [
      `<span class="pill">ocr: ${h.ocr}</span>`,
      `<span class="pill">parts: ${h.part_size}</span>`,
      missing.length
        ? `<span class="pill bad">not installed: ${missing.join(", ")}</span>`
        : `<span class="pill">paths ok</span>`,
    ].join("");
    if (!$("#part-size").value || $("#part-size").value === "13") $("#part-size").value = h.part_size;
  } catch (err) {
    strip.innerHTML = `<span class="pill bad">server unreachable: ${err.message}</span>`;
  }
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

async function openCockpit(projectId, partId) {
  const timeline = await api(`/api/projects/${projectId}/parts/${partId}/timeline`);
  if (!current || current.id !== projectId) current = await api(`/api/projects/${projectId}`);
  Object.assign(cockpit, {
    projectId, partId, timeline, flat: flattenBeats(timeline),
    selected: 0, anchor: 0, selection: new Set([0]), jobs: [],
  });
  show("#cockpit");
  setHash(`#/p/${projectId}/c/${partId}`);

  $("#c-title").textContent = `${current.title} — ${timeline.part.chapter} ${timeline.part.label || ""}`;
  $("#c-meta").textContent = [
    `${timeline.shots.length} shots`,
    `${timeline.beat_count} beats`,
    `${timeline.total_secs.toFixed(1)}s`,
    timeline.missing_clips ? `${timeline.missing_clips} without a clip` : "every beat has a clip",
    timeline.stretched ? `${timeline.stretched} stretched` : null,
    timeline.film ? `film ${Math.round(timeline.film.bytes / 1048576)} MB` : "not assembled yet",
  ].filter(Boolean).join(" · ");

  renderTimeline();
  renderActions();
  selectBeat(0);
  await refreshJobs();
  await refreshContinuity();
  await refreshWorker();
  startPolling();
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
    <button id="j-assemble">Assemble</button>
    <a class="review-link"
      href="/review?pid=${encodeURIComponent(cockpit.projectId)}&part_id=${encodeURIComponent(cockpit.partId)}">Review takes</a>
    <span class="pill" id="worker-pill">worker: ?</span>`;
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
    <div class="beat-edit">
      <div class="cont-head">Beats <span class="hint">— write them yourself, no model</span></div>
      ${entry.shot.beats.map((b) => `<textarea class="beat-input" data-k="${b.k}" rows="2">${escapeHtml(b.text || "")}</textarea>`).join("")}
      <div class="row">
        <button id="beats-save" class="ghost">Save beats</button>
        <span id="beats-status" class="status"></span>
      </div>
    </div>
    ${findings.length ? `<div class="cont-block"><div class="cont-head">Continuity</div>
      ${findings.map((finding) => findingHtml(finding)).join("")}</div>` : ""}`;

  const grid = $("#c-pane-body .takes");
  if (grid) {
    grid.querySelectorAll(".take").forEach((cell) => {
      cell.onclick = () => pickTake(entry, Number(cell.dataset.index));
    });
  }
  wireFindingLinks($("#c-pane-body"));
  const save = $("#beats-save");
  if (save) save.onclick = () => saveBeats(entry);
}

async function saveBeats(entry) {
  const status = $("#beats-status");
  const beats = [...document.querySelectorAll(".beat-input")]
    .map((el) => el.value.trim())
    .filter(Boolean);
  if (!beats.length) {
    say(status, "a shot needs at least one beat", "bad");
    return;
  }
  say(status, "saving…");
  try {
    const body = await api(
      `/api/projects/${cockpit.project}/parts/${cockpit.part}/shots/${entry.shot.i}/beats`,
      { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify(beats) }
    );
    const stale = (body.artifacts || {});
    const note = (stale.frames || []).length || (stale.clips || []).length
      ? ` — ${(stale.frames || []).length} keyframe(s) and ${(stale.clips || []).length} clip(s) now predate these beats`
      : "";
    say(status, `saved ${body.beats.length} beat(s)${note}`, "ok");
    await openCockpit(cockpit.project, cockpit.part);
  } catch (err) {
    say(status, err.message, "bad");
  }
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
  if (!findings.length && !checked) { strip.hidden = true; strip.innerHTML = ""; return; }
  strip.hidden = false;
  const head = findings.length
    ? `Continuity · ${findings.length} finding${findings.length === 1 ? "" : "s"} across ${checked} checked beat${checked === 1 ? "" : "s"}${errors ? ` · ${errors} could not be judged` : ""}`
    : `Continuity · ${checked} beat${checked === 1 ? "" : "s"} checked, nothing contradicts${errors ? ` · ${errors} could not be judged` : ""}`;
  strip.innerHTML = `<div class="cont-head">${head}</div>`
    + findings.map((finding) => findingHtml(finding, true)).join("");
  wireFindingLinks(strip);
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
/* #/  |  #/p/<project>  |  #/p/<project>/c/<part> — a refresh lands where you were. */
function setHash(hash) {
  if (location.hash !== hash) history.replaceState(null, "", hash);
}

function route() {
  const path = location.hash.replace(/^#/, "");
  const match = path.match(/^\/p\/([^/]+)(?:\/c\/([^/]+))?$/);
  if (!match) { show("#launcher"); loadProjects(); return; }
  if (match[2]) openCockpit(match[1], match[2]);
  else openProject(match[1]);
}

/* ------------------------------------------------------------------ wire */
function wire() {
  $("#create").onclick = createProject;
  $("#replan").onclick = replan;
  $("#attach").onclick = attachWorkspace;
  $("#look-save").onclick = saveLook;
  $("#back").onclick = () => { setHash("#/"); show("#launcher"); loadProjects(); };
  $("#c-back").onclick = () => {
    setHash(`#/p/${cockpit.projectId || current.id}`);
    openProject(cockpit.projectId || current.id);
  };

  $("#c-collapse").onclick = () => {
    const pane = $("#c-pane");
    pane.classList.toggle("closed");
    $(".cockpit").classList.toggle("pane-closed", pane.classList.contains("closed"));
  };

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
window.addEventListener("hashchange", route);
route();
