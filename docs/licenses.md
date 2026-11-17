# Licences

**Opsis is MIT** (see `LICENSE`). Everything it ships with must be permissive:
MIT, Apache-2.0 or BSD. Anything copyleft that would reach users is refused.

Re-run the audit any time with:

```powershell
.venv\Scripts\python.exe tools\license_audit.py
```

It prints `ok` / `tolerated` / `CHECK` / `unknown` per installed distribution.

## Policy

- **Direct dependencies** must be MIT, Apache-2.0 or BSD (or equivalently
  permissive: ISC, PSF, MIT-CMU, Zlib, CC0).
- **MPL-2.0 is tolerated** for transitive packages we use unmodified (its
  copyleft is per-file and we do not edit those files). Today that is `certifi`.
- **GPL, AGPL, SSPL and proprietary licences are not accepted.** If a package
  ever appears with those, swap it for a permissive alternative rather than
  shipping it.
- Vendored pipeline code (`opsis/pipeline/`) is our own, copied from the
  FaradayFilm scripts in this same project; it inherits the MIT licence.

## Direct dependencies

| package | licence | used for |
|---|---|---|
| fastapi | MIT | HTTP API |
| uvicorn | BSD-3-Clause | ASGI server |
| python-multipart | Apache-2.0 | file uploads |
| httpx | BSD-3-Clause | fetching a URL source |
| pypdfium2 | Apache-2.0 / BSD-3-Clause | PDF text and page rasterising |
| python-docx | MIT | DOCX text |
| trafilatura | Apache-2.0 | HTML and URL article text |
| beautifulsoup4 | MIT | EPUB spine parsing, HTML fallback |
| pillow | MIT-CMU | image handling for OCR |
| pywebview | BSD-3-Clause | the desktop window |
| winsdk | MIT | Windows.Media.Ocr |

## Transitive notes

| package | licence | note |
|---|---|---|
| lxml, lxml_html_clean | BSD-3-Clause | trafilatura's parser |
| jusText, courlan, htmldate, dateparser | BSD / Apache-2.0 | trafilatura's extraction stack |
| pydantic, starlette, anyio | MIT / BSD-3-Clause | FastAPI stack |
| certifi | MPL-2.0 | CA bundle, shipped unmodified — tolerated |
| clr_loader, pythonnet | MIT | pywebview's .NET bridge; `clr_loader` publishes no licence metadata in the wheel, its project is MIT |
| tzdata | Apache-2.0 | dateparser's timezone data |

Audit snapshot: 2026-11-17, Python 3.12.10, 51 distributions, no GPL/AGPL/proprietary.

## Model weights and LoRAs

Weights are neither pip dependencies nor files in git — they are downloaded or
converted locally — but the rule is the same: a declared licence that permits
redistribution and commercial use, recorded with the hash we verified.

The stack, the quantisation ladder, the per-machine sizing table and the one
remaining undeclared source are in **[models.md](models.md)**.
`tools/model_audit.py` prints what is actually on this machine and flags anything
without a declaration.
