# Third-party software and assets

Two kinds of third party, two sources of truth:

- **Python dependencies and their transitive packages** — [docs/licenses.md](docs/licenses.md).
  Policy: MIT, Apache-2.0 or BSD. MPL-2.0 is tolerated for transitive packages we ship
  unmodified (`certifi`); GPL/AGPL/SSPL/proprietary are refused. Re-run
  `tools/license_audit.py` to see the current table.
- **Model weights** — [docs/models.md](docs/models.md). Weights are downloaded, not
  bundled, but they must carry a declared permissive licence, and the hash we verified
  is recorded. Re-run `tools/model_audit.py` to see what is installed and what is
  undeclared.

## Vendored code

`opsis/pipeline/` contains copies of the FaradayFilm render scripts, written in this
same project and covered by Opsis's MIT licence:

| file | origin |
|---|---|
| `segment.py` | FaradayFilm `pipeline/segment.py` |
| `segcut.py` | FaradayFilm `pipeline/segcut.py` (subprocesses routed through `opsis.proc`) |
| `assemble.py` | FaradayFilm `pipeline/assemble.py`, extended for takes/edits/incremental re-cuts |
| `subs.py` | FaradayFilm `pipeline/subs.py` |

Adapted from Rhapsode (also MIT, same author), not imported as a dependency:

| file | origin |
|---|---|
| `opsis/ingest.py` | Rhapsode `murmur/extract.py` |
| `opsis/ocr.py` | Rhapsode `murmur/ocr.py` (Windows backend) |
| `opsis/proc.py` | Rhapsode `murmur/proc.py` (spawn discipline) |

## Runtime, not code

`ffmpeg` is invoked as an external program (GPL/LGPL builds depending on the install; it
is a separate executable, not linked or redistributed). ComfyUI is run from its own
checkout under its own licence (GPL-3.0) and is not bundled.
