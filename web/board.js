/* The board: one film at a time, parts as pages you recognise, and three steps per part.
 *
 * This is the app's simple mode. It is deliberately its own file and its own view: the
 * cockpit still exists behind "fix something", and nothing here writes to it.
 *
 * Every number on a tile comes from /progress, which reads the same timeline the cockpit
 * does. A second count kept here would be a second truth.
 */
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const esc = (text) => String(text == null ? "" : text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  const WINDOW = 12;          // tiles on the board at once
  const state = {
    pid: null, project: null, progress: {}, chapter: null, page: 0,
    part: null, timeline: null, step: "words", beat: 0, busy: false,
  };

  function api(path, options) {
    return fetch(path, options).then((response) => {
      if (!response.ok) {
        return response.json().catch(() => ({})).then((body) => {
          throw new Error(body.detail || response.statusText);
        });
      }
      return response.status === 204 ? null : response.json();
    });
  }

  function chaptersWithParts() {
    const parts = state.project.parts || [];
    return (state.project.chapters || [])
      .map((chapter) => ({ ...chapter, parts: parts.filter((p) => p.chapter === chapter.id) }))
      .filter((chapter) => chapter.parts.length);
  }

  function currentChapter() {
    const all = chaptersWithParts();
    return all.find((chapter) => chapter.id === state.chapter) || all[0] || null;
  }

  function progressOf(part) {
    return state.progress[part.id] || null;
  }

  function filmedParts() {
    return Object.values(state.progress).filter((p) => p.filmed > 0).length;
  }

  function scenesFilmed() {
    return Object.values(state.progress).reduce((sum, p) => sum + (p.filmed || 0), 0);
  }

  function scenesTotal() {
    return Object.values(state.progress).reduce((sum, p) => sum + (p.scenes || 0), 0);
  }

  /* --------------------------------------------------------------- board */
  async function open(pid) {
    state.pid = pid;
    $("#c-title").textContent = "loading…";
    $("#board-grid").innerHTML = "";
    try {
      state.project = await api(`/api/projects/${pid}`);
    } catch (error) {
      $("#c-title").textContent = "could not open that film";
      $("#c-meta").textContent = error.message;
      return;
    }
    const chapter = currentChapter();
    state.chapter = chapter ? chapter.id : null;
    $("#c-title").textContent = state.project.title;
    $("#c-meta").textContent = [
      state.project.author,
      `${state.project.chapter_count} chapters`,
      `${(state.project.parts || []).length} parts`,
      state.project.source && state.project.source.kind ? `from a ${state.project.source.kind}` : null,
    ].filter(Boolean).join(" · ");
    renderBoard();
    try {
      const progress = await api(`/api/projects/${pid}/progress`);
      state.progress = progress.parts || {};
    } catch (error) {
      state.progress = {};
      say(`could not read progress: ${error.message}`);
    }
    renderBoard();
  }

  function say(text) {
    $("#board-status").textContent = text || "";
  }

  function renderBoard() {
    const chapters = chaptersWithParts();
    if (!chapters.length) {
      $("#board-strip").innerHTML = "";
      $("#board-grid").innerHTML = `<p class="empty">This film has no parts yet.</p>`;
      $("#board-count").textContent = "";
      return;
    }
    const chapter = currentChapter();
    state.chapter = chapter.id;

    $("#board-count").textContent = `${filmedParts()} of ${(state.project.parts || []).length} parts filmed`;

    $("#board-strip").innerHTML = chapters.map((entry) => {
      const filmed = entry.parts.filter((part) => (progressOf(part) || {}).filmed).length;
      const width = Math.round((filmed / entry.parts.length) * 100);
      const on = entry.id === chapter.id ? " on" : "";
      const title = String(entry.title || entry.id).replace(/[_*`]/g, "");
      return `<button class="ch-tile${on}" data-chapter="${esc(entry.id)}"
          title="${filmed} of ${entry.parts.length} parts filmed">
        <span class="name">${esc(title)}</span>
        <span class="count">${entry.parts.length}</span>
        <span class="bar"><i style="width:${width}%"></i></span>
      </button>`;
    }).join("");
    $("#board-strip").querySelectorAll("[data-chapter]").forEach((button) => {
      button.onclick = () => {
        state.chapter = button.dataset.chapter;
        state.page = 0;
        renderBoard();
      };
    });

    const pages = Math.max(1, Math.ceil(chapter.parts.length / WINDOW));
    state.page = Math.min(state.page, pages - 1);
    const from = state.page * WINDOW;
    const slice = chapter.parts.slice(from, from + WINDOW);
    const first = state.page === 0 ? "" : "disabled";

    $("#board-window").innerHTML = `
      <b>${esc(String(chapter.title || chapter.id).replace(/[_*`]/g, ""))}</b>
      <span class="sub">parts ${from + 1}–${from + slice.length} · ${chapter.parts.length} in this chapter</span>
      <span class="pager">
        <button class="mini" id="b-prev" ${first}>‹</button>
        <button class="mini" id="b-next" ${state.page >= pages - 1 ? "disabled" : ""}>›</button>
      </span>`;
    $("#b-prev").onclick = () => { state.page = Math.max(0, state.page - 1); renderBoard(); };
    $("#b-next").onclick = () => { state.page = Math.min(pages - 1, state.page + 1); renderBoard(); };

    const previews = state.project.previews || {};
    $("#board-grid").innerHTML = slice.map((part) => {
      const info = progressOf(part);
      const total = info ? info.scenes : 0;
      const filmed = info ? info.filmed : 0;
      const takes = info ? (info.takes || 0) : 0;
      const stateName = info ? (filmed === 0 ? "empty" : (filmed >= total ? "ready" : "part")) : "none";
      const page = part.from ? `p. ${part.from}` : part.label || "";
      const count = Number(part.count || 0);
      const more = count > 1 ? `+${count - 1}` : "";
      const line = previews[part.id] || `${count} paragraphs`;
      const still = info
        ? `<img class="still" loading="lazy" alt=""
             src="/api/projects/${encodeURIComponent(state.pid)}/parts/${encodeURIComponent(part.id)}/thumb">`
        : "";
      const badges = [
        takes > 1 ? `<i class="takes">${takes} takes</i>` : "",
        filmed && total ? `<i class="bar"><b style="width:${Math.round((filmed / total) * 100)}%"></b></i>` : "",
      ].join("");
      return `<button class="p-tile ${stateName}" data-part="${esc(part.id)}"
          title="${esc(part.label || "")} — ${esc(line)}">
        <span class="frame">${still}
          <b class="num">${esc(part.from || part.id)}<i>${more}</i></b>${badges}</span>
        <span class="line">${esc(line)}</span>
        <span class="foot"><span>${esc(page)}</span>
          <span>${total ? `${filmed}/${total} shots` : (part.count ? "not started" : "")}</span></span>
      </button>`;
    }).join("");
    $("#board-grid").querySelectorAll(".still").forEach((image) => {
      image.onerror = () => image.remove();      // no still yet: the tile is text, not a broken icon
    });
    $("#board-grid").querySelectorAll("[data-part]").forEach((tile) => {
      tile.onclick = () => openPart(tile.dataset.part);
    });
  }

  /* ----------------------------------------------------------- part sheet */
  async function openPart(partId) {
    const part = (state.project.parts || []).find((p) => p.id === partId);
    if (!part) return;
    state.part = part;
    state.beat = 0;
    state.step = "words";
    $("#part-title").textContent = `Part ${part.from || part.id}`;
    $("#part-sub").textContent = "loading…";
    $("#part-sheet").classList.add("open");
    try {
      state.timeline = await api(
        `/api/projects/${state.pid}/parts/${encodeURIComponent(partId)}/timeline`);
    } catch (error) {
      state.timeline = null;
      $("#part-sub").textContent = "this part has no shots yet";
      $("#part-body").innerHTML = `<p class="empty">Storyboard it: the book's words are cut
        into shots and each shot gets its pictures described. It runs on the worker and
        takes about a minute.</p>
        <p><button id="sb-go" class="primary">Storyboard this part</button>
        <span id="sb-status" class="empty"></span></p>
        <p class="empty">Or attach an existing workspace in Setup.</p>`;
      $("#sb-go").onclick = () => queueStoryboard(partId);
      renderPartFoot();
      return;
    }
    $("#part-sub").textContent = [
      `${(state.timeline.shots || []).length} shots`,
      `${state.timeline.beat_count} beats`,
      clock(state.timeline.total_secs),
    ].join(" · ");
    renderPart();
  }

  async function queueStoryboard(partId) {
    const form = new FormData();
    form.append("kind", "storyboard");
    form.append("targets", "all");
    $("#sb-go").disabled = true;
    try {
      await api(`/api/projects/${state.pid}/parts/${encodeURIComponent(partId)}/jobs`,
        { method: "POST", body: form });
      $("#sb-status").textContent = "Queued. The worker will write this part's shots.";
    } catch (error) {
      $("#sb-go").disabled = false;
      $("#sb-status").textContent = `Could not queue it: ${error.message}`;
    }
  }

  function clock(seconds) {
    const total = Math.round(Number(seconds) || 0);
    return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
  }

  function flatBeats() {
    const out = [];
    (state.timeline.shots || []).forEach((shot) => {
      (shot.beats || []).forEach((beat) => out.push({ shot, beat }));
    });
    return out;
  }

  function renderPart() {
    if (!state.timeline) return;
    ["words", "pictures", "film"].forEach((step) => {
      $("#part-" + step).classList.toggle("on", step === state.step);
      const button = $(`#pstep-${step}`);
      if (button) button.classList.toggle("on", step === state.step);
    });
    if (state.step === "words") renderWords();
    else if (state.step === "pictures") renderPictures();
    else renderFilm();
    renderPartFoot();
  }

  function renderPartFoot() {
    const primary = $("#part-primary");
    const label = state.step === "words" ? "Pictures ›"
      : state.step === "pictures" ? "Watch the film" : "Close";
    primary.textContent = label;
    primary.onclick = () => {
      if (state.step === "words") { state.step = "pictures"; renderPart(); }
      else if (state.step === "pictures") { state.step = "film"; renderPart(); }
      else closePart();
    };
  }

  function renderWords() {
    const beats = flatBeats();
    $("#part-words").innerHTML = beats.map((entry, index) => {
      const first = (entry.shot.beats || [])[0] === entry.beat;
      const selected = index === state.beat ? " on" : "";
      return `<button class="word${selected}" data-beat="${index}">
        <span class="head"><em>b${entry.beat.k + 1}</em>
          ${first ? `<em>shot ${entry.shot.i}</em>` : ""}</span>
        <span class="text">${esc(entry.beat.text || entry.shot.narration || "")}</span>
      </button>`;
    }).join("");
    $("#part-words").querySelectorAll("[data-beat]").forEach((card) => {
      card.onclick = () => { state.beat = Number(card.dataset.beat); renderWords(); };
    });
  }

  function currentBeat() {
    return flatBeats()[state.beat] || null;
  }

  function mediaUrl(rel) {
    return `/api/media?pid=${encodeURIComponent(state.pid)}`
      + `&part_id=${encodeURIComponent(state.part.id)}`
      + `&rel=${encodeURIComponent(rel)}`;
  }

  function renderPictures() {
    const entry = currentBeat();
    if (!entry) { $("#part-pictures").innerHTML = `<p class="empty">no beats</p>`; return; }
    const takes = entry.beat.takes || [];
    const current = entry.beat.current_take || 0;
    const take = takes.find((t) => t.index === current) || takes[0];
    const src = take && take.file ? mediaUrl(`motion/${take.file}`) : "";
    const row = takes.length ? takes.map((t) => {
      const on = t.index === current ? " on" : "";
      const secs = t.secs != null ? `${Number(t.secs).toFixed(1)} s` : "—";
      return `<button class="take-chip${on}" data-index="${t.index}">
        <video src="${mediaUrl(`motion/${t.file}`)}#t=0.4" preload="metadata" muted playsinline></video>
        <span>take ${t.index} · ${secs}</span></button>`;
    }).join("") : `<p class="empty">No take rendered for this beat.</p>`;

    $("#part-pictures").innerHTML = `
      <div class="beat-nav">
        <button class="mini" id="p-beat-prev" title="previous beat (←)">‹</button>
        <span>beat ${entry.beat.k + 1} of ${flatBeats().length} · shot ${entry.shot.i}</span>
        <button class="mini" id="p-beat-next" title="next beat (→)">›</button>
      </div>
      <div class="big">
        ${src ? `<video id="p-video" controls preload="metadata" src="${src}"></video>`
              : `<p class="empty">Nothing to play for this beat yet.</p>`}
      </div>
      <div class="take-row">${row}</div>
      <p class="sub">${esc(entry.beat.text || "")}</p>`;

    $("#p-beat-prev").onclick = () => stepBeat(-1);
    $("#p-beat-next").onclick = () => stepBeat(1);
    $("#part-pictures").querySelectorAll("[data-index]").forEach((chip) => {
      chip.onclick = () => switchTake(Number(chip.dataset.index));
    });
  }

  /* Reviewing 59 beats means walking them, not opening one and closing it again. */
  function stepBeat(delta) {
    const total = flatBeats().length;
    if (!total) return;
    state.beat = Math.max(0, Math.min(total - 1, state.beat + delta));
    if (state.step !== "pictures") state.step = "pictures";
    renderPart();
  }

  async function switchTake(index) {
    if (state.busy) return;
    state.busy = true;
    const entry = currentBeat();
    const form = new FormData();
    form.append("shot", entry.shot.i);
    form.append("beat", entry.beat.k);
    form.append("index", index);
    try {
      const view = await api(
        `/api/projects/${state.pid}/parts/${encodeURIComponent(state.part.id)}/takes/current`,
        { method: "POST", body: form });
      entry.beat.takes = view.takes || entry.beat.takes;
      entry.beat.current_take = view.current_take != null ? view.current_take : view.current;
      renderPictures();
      say(`take ${index} is now the one the film uses`);
    } catch (error) {
      say(`could not switch: ${error.message}`);
    } finally {
      state.busy = false;
    }
  }

  function renderFilm() {
    const film = (state.timeline && state.timeline.film) || null;
    const missing = (state.timeline && state.timeline.missing_clips) || 0;
    $("#part-film").innerHTML = film
      ? `<video controls preload="metadata" src="${mediaUrl(film.name)}"></video>
         <p class="sub">${esc(film.name)} · ${Math.round((film.bytes || 0) / 1e6)} MB ·
           ${clock(film.secs)}${missing ? ` · ${missing} beats play as stills` : ""}</p>`
      : `<p class="empty">This part has not been assembled yet.</p>`;
  }

  function closePart() {
    $("#part-sheet").classList.remove("open");
    const video = document.querySelector("#p-video, #part-film video");
    if (video) video.pause();
    state.timeline = null;
  }

  function step(direction) {
    if ($("#part-sheet").classList.contains("open")) return;
    state.page = Math.max(0, state.page + direction);
    renderBoard();
  }

  /* --------------------------------------------------------------- wiring */
  function wire() {
    const close = $("#part-close");
    if (close) close.onclick = closePart;
    ["words", "pictures", "film"].forEach((step) => {
      const button = $(`#pstep-${step}`);
      if (button) {
        button.onclick = () => { state.step = step; renderPart(); };
      }
    });
    const door = $("#board-fix");
    if (door) {
      door.onclick = () => {
        const chapter = currentChapter();
        const part = state.part || (chapter && chapter.parts[0]);
        if (!part) return;
        closePart();
        location.hash = `#/p/${state.pid}/c/${part.id}/timeline`;
      };
    }
  }

  /* --------------------------------------------------------------- keys */
  /* Only while the sheet is open: the board itself answers to clicks, and the cockpit's
     shortcuts must keep working everywhere else. */
  document.addEventListener("keydown", (event) => {
    if (!$("#part-sheet").classList.contains("open")) return;
    const tag = (event.target && event.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA") return;
    if (event.key === "Escape") { window.OpsisBoard.back(); event.preventDefault(); }
    if (event.key === "Enter") { $("#part-primary").click(); event.preventDefault(); }
    if (event.key === "ArrowRight" || event.key === "k") {
      if (window.OpsisBoard.state.step === "pictures") { window.OpsisBoard.stepBeat(1); event.preventDefault(); }
    }
    if (event.key === "ArrowLeft" || event.key === "j") {
      if (window.OpsisBoard.state.step === "pictures") { window.OpsisBoard.stepBeat(-1); event.preventDefault(); }
    }
  });

  window.OpsisBoard = { open, close: closePart, step, wire, state, stepBeat,
    get partOpen() { return $("#part-sheet").classList.contains("open"); },
    get step() { return state.step; },
    back: () => { if (state.step !== "words") { state.step = state.step === "film" ? "pictures" : "words"; renderPart(); } else closePart(); },
  };
})();
