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
| M4b | renderers: A14B graph, Comfy lifecycle, keyframes, narration, motion→take | **written, unproven** | 25 executor tests against fakes; no graph has been submitted to a real Comfy yet |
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

Ordered by what would be learned first:

1. **One real motion render.** Submit the A14B graph through `opsis.comfy`, confirm the
   node names and the fp8 text-encoder load, check the take lands and plays. This is the
   first thing to do when the card is free.
2. **The fp8 question.** `opsis/pipeline/a14b.py` points at
   `umt5-xxl-enc-fp8_e4m3fn.safetensors` but leaves the loader's `precision` at `bf16`
   because that is the proven value. Confirm whether the node accepts an fp8 value.
3. **Keyframes and narration imports.** `keyframes.py` (torch/diffusers) and
   `narration.py` (chatterbox) defer their heavy imports into `main()` so they can be
   tested; those imports themselves have never run from these files.
4. **Comfy shutdown policy.** `Comfy.stop()` kills the port owner. Decide whether that
   happens per job or on idle, and measure what it costs to restart.
5. **The quant benchmark** (A/B/C/D in [models.md](models.md)): 4 vs 6 steps, Q3_K_M vs
   Q4_K_M, and TI2V-5B. One clip each, same keyframe and seed, ~30 minutes of GPU.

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
- 190 tests, CI green on `windows-latest` (4 OCR tests skip there — no language pack).
- Model licences audited; the one undeclared source is Kijai's conversion repo, with the
  replacement path written down in [models.md](models.md).
