/* Opsis launcher + project detail. No framework, no build step. */
const $ = (sel) => document.querySelector(sel);

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = response.statusText;
    try { const body = await response.json(); detail = body.detail || detail; } catch (e) { /* no body */ }
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

function say(el, text, kind) {
  el.textContent = text;
  el.className = "status" + (kind ? " " + kind : "");
}

/* ---------------------------------------------------------------- health */
async function loadHealth() {
  const strip = $("#health");
  try {
    const h = await api("/api/health");
    const missing = Object.entries(h.paths).filter(([, v]) => !v.ok).map(([k]) => k);
    const pills = [
      `<span class="pill">ocr: ${h.ocr}</span>`,
      `<span class="pill">parts: ${h.part_size}</span>`,
      missing.length
        ? `<span class="pill bad">not installed: ${missing.join(", ")}</span>`
        : `<span class="pill">paths ok</span>`,
    ];
    strip.innerHTML = pills.join("");
    if (!$("#part-size").value || $("#part-size").value === "13") {
      $("#part-size").value = h.part_size;
    }
  } catch (err) {
    strip.innerHTML = `<span class="pill bad">server unreachable: ${err.message}</span>`;
  }
}

/* -------------------------------------------------------------- projects */
function projectRow(p) {
  const row = document.createElement("div");
  row.className = "project";
  row.innerHTML = `
    <div class="t">${p.title}${p.author ? ` <span class="m">· ${p.author}</span>` : ""}</div>
    <div class="m">${p.chapter_count} chapter${p.chapter_count === 1 ? "" : "s"} ·
      ${p.paragraph_count} paragraphs · ${p.parts.length} part${p.parts.length === 1 ? "" : "s"} ·
      ${p.part_size}/part</div>`;
  row.onclick = () => openProject(p.id);
  return row;
}

async function loadProjects() {
  const box = $("#projects");
  try {
    const projects = await api("/api/projects");
    box.innerHTML = "";
    if (!projects.length) {
      box.innerHTML = `<p class="empty">Nothing yet. Make one on the left.</p>`;
      return;
    }
    projects.forEach((p) => box.appendChild(projectRow(p)));
  } catch (err) {
    box.innerHTML = `<p class="empty">Could not list projects: ${err.message}</p>`;
  }
}

/* ---------------------------------------------------------------- create */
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
    $("#title").value = ""; $("#author").value = ""; $("#text").value = ""; $("#url").value = "";
    $("#file").value = ""; $("#dropLabel").textContent = "Drop a book here, or click to choose";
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

async function openProject(id) {
  const p = await api(`/api/projects/${id}`);
  current = p;
  $("#launcher").hidden = true;
  $("#detail").hidden = false;
  $("#d-title").textContent = p.title;
  $("#d-meta").textContent = [
    p.author,
    `${p.chapter_count} chapters`,
    `${p.paragraph_count} paragraphs`,
    p.source && p.source.kind ? `source: ${p.source.kind}` : null,
    p.ocr_used === undefined ? null : null,
  ].filter(Boolean).join(" · ");
  $("#d-part-size").value = p.part_size;
  renderChapters(p);
}

function renderChapters(p) {
  const table = $("#d-chapters");
  const byChapter = new Map();
  p.parts.forEach((part) => {
    if (!byChapter.has(part.chapter)) byChapter.set(part.chapter, []);
    byChapter.get(part.chapter).push(part);
  });
  const rows = p.chapters.map((chapter) => {
    const parts = byChapter.get(chapter.id) || [];
    const labels = parts.map((part) => part.label).join(", ");
    return `<tr>
      <td class="num">${chapter.id}</td>
      <td>${chapter.title || chapter.id}</td>
      <td class="num">${chapter.paragraphs}</td>
      <td>${labels || "–"}</td>
    </tr>`;
  }).join("");
  table.innerHTML = `<tr><th>id</th><th>chapter</th><th>¶</th><th>parts</th></tr>${rows}`;
}

async function replan() {
  if (!current) return;
  const status = $("#d-status");
  const form = new FormData();
  form.append("part_size", $("#d-part-size").value);
  say(status, "Re-planning…");
  try {
    current = await api(`/api/projects/${current.id}/parts`, { method: "POST", body: form });
    say(status, `${current.parts.length} parts.`, "ok");
    renderChapters(current);
    await loadProjects();
  } catch (err) {
    say(status, err.message, "bad");
  }
}

/* ------------------------------------------------------------------ wire */
function wire() {
  $("#create").onclick = createProject;
  $("#replan").onclick = replan;
  $("#back").onclick = () => {
    $("#detail").hidden = true;
    $("#launcher").hidden = false;
    loadProjects();
  };

  const drop = $("#drop");
  const fileInput = $("#file");
  fileInput.onchange = () => {
    const file = fileInput.files[0];
    if (file) {
      $("#dropLabel").textContent = file.name;
      if (!$("#title").value) $("#title").value = file.name.replace(/\.[^.]+$/, "");
    }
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
loadProjects();
