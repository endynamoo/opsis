# Opsis pipeline — shared beat-cut timing (vendored from FaradayFilm).
# A narration line is cut at its mid-sentence pauses so each beat's on-screen
# time matches a spoken phrase. assemble.py and the timeline both plan through
# this, so segment lengths agree to the frame.
#
# Difference from the original: subprocesses go through opsis.proc, so a
# windowed build never flashes a console.
import os
import re

from ..proc import run


def sentence_pauses(wav, noise="-38dB", d=0.38):
    """Mid-audio pause windows via silencedetect; first/last are ignored (lead/tail).

    A missing or unreadable WAV yields no pauses rather than an exception: the
    planner then treats the shot as one segment.
    """
    if not os.path.isfile(wav):
        return []
    p = run(["ffmpeg", "-i", wav, "-af",
             f"silencedetect=noise={noise}:d={d}", "-f", "null", "-"],
            check=False)
    report = p.stderr or ""
    vals = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", report)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", report)]
    return list(zip(vals, ends))  # (start, end) of each pause


def pick_cut_times(cues, wav_dur, want):
    """Choose `want` pause midpoints as visual cut times, well inside the line.

    Pauses are a hint, not the authority: a shot has as many beats as `shots.json`
    says, and a narration with one pause must still be cut into three segments when
    there are three beats. When there are too few pauses the widest remaining span
    is split, so every beat gets screen time instead of vanishing from the film.
    """
    want = max(0, int(want))
    if want == 0:
        return []
    mids = [round((a + b) / 2, 2) for a, b in cues]
    mids = [m for m in mids if 3.0 < m < wav_dur - 3.0] if wav_dur else []
    if len(mids) > want:
        step = len(mids) / (want + 1)
        return [mids[min(len(mids) - 1, max(0, int(step * (k + 1)) - 1))]
                for k in range(want)]

    margin = 3.0 if wav_dur > 8.0 else max(0.1, wav_dur * 0.1)
    low, high = margin, (wav_dur - margin) if wav_dur else margin
    if not mids:
        # Nothing to go on: split the spoken line into equal thirds.
        if not wav_dur:
            return []
        step = (high - low) / (want + 1)
        return [round(low + step * (k + 1), 2) for k in range(want)]

    cuts = sorted(mids)
    while len(cuts) < want:
        bounds = [low] + cuts + [high]
        gaps = [(bounds[i + 1] - bounds[i], i) for i in range(len(bounds) - 1)]
        width, index = max(gaps)
        if width <= 0.02:
            break
        cuts = sorted(cuts + [round((bounds[index] + bounds[index + 1]) / 2, 2)])
    return cuts


def wav_duration(wav, s):
    if s.get("dur"):
        return float(s["dur"])
    if not os.path.isfile(wav):
        return 0.0
    result = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                  "-of", "csv=p=0", wav], check=False)
    try:
        return float((result.stdout or "").strip())
    except ValueError:
        return 0.0


def plan(shots, frames, audios, fps=24, pad=0.6):
    """[(shot, k, img_path, n_frames, clip_len, dur)] per rendered segment."""
    plan_rows = []
    for s in shots:
        wav = os.path.join(audios, f"shot{s['i']:02d}.wav")
        dur = wav_duration(wav, s)
        clip_len = dur + pad
        beats = s.get("beats") or []
        if beats:
            # n beats need n - 1 cuts. Asking for n and dropping the last one
            # handed the final beat its own share plus the one after it.
            cuts = pick_cut_times(sentence_pauses(wav), dur, len(beats) - 1)
            bounds = [0.0] + cuts + [clip_len]
            for k in range(len(beats)):
                start = bounds[k] if k < len(bounds) else clip_len
                end = bounds[k + 1] if k + 1 < len(bounds) else clip_len
                n = max(2, round((end - start) * fps))
                img = os.path.join(frames, f"shot{s['i']:02d}_b{k}.png")
                if not os.path.exists(img):
                    img = os.path.join(frames, f"shot{s['i']:02d}.png")
                plan_rows.append((s, k, img, n, clip_len, dur))
        else:
            img = os.path.join(frames, f"shot{s['i']:02d}.png")
            if not os.path.exists(img):
                img = os.path.join(frames, f"shot{s['i']:02d}_b0.png")
            plan_rows.append((s, 0, img, round(clip_len * fps), clip_len, dur))
    return plan_rows
