/* Review: play every take, and point a beat at the one you want.
   Same form-post API the cockpit uses; no framework, no build step. */
const reviewPage = document.querySelector("#review");

async function useTake(button) {
  const status = button.closest(".rv-take").querySelector(".rv-status");
  const form = new FormData();
  form.append("shot", button.dataset.shot);
  form.append("beat", button.dataset.beat);
  form.append("index", button.dataset.index);

  button.disabled = true;
  if (status) { status.textContent = "switching…"; status.className = "rv-status"; }

  const pid = reviewPage.dataset.pid;
  const partId = reviewPage.dataset.part;
  try {
    const response = await fetch(
      `/api/projects/${encodeURIComponent(pid)}/parts/${encodeURIComponent(partId)}/takes/current`,
      { method: "POST", body: form });
    if (!response.ok) {
      let detail = response.statusText;
      try { const body = await response.json(); detail = body.detail || detail; } catch (e) { /* empty body */ }
      throw new Error(detail);
    }
    location.reload();
  } catch (err) {
    if (status) { status.textContent = `could not switch: ${err.message}`; status.className = "rv-status bad"; }
    button.disabled = false;
  }
}

document.querySelectorAll("button[data-take]").forEach((button) => {
  button.onclick = () => useTake(button);
});
