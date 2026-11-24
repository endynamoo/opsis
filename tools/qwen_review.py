"""Ask the local Qwen lane to review a UI change and name concrete refinements.

The lane is a 4B model on port 8091 with a small context, so this sends excerpts rather
than a whole diff: the markup that defines the shell, the CSS that defines the geometry,
and the functions that decide what each view renders. Run it after a UI change:

    python tools/qwen_review.py            # reviews the shell + takes work
    python tools/qwen_review.py --section css
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from opsis import config, lane  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

SYSTEM = """You are reviewing a desktop app's UI for a professional film editor.
The app turns a book into a film: a timeline of beats, several rendered takes per beat,
and an assemble step. It is plain HTML/CSS/JS in a 1280x720 window, dark theme, one amber
accent.

Be a harsh, specific reviewer. Do not praise. Do not restate the design. Return at most six
refinements, ordered by how much they would help someone editing a 400-second film. Each
one: a one-line what to change, then why it matters for this work, then the smallest change
that achieves it. Prefer removing things to adding them. If a change would add a feature
instead of clarifying what is there, say so and skip it.
"""


def shell_html() -> str:
    text = (WEB / "index.html").read_text(encoding="utf-8")
    start = text.index('<div class="shell">')
    end = text.index('id="tab-story"')
    return text[start:end]


def shell_css() -> str:
    text = (WEB / "style.css").read_text(encoding="utf-8")
    start = text.index("/* --------------------------------------------------------------- shell */")
    end = text.index("/* --------------------------------------------------------------- chrome */")
    return text[start:end]


def functions(names: list[str]) -> str:
    text = (WEB / "app.js").read_text(encoding="utf-8")
    chunks = []
    for name in names:
        match = re.search(rf"^(?:async )?function {name}\(", text, re.M)
        if not match:
            chunks.append(f"// {name}: not found")
            continue
        start = match.start()
        # a function runs until the next top-level function declaration
        nxt = re.search(r"^(?:async )?function \w+\(", text[match.end():], re.M)
        end = match.end() + nxt.start() if nxt else len(text)
        chunks.append(text[start:end].strip())
    return "\n\n".join(chunks)


SECTIONS = {
    "markup": lambda: "MARKUP (the shell):\n" + shell_html(),
    "css": lambda: "CSS (the shell geometry):\n" + shell_css(),
    "js": lambda: "JS (rail, view switching, takes):\n"
                 + functions(["show", "renderRail", "showTab", "renderTakesTab", "takesLine"]),
}


def main() -> int:
    # The reply is prose with arrows and dashes in it; Windows consoles default to cp1252.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--section", choices=list(SECTIONS), default=None)
    parser.add_argument("--max-tokens", type=int, default=1200)
    parser.add_argument("--port", type=int, default=0,
                        help="another port when 8091 is taken by something else")
    args = parser.parse_args()

    cfg = config.load()
    client = lane.client(cfg) if not args.port else lane.Lane(
        f"http://127.0.0.1:{args.port}",
        exe=cfg.paths.get("llama_server"), model=cfg.paths.get("lane_model"))
    if not client.up():
        print(f"starting the lane on {client.base_url}…")
        client.ensure()
    try:
        parts = [SECTIONS[args.section]()] if args.section else [s() for s in SECTIONS.values()]
        question = (
            "Review this UI. It was just rebuilt to have one rail, one topbar, one stage and a "
            "now bar.\n\n" + "\n\n".join(parts)
        )
        reply = client.chat(
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}],
            temperature=0.3, max_tokens=args.max_tokens)
        print(reply)
    finally:
        if args.port:
            client.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
