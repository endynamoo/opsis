# Contributing

Opsis is one person directing AI agents. These rules exist so that "it works" is a
verifiable claim rather than a hopeful one, and so the build you are running is always
identifiable.

## If you are not the maintainer

Issues are welcome, bug reports most of all: say which branch or tag you ran, what you
did, what you expected, and paste the log tail (`%LOCALAPPDATA%\Opsis\worker.log`, the
job's `jobs\<id>.log`, or `crash.log`). The issue templates ask for exactly that.

Pull requests are read, but slowly, and the app only runs end to end on one machine, so
a change to rendering may wait until it can be tried there. Small fixes with a test have
the best chance. Everything below applies to outside pull requests too.

## The loop

```
issue ──▶ branch ──▶ pull request ──▶ CI green ──▶ merge to main
                                                    │
                                    main ──ff──▶ testing ──ff──▶ stable (+ tag)
```

One direction only. `main` receives new work, `testing` freezes it for QA, `stable` is
what ships. Full detail, including hotfix and rollback: [`docs/BRANCHING.md`](docs/BRANCHING.md).

**Never push to `testing` or `stable` by hand.** Use `scripts/promote.ps1`; it enforces a
clean tree and fast-forward-only, which is what keeps every promotion reversible.

## Before you push

```powershell
python -m unittest discover -s tests -t . -v
```

CI runs the same suite on `windows-latest` for every push to `main`, `testing` and `stable`.
If it is red, nothing gets promoted — fix forward, do not force.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/): `feat(segment): …`,
`fix(ingest): …`, `docs: …`, `chore: …`, `test: …`.

- One logical change per commit. If the message needs an "and", split it.
- The body says **why**, not what — the diff already says what.
- Never commit: `.venv/`, `__pycache__/`, `*.log`, `projects/`, `build/`, `dist/`, or model
  weights. They are gitignored; keep them that way.

## Pull requests

Even solo, open a PR: it gives you a diff to read, a CI verdict, and a record of intent.

A PR is mergeable when:

- it does one thing, and the title says which;
- the description states **what you verified** and how (not "tests pass" — which tests);
- CI is green on the head commit;
- nothing outside the stated scope changed. A drive-by refactor belongs in its own PR.

## Releases

```powershell
.\scripts\promote.ps1 -To testing
.\scripts\promote.ps1 -To stable -Tag "what you actually verified"
```

Then publish the version:

```powershell
gh release create v0.2.0 --target stable --generate-notes --title "v0.2.0"
```

`v*` tags are the product version (semantic versioning); `known-good-<date>` tags are the QA
anchor for every promotion to `stable`. Both are immutable — annotate them with what was
checked, not what you hope.

## Working with agents

An agent may branch, commit and open a PR against `main`. It may **not** promote to
`testing` or `stable` — that is a judgement call about readiness, not correctness.

When reviewing agent work, in this order: diff size → files touched → tests added *or
changed* (an agent quietly deleting a failing test is the most common cheat) → CI → whether
the description matches the diff.

Ask for evidence: the test output, the screenshot, the `git diff --stat`. "Done" without
evidence is not done.

## Where things live

- `docs/BRANCHING.md` — the ladder, hotfixes, rollback.
- `docs/CONCURRENCY.md` — several agents, one repo: worktrees, who pushes, how to untangle.
- `AGENTS.md` — durable rules for automated agents.
- `docs/models.md`, `docs/licenses.md` — model stack, quantisation, licensing.
- `docs/superpowers/` — design specs.
