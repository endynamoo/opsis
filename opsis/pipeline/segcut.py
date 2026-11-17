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
    p = run(["ffmpeg", "-i", wav, "-af",
             f"silencedetect=noise={noise}:d={d}", "-f", "null", "-"],
            check=False)
    report = p.stderr or ""
    vals = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", report)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", report)]
    return list(zip(vals, ends))  # (start, end) of each pause


def pick_cut_times(cues, wav_dur, want):
    """Choose `want` pause midpoints as visual cut times, well inside the line."""
    mids = [round((a + b) / 2, 2) for a, b in cues]
    mids = [m for m in mids if 3.0 < m < wav_dur - 3.0]
    if len(mids) <= want:
        return mids
    step = len(mids) / (want + 1)
    return [mids[int(step * (k + 1)) - 1] if int(step * (k + 1)) - 1 < len(mids)
            else mids[-1] for k in range(want)]


def wav_duration(wav, s):
    if s.get("dur"):
        return float(s["dur"])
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
            cuts = pick_cut_times(sentence_pauses(wav), dur, len(beats))[:len(beats) - 1]
            bounds = [0.0] + cuts + [clip_len]
            for k in range(len(bounds) - 1):
                n = round((bounds[k + 1] - bounds[k]) * fps)
                if n < 2:
                    continue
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
