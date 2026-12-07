# Status

Live board. Updated 2026-11-17. The design is in
[`superpowers/specs/2026-11-17-opsis-design.md`](superpowers/specs/2026-11-17-opsis-design.md);
this file says where the build actually is.

## Milestones

| | milestone | state | evidence |
|---|---|---|---|
| M0 | skeleton: config, spawn guard, project store, server, launcher, window, CI | **done** | 26 tests; window launches |
| M1 | ingest + segmentation + parts, OCR, look/voice capture fields | **done** | PDF/EPUB/DOCX/RTF/HTML/TXT/images/URL tests; Faraday Gutenberg text → 6 chapters, 2465 paragraphs, 191 parts |
| M2 | cockpit read-only: timeline, details pane, media, hash routes | **done** | real chapter: 22 shots, 52 beats, 412.8 s, 5 beats without a clip, 25 stretched, film 100 MB |
| M3 | takes: store, switch, `assemble` honours them, skip-if-exists, `edits.json` | **done** | red/blue take test: switching the pointer changes the film's pixels |
| M4 | jobs + worker outside the app, region jobs, timeline state | **done** | claim race, stop file, heartbeat, cross-project queue; worker task registered and exercised |
| M4c | keyframes on the q4 GGUF (2.43 GB, ~7 s/frame) | **done** | shot 1/3/4 re-rendered against rewritten beats; frame matches the identity |
| M4b | renderers: A14B graph, Comfy lifecycle, keyframes, narration, motion→take | **motion proven**; keyframes/narration written but never imported | one clip: Q3_K_M, 49 f, 4 steps, swap 20 → 7.14 GB peak, 4.2 min, `m01_0_t0.mp4` 3.08 s |
| M5 | Director panel: prompts and look as editable fields, re-run a part | not started | — |
| M6 | assemble from the cockpit with progress and a result view | partly: assemble runs as a job | no progress UI, no "open the film" action |
| M7 | packaging: `Opsis.exe`, Inno Setup, runtime venvs re-homed out of `%TEMP%` | not started | — |

## What works today, from a user's seat

- Create a project from a file, pasted text or a link; chapters and parts appear immediately.
- Attach an existing workspace (for example `C:\Apps\FaradayFilm\batch\ch01_1-13`) to a part.
- Open the cockpit: timeline, player, take sheet, details pane, keyboard stepping, deep links.
- Switch a take and see the player and the details follow; assemble and get a film that uses it.
- Queue a job for a region; watch its state on the beats; see whether the worker is alive.

## Blocked on the GPU (a card we do not have yet)

**Measured on 2026-11-17, first real render attempt** (`tools/vram_probe.py`, one beat,
81 frames, 4 steps, `blocks_to_swap=30`):

- The graph **is accepted and executes**: Comfy encoded the prompt through T5 and ran
  `WanVAE encoding frames 21/21` on the start image. That part is no longer theory.
- Peak **13.5 GB** of 15.92 — *higher* than the 10.92 GB the proven wrapper measured at
  97 frames / 6 steps / swap 20. So `blocks_to_swap=30` is not the memory lever it looks
  like (applying the LoRA after the swap likely re-materialises weights), and it is much
  slower: 19 minutes without a finished clip before the run was interrupted.
- **Sharing verdict:** with a 5–6 GB co-tenant the budget is ~10.4 GB, so A14B Q4_K_M
  does **not** fit alongside anything. Fitting candidates, in order of expected value:
  TI2V-5B (~5–7 GB), Q3_K_M at low swap (~7.5–8.5 GB predicted, 13.4 GB download), or
  running A14B only when the card is free.
- **Interruption cause worth remembering:** the worker doing that render had been started
  from a shell, and when the shell was reaped Comfy went with it. Start the worker through
  the scheduled task, never from a terminal you might close.

Remaining GPU debt, ordered by what would be learned first:

1. **One completed clip.** Nothing has produced a take yet. Next attempt: Q3_K_M at
   `blocks_to_swap=20` (or 5B), worker started by the task, and read the peak out of
   `comfy/server_*.log` (`Max allocated memory`) rather than GPU counters mid-run.
2. **The fp8 question.** `opsis/pipeline/a14b.py` points at
   `umt5-xxl-enc-fp8_e4m3fn.safetensors` but leaves the loader's `precision` at `bf16`
   because that is the proven value. Confirm whether the node accepts an fp8 value.
3. **Keyframes and narration imports.** `keyframes.py` (torch/diffusers) and
   `narration.py` (chatterbox) defer their heavy imports into `main()` so they can be
   tested; those imports themselves have never run from these files.
4. **Comfy shutdown policy.** Decided, and documented in
   [comfy-reliability.md](comfy-reliability.md): stopping still goes by the port owner
   (a remembered handle cannot free a copy nobody owns), but the worker now keeps exactly
   one instance - it adopts the server that answers and reaps the rest - and refuses to
   start on a card another model holds. A death is recorded with its exit code.
5. **The quant benchmark** (A/B/C/D in [models.md](models.md)): 4 vs 6 steps, Q3_K_M vs
   Q4_K_M, and TI2V-5B. One clip each, same keyframe and seed.

## Known gaps that are not about the GPU

- **Chapter mapping.** The Gutenberg segmentation of *Researches* yields 6 chapters that
  do not match the book's real ones, so the one working workspace is attached by hand to
  a part. A workspace carries `chapter` + `from`/`to` and could record its own mapping.
- **No filmstrips.** Timeline blocks carry labels; thumbnails want the take sheet (M3)
  and a cached `ffmpeg` filmstrip per clip.
- **Effects are the pipeline's own.** Slow-mo, ping-pong, freeze, trim, cross-fade,
  subtitle burn. No effect engine, by design.
- **`freeze` handling has no test.** It needs a frame extraction and a still-loop encode;
  better done with the effects UI than half-tested now.
- **One box.** Every interpreter path is config, but nothing provisions a second machine;
  two of them live under `%TEMP%` and will be re-homed in M7.

## Housekeeping

- Branch ladder in force: `main → testing → stable`, fast-forward only, `known-good-*`
  tags. `testing` and `stable` are level with `main` until a QA candidate is cut.
- 428 tests as of the public-launch docs pass (2026-12-07), CI on `windows-latest`
  (4 OCR tests skip there — no language pack).
- Model licences audited; the one undeclared source is Kijai's conversion repo, with the
  replacement path written down in [models.md](models.md).
