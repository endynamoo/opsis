# Contributing

## The loop

```
feat/*  ──PR/ff──▶  main  ──ff──▶  testing  ──ff──▶  stable
                     │                               │
                     └── CI on every push ───────────┘  known-good-<date> tag
```

Work on a feature branch cut from `main`, fast-forward it into `main`, and let CI run.
Promotions are fast-forward only; every promotion to `stable` gets an annotated
`known-good-YYYY.MM.DD` tag as the rollback anchor. The full loop, including hotfixes
and rollback, is in [docs/BRANCHING.md](docs/BRANCHING.md); `scripts/promote.ps1 -DryRun`
previews a promotion.

## Before you push

```powershell
& ".venv\Scripts\python.exe" -m unittest discover -s tests -t . -v
```

190 tests, no GPU, no ComfyUI, no models. If your change needs a card to test, write the
test against a fake and say in the PR what remains unverified — this project has a
standing debt of exactly that kind, and it is tracked in [docs/STATUS.md](docs/STATUS.md).

## House rules

1. **Subprocesses only through `opsis/proc.py`** — `tests/test_spawn_guard.py` fails the
   suite otherwise (`opsis/pipeline/` is exempt; it is vendored pipeline code).
2. **`.ps1` files are ASCII** — PowerShell 5.1 reads BOM-less UTF-8 as ANSI.
3. **Never hold a GPU context in the server.** Rendering belongs to the worker and the
   executors.
4. **Writes to shared files are atomic and retried** — `os.replace` plus a retry loop;
   Windows refuses the replace while another reader holds the file open.
5. **Licences are part of the product** — dependencies MIT/Apache-2.0/BSD
   (`tools/license_audit.py`), weights with a declared permissive licence
   (`tools/model_audit.py`, recorded in `docs/models.md`).
6. **Keep user data out of git** — `.mp4`, `.wav`, `projects/`, `*_audit.txt`.

## Style

- Python 3.12, standard library first, no framework in the UI.
- Comments explain *why*; the code says what.
- Tests are `unittest`, named for the behaviour (`test_switching_the_take_changes_the_film`),
  and they assert the thing the user would notice.
- New modules get a docstring that says what they are for and what they refuse to do.
