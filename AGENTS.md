# Agent rules — Opsis

Read this before changing anything. It is the durable half of the instructions; the task
you were given is the other half.

## What this app is

A desktop studio that turns a book into a film: ingest (PDF/EPUB/OCR/text) → segment →
storyboard into shots and beats → timeline → assemble. Python 3.12, FastAPI, plain web UI
in a pywebview window, stdlib `unittest`, CI on `windows-latest`.

**The app never talks to the GPU.** It writes jobs; a worker outside the app runs them, so
closing the window cannot kill a render. Adding `torch`, `diffusers` or a CUDA call to the
app process breaks that boundary — do not.

**Continuity findings are advice, never a gate.** `opsis/continuity.py` reads `shots.json`
and writes only `<project>/continuity/`. `assemble.py` and every executor must stay
unaware of it: a contradiction must never stop, delay or alter a render. The job may use
the Qwen lane, but it must never start Comfy.

## Verify before you claim

```powershell
python -m unittest discover -s tests -t . -v
```

Run it, and quote the summary line. A change with no test run is not done. If the suite
cannot run in this environment, say so plainly instead of implying it passed.

When you report back: what changed (files), what you ran, what the output was, and what you
did **not** verify. Never describe unverified work as working.

## Branches

- Work on a `feat/<slug>` or `fix/<slug>` branch cut from `main`.
- Merge to `main` only. Open a PR unless the user asks for a direct fast-forward.
- **Never push to `testing` or `stable`**, and never create `known-good-*` tags. Promotion is
  the user's decision; `scripts/promote.ps1` is the only supported path.
- Details: `docs/BRANCHING.md`.

## More than one agent at a time

Another session may be working in this repository. Before you write anything:

- You get **your own worktree** (`git worktree add ..\opsis-<slug> feat/<slug>`). Do not
  `git switch` in a checkout another agent is using — their unsaved edits vanish.
- **Never `git add -A` or `git add .`** in a shared checkout; add explicit paths.
- Do not reset, clean or stash to "tidy up". Someone else's work may be in that tree.
- Run `.\scripts\check-ladder.ps1` when you finish; it is read-only and exits 1 if the ladder
  was bypassed.

Full detail: `docs/CONCURRENCY.md`.

## Data and files you must not destroy

- `projects/` and any `*.db` hold the user's work — never delete, rewrite or "clean" them.
- `*.log`, `build/`, `dist/` are gitignored runtime noise; do not commit them.
- Do not add entries to `.gitignore` just to make a stray file disappear from `git status` —
  delete the stray file or commit it deliberately.

## Style

- Match the surrounding code: 4-space indent, type hints where the module already uses them,
  no new dependencies unless the task requires one (and then add it to the right
  `requirements*.txt` with a reason).
- Small, atomic commits in Conventional Commits form (`feat(scope): …`, `fix(scope): …`).
- Do not reformat or "tidy" files outside the task. Unrelated churn makes review impossible.

## Changelog

- `CHANGELOG.md` is a running history, not a release artefact. Add an entry under
  `## [Unreleased]` in the same commit as the change (Added / Changed / Fixed / Removed /
  Security), in language a user would recognise.
- When a version is cut or tagged, move those entries under `## [<version>] - YYYY-MM-DD`.
- Run `python tools/changelog_render.py` after editing it. It mirrors a truncated copy of the
  newest entries into the `## Changelog` block at the bottom of `README.md`; `tests/test_changelog.py`
  fails when that copy is stale.
- A GitHub release carries the **detailed** section, never the truncated one:
  `python tools/changelog_render.py --release 0.1.1 > notes.md` then
  `gh release create v0.1.1 --notes-file notes.md`.

## When in doubt

Ask, or stop and report the ambiguity. A blocked task is cheap; an unreviewable 900-line
change is not.
