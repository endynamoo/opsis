"""Narration per shot (Chatterbox), parameterised for Opsis.

    python -m opsis.pipeline.narration shots.json audio_dir \
        [--ref voice.wav] [--lang en|es] [--only 3,7] [--force]

Narration is per **shot**, not per beat: `segcut.plan()` derives the beat cuts
from the WAV's pauses, so a new take re-times that shot (and everything after it)
and the timeline recomputes from the file. `shots.json` gets each shot's measured
duration written back, which is what the timeline and assemble both read.

Runs under the narration interpreter (config `chatter_python`).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="narration per shot")
    parser.add_argument("shots")
    parser.add_argument("outdir")
    parser.add_argument("--ref", default=None, help="reference voice WAV")
    parser.add_argument("--lang", default=None, help="en or es (default: from shots.json)")
    parser.add_argument("--only", default=None, help="comma list of shot numbers")
    parser.add_argument("--exaggeration", type=float, default=0.3)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    import numpy as np
    import soundfile as sf

    shots_path = Path(args.shots)
    shots = json.loads(shots_path.read_text(encoding="utf-8"))
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    only = {int(x) for x in args.only.split(",")} if args.only else None
    lang = (args.lang or (shots[0].get("lang") if shots else "en") or "en").lower()
    tts_lang = "es" if lang.startswith("es") else "en"

    todo = []
    for shot in shots:
        if only and shot["i"] not in only:
            continue
        target = outdir / f"shot{shot['i']:02d}.wav"
        if target.exists() and not args.force:
            continue
        todo.append((shot, target))

    if not todo:
        print("all narration present", flush=True)
        return 0

    if tts_lang == "en":
        from chatterbox.tts_turbo import ChatterboxTurboTTS
        model = ChatterboxTurboTTS.from_pretrained(device="cuda")
    else:
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        model = ChatterboxMultilingualTTS.from_pretrained(device="cuda")

    if args.ref:
        model.prepare_conditionals(args.ref, exaggeration=args.exaggeration)

    for shot, target in todo:
        started = time.time()
        if tts_lang == "en":
            wav = np.asarray(model.generate(shot["narration"])).squeeze()
        else:
            wav = np.asarray(model.generate(shot["narration"],
                                            language_id=tts_lang)).squeeze()
        sf.write(target, wav, model.sr)
        shot["dur"] = round(len(wav) / model.sr, 2)
        print(f"shot {shot['i']:02d}: {shot['dur']}s ({time.time() - started:.1f}s)",
              flush=True)

    shots_path.write_text(json.dumps(shots, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    print(f"NARRATION DONE {len(todo)} rendered", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
