# Status

Live board. **Updated 2026-11-24** (build last touched 2026-11-18; suite re-run and green on
11-24). The design is in
[`superpowers/specs/2026-11-17-opsis-design.md`](superpowers/specs/2026-11-17-opsis-design.md);
this file says where the build actually is.

## Milestones

| | milestone | state | evidence |
|---|---|---|---|
| M0 | skeleton: config, spawn guard, project store, server, launcher, window, CI | **done** | 26 tests; window launches |
| M1 | ingest + segmentation + parts, OCR, look/voice capture fields | **done** | PDF/EPUB/DOCX/RTF/HTML/TXT/images/URL tests; Faraday Gutenberg text → 6 chapters, 2465 paragraphs, 191 parts |
| M2 | cockpit read-only: timeline, details pane, media, hash routes | **done** | real chapter: 22 shots, 59 beats, 412.8 s |
| M3 | takes: store, switch, `assemble` honours them, skip-if-exists, `edits.json` | **done** | red/blue take test: switching the pointer changes the film's pixels |
| M4 | jobs + worker outside the app, region jobs, timeline state | **done** | claim race, stop file, heartbeat, cross-project queue; worker runs as a scheduled task |
| M4b | renderers: A14B motion graph, Comfy lifecycle, keyframes, narration | **motion proven; keyframes proven on GGUF; narration never imported** | nine beats rendered 2026-11-18 at Q3_K_M / 4 steps / swap 30, ~6 min each, each one appended as a take |
| M4c | keyframes on the klein q4 GGUF (2.43 GB, ~7 s/frame) | **done** | shots 1, 3, 4 re-rendered from rewritten beats; frame matches the identity |
| M5 | Director: prompts and look as editable fields, rewrite a region | **mostly** — beats rewritable per shot in the app, Director job rewrites a shot through the lane, look and prompts are project fields | no prompt-editing screen; the Director's own prompt is not exposed |
| M6 | assemble from the cockpit with progress and a result view | **partly** | assemble runs as a job and re-cuts only stale shots; the Film tab plays the result; no per-shot progress or cancel |
| M7 | packaging: `Opsis.exe`, Inno Setup, runtime venvs re-homed out of `%TEMP%` | not started | — |

## What works today, from a user's seat

- Create a project from a file, pasted text or a link; chapters and parts appear immediately.
- Attach an existing workspace (`C:\Apps\FaradayFilm\batch\ch01_1-13` is attached to
  `ch00-p1` in the Faraday project) and open the cockpit on it.
- Four focus tabs: **Story** (one shot at a time, 22 shots on a rail, beats editable),
  **Timeline** (52 px lane, drag a range, regenerate motion/keyframes/voice),
  **Takes** (every take of a beat, switch the current one), **Film** (the assembled cut).
- Scene transport: `Prev scene` · `Play` · `Stop` · `Next scene`, keys `n b s space`.
- Engine pill in the header: Working (what, how long, queue) / Idle·loaded / Idle·unloaded /
  Error with the reason / Worker offline.
- Review screen (`/review?pid=…&part_id=…`): every take of every beat, playable, with a switch.
- Jobs: queue a region, watch state painted on the beats, follow the last six jobs.
- One click to open it: the **Opsis** desktop/start-menu shortcut starts the server task and
  opens the app. Opening `web/index.html` from disk says it is the source file, not the app.

## The render path, as measured

| | |
|---|---|
| default | A14B **Q3_K_M**, 4 steps (2+2, Lightning 4-step LoRA), 97 frames, 832×480, **`blocks_to_swap` 30** |
| measured | ~6 min per beat, 9 beats in ~35 min in one job, card back to 15.77 GB free afterwards |
| peak | ~13.5 GB of 15.92 GB — a 5–6 GB co-tenant still does not fit beside it |

Two faults made every render die silently, both fixed on 2026-11-18:

1. **`blocks_to_swap` 20 was marginal on this card** and died at the first sampling step
   with `TerminateProcess` (exit `4294967295`). 30 is the default now.
2. **The kills were our own aim.** Cleanup filters matched the shell that ran them
   (`-like '*opsis.worker_main*'` matches the PowerShell command containing that string),
   and a venv's `python.exe` restarts the base interpreter with an identical command line,
   so one ComfyUI appeared twice and reaping "the other copy" killed the parent of the
   server meant to keep running. `proc.kill_pid` now refuses its own pid and ancestors;
   `Supervisor.reap` keeps the whole family of the pid it keeps. ComfyUI also moved to
   **port 8189** because something on this box clears 8188 by design.

`tools/smoke_render.py` is the check CI cannot make: one beat through the queue, asserting a
fresh take, a readable duration, and at most one ComfyUI left alive, with VRAM measured
before and after. Two consecutive passes on different beats (03_2, 04_1) are what closed
the investigation.

## Still open, in the order I would take them

1. **Nineteen shots still carry pre-rewrite beats.** Shots 2 and 5–22 have body-part phrasing
   ("a hand adjusts…"), which is what grew a stranger's sleeve into shot 1. Rewriting and
   rendering them is the same one-command batch: 28 beats, ~2 hours.
2. **Every clip is 6.08 s; beats want up to 31 s.** The model caps at 97 frames, so long beats
   are slowed (25 of 52) or ping-ponged. Longer renders (129 frames = 8.06 s) are a graph
   change, not a setting, and 33/49-frame beats would need a different model.
3. **Narration has never been imported.** `narration.py` defers its chatterbox import into
   `main()`; nothing has run it. That is the last unproven renderer.
4. **The fp8 text encoder precision question.** `a14b.py` loads
   `umt5-xxl-enc-fp8_e4m3fn` but leaves `precision="bf16"` because that is the proven value.
5. **The quant benchmark** (A/B/C/D in [models.md](models.md)) — 4 vs 6 steps, Q3_K_M vs
   Q4_K_M. TI2V-5B is already answered: rejected on this card (9.8 GB peak, ~62 s/step).
6. **M6 and M7.** Assemble has no progress or cancel; packaging does not exist.

## Known gaps that are not about the GPU

- **Chapter mapping.** Gutenberg segmentation yields 6 chapters that do not match the book's,
  so the working workspace is attached by hand (`workspaces: {"ch00-p1": "…"}`). A workspace
  could record its own mapping.
- **No filmstrips.** Timeline blocks carry labels, not thumbnails.
- **Effects are the pipeline's own.** Slow-mo, ping-pong, freeze, trim, cross-fade, subtitle
  burn. No effect engine, by design; `freeze` still has no test.
- **One box.** Every interpreter path is config, but nothing provisions a second machine; two
  live under `%TEMP%` and will be re-homed in M7.

## Housekeeping

- Branch ladder in force: `main → testing → stable`, fast-forward only, `known-good-*`
  tags. `testing` and `stable` are level with `main` until a QA candidate is cut.
- 610 tests pass on 2026-12-22 (428 at the public-launch docs pass, 2026-12-07), CI on `windows-latest`
  (4 OCR tests skip there — no language pack).
- Model licences audited; the one undeclared source is Kijai's conversion repo, with the
  replacement path written down in [models.md](models.md).
- Stale local branches to ignore or delete: `feat/prompt-polish` (merged into main as #14),
  `test/batch`.

