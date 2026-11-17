# Opsis

ὄψις — the spectacle. The visual half of drama, in Aristotle's list of what a
play is made of. Sibling to [Rhapsode](https://github.com/endynamoo/rhapsode):
Rhapsode speaks a book, Opsis stages it.

A desktop studio for turning a book into a film: drop in a PDF, EPUB, OCR'd scan
or pasted text, let it segment into chapters and storyboard into shots and
beats, then work the film on a timeline — scrub it, mark a region, keep the take
you like, re-render that region, assemble.

## Status

Pre-alpha. Design in progress; see `docs/superpowers/specs/`.

Model stack, quantisation ladder, machine sizing and licences: [docs/models.md](docs/models.md).
Dependency and weight licences: [docs/licenses.md](docs/licenses.md).

## Shape

Same family as Rhapsode so the two apps share patterns rather than code:
Python 3.12, FastAPI, plain web UI in a pywebview window, Inno Setup packaging,
stdlib `unittest`, CI on windows-latest.

The app never talks to the GPU. It writes jobs; a worker outside the app runs
them, so closing the window cannot kill a render.
