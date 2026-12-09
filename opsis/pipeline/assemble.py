# Opsis pipeline - stage 4: assemble a chapter sequence from the shot list.
#
# Vendored from FaradayFilm's assemble.py and extended for Opsis:
#   * takes.json picks which rendered candidate a beat plays (mNN_K_tN.mp4)
#   * edits.json overrides handling (auto/slow/pingpong/freeze) and trims a take
#   * a shot is re-encoded only when its inputs are newer than its working clip
#
# usage: python -m opsis.pipeline.assemble shots.json frames_dir audio_dir out.mp4 [motion_dir]
import json
import os
import sys

from ..proc import run
from .segcut import plan
from .subs import write_srt

FPS = 24
XF_FRAMES = 3  # crossfade between beats of one shot
TAKES_NAME = "takes.json"
EDITS_NAME = "edits.json"

shots_file, frames, audios, out_mp4 = sys.argv[1:5]
motion_dir = sys.argv[5] if len(sys.argv) > 5 else None
workspace = os.path.dirname(os.path.abspath(shots_file))
base = os.path.dirname(out_mp4) or "."
work = os.path.join(base, "clips_" + os.path.splitext(os.path.basename(out_mp4))[0])
os.makedirs(work, exist_ok=True)
shots = json.load(open(shots_file, encoding="utf-8"))


def load_json(path):
    if not path or not os.path.exists(path):
        return {}
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


takes = load_json(os.path.join(workspace, TAKES_NAME))
edits = load_json(os.path.join(workspace, EDITS_NAME))


def beat_clip(shot_i, k):
    """The clip this beat should play: takes.json's current, else the bare file."""
    if not motion_dir:
        return None
    entry = takes.get(f"{shot_i:02d}_{k}")
    if entry and entry.get("takes"):
        candidates = entry["takes"]
        index = entry.get("current", 0)
        index = max(0, min(len(candidates) - 1, int(index)))
        name = (candidates[index] or {}).get("file")
        if name:
            path = os.path.join(motion_dir, name)
            if os.path.exists(path):
                return path
    bare = os.path.join(motion_dir, f"m{shot_i:02d}_{k}.mp4")
    return bare if os.path.exists(bare) else None


def probe_dur(path):
    result = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                  "-of", "csv=p=0", path], check=False)
    return float((result.stdout or "").strip() or 0)


def vpreset(camera, d):
    """zoompan fallback when no motion clip exists for the segment."""
    if camera == "push-in":
        return (f"zoompan=z='min(1.0+0.12*on/{d},1.12)':x='iw/2-(iw/zoom/2)':"
                f"y='ih/2-(ih/zoom/2)':d={d}:s=1024x576:fps={FPS}")
    if camera == "pull-out":
        return (f"zoompan=z='max(1.12-0.12*on/{d},1.0)':x='iw/2-(iw/zoom/2)':"
                f"y='ih/2-(ih/zoom/2)':d={d}:s=1024x576:fps={FPS}")
    if camera == "pan-left":
        return (f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{d})':"
                f"y='ih/2-(ih/zoom/2)':d={d}:s=1024x576:fps={FPS}")
    if camera == "pan-right":
        return (f"zoompan=z='1.12':x='(iw-iw/zoom)*on/{d}':"
                f"y='ih/2-(ih/zoom/2)':d={d}:s=1024x576:fps={FPS}")
    return (f"zoompan=z='1.05':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={d}:s=1024x576:fps={FPS}")


def concat_line(path):
    """One line of an ffmpeg concat list: forward slashes, quotes escaped.

    Inside '...' the concat demuxer ends the string at any apostrophe, so a path
    under a user folder like O'Brien has to close, escape and reopen it.
    """
    return "file '" + path.replace(chr(92), "/").replace("'", "'\\''") + "'"


def write_list(path, lines):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))


def partial(path):
    """Where ffmpeg writes before the result is moved into place.

    A clip that is written in place and then cut short (ffmpeg fails, the worker
    is killed) is newer than its inputs, so the next assemble would keep it as
    fresh and splice a broken shot into the film.
    """
    stem, ext = os.path.splitext(path)
    return f"{stem}.part{ext}"


def commit(tmp, path):
    os.replace(tmp, path)
    return path


def discard(tmp):
    try:
        os.remove(tmp)
    except OSError:
        pass


def extend_pp(clip, out_path, frames_needed):
    """Ping-pong a short clip until it covers frames_needed.

    Two passes: one forward-and-back cycle, then that cycle looped on input. A
    single command cannot do it - `-stream_loop` only applies to an input, and a
    graph's split/reverse/concat covers at most twice the clip.
    """
    cycle = os.path.splitext(out_path)[0] + "_cycle.mp4"
    first = run(["ffmpeg", "-y", "-i", clip, "-filter_complex",
                 "[0:v]split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1[out]",
                 "-map", "[out]", "-r", str(FPS), "-c:v", "libx264", "-preset", "fast",
                 "-crf", "20", "-pix_fmt", "yuv420p", "-an", cycle], check=False)
    if first.returncode:
        discard(cycle)
        return None
    cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", cycle,
           "-frames:v", str(frames_needed), "-r", str(FPS), "-c:v", "libx264",
           "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", "-an", out_path]
    result = run(cmd, check=False)
    discard(cycle)
    return out_path if not result.returncode else None


def stretch_motion(clip, out_path, seconds):
    """Slow (or speed) a clip to fill `seconds` of timeline."""
    duration = probe_dur(clip)
    if duration <= 0:
        return None
    factor = seconds / duration
    cmd = ["ffmpeg", "-y", "-i", clip, "-filter_complex",
           f"[0:v]setpts={factor:.6f}*PTS,fps={FPS}[v]", "-map", "[v]",
           "-frames:v", str(int(round(seconds * FPS))),
           "-c:v", "libx264", "-preset", "fast", "-crf", "20",
           "-pix_fmt", "yuv420p", "-an", out_path]
    result = run(cmd, check=False)
    return out_path if not result.returncode else None


def trim_clip(clip, out_path, trim):
    start, end = float(trim[0]), float(trim[1])
    if end <= start:
        return clip
    cmd = ["ffmpeg", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", clip,
           "-c:v", "libx264", "-preset", "fast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-an", out_path]
    result = run(cmd, check=False)
    return out_path if not result.returncode else clip


def freeze_clip(clip, out_path, seconds):
    """Hold the clip's first frame for the whole segment."""
    still = os.path.splitext(out_path)[0] + ".png"
    first = run(["ffmpeg", "-y", "-i", clip, "-frames:v", "1", still], check=False)
    if first.returncode:
        return None
    cmd = ["ffmpeg", "-y", "-loop", "1", "-i", still, "-t", f"{seconds:.3f}",
           "-r", str(FPS), "-vf", "scale=1024:576", "-c:v", "libx264",
           "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", "-an", out_path]
    result = run(cmd, check=False)
    return out_path if not result.returncode else None


def segment_for(shot_i, k, clip, want):
    """Turn the chosen take into a segment of exactly `want` seconds of picture."""
    edit = edits.get(f"{shot_i:02d}_{k}") or {}
    source = clip
    trim = edit.get("trim")
    if trim and len(trim) == 2:
        source = trim_clip(clip, os.path.join(work, f"tr{shot_i:02d}_{k}.mp4"), trim)
    handling = edit.get("handling", "auto")
    out = os.path.join(work, f"m{shot_i:02d}_{k}_seg.mp4")

    if handling == "freeze":
        got = freeze_clip(source, out, want)
    elif handling == "pingpong":
        got = extend_pp(source, out, int(round(want * FPS)))
    elif handling == "slow":
        got = stretch_motion(source, out, want)
    else:  # auto: today's behaviour
        have = probe_dur(source)
        ratio = want / have if have else 9
        if ratio > 1.04:
            got = (stretch_motion(source, out, want) if ratio <= 1.9
                   else extend_pp(source, out, int(round(want * FPS))))
        elif have > want + 1.0 / FPS:
            # A take longer than its beat is cut to the beat: left whole, it pushes
            # every later beat of the shot off its narration pause.
            got = trim_clip(source, out, (0.0, want))
        else:
            got = source
    return got or source


def is_fresh(out_path, *inputs):
    """True when out_path exists and is newer than every input."""
    if not os.path.exists(out_path):
        return False
    stamp = os.path.getmtime(out_path)
    for path in inputs:
        if path and os.path.exists(path) and os.path.getmtime(path) > stamp:
            return False
    return True


def shot_inputs(rows, wav):
    """Everything whose change should force this shot to be re-cut."""
    inputs = [shots_file, wav, os.path.join(workspace, TAKES_NAME),
              os.path.join(workspace, EDITS_NAME)]
    for (s_, k, fimg, _d, _c, _du) in rows:
        clip = beat_clip(s_["i"], k)
        # A beat with no clip is drawn from its keyframe, so a re-rendered still
        # must re-cut the shot too.
        inputs.append(clip or fimg)
    return inputs


plan_rows = plan(shots, frames, audios, fps=FPS)
cues, concat, t = [], [], 0.0
groups, seen = [], {}
for row in plan_rows:
    shot_ = row[0]
    if shot_["i"] not in seen:
        seen[shot_["i"]] = len(groups)
        groups.append([shot_, []])
    groups[seen[shot_["i"]]][1].append(row)

for shot, rows in groups:
    wav = os.path.join(audios, f"shot{shot['i']:02d}.wav")
    clip_len, dur = rows[0][4], shot.get("dur") or probe_dur(wav)
    cam = shot.get("camera", "static")
    shot_out = os.path.join(work, f"c{shot['i']:02d}.mp4")

    if is_fresh(shot_out, *shot_inputs(rows, wav)):
        concat.append(concat_line(shot_out))
        cues.append((t + 0.15, t + 0.15 + dur, shot["narration"]))
        t += clip_len
        print(f"shot {shot['i']:02d} {cam:<9} {clip_len:5.2f}s  beats={len(rows)}  "
              f"total {t:6.1f}s  (kept)", flush=True)
        continue

    seg_files, seg_durs = [], []
    for index, (s_, k, fimg, d, _cl, _du) in enumerate(rows):
        # Every beat but the last runs XF_FRAMES longer: the crossfade overlaps
        # them, so without this each boundary ate 3 frames, every later beat
        # started early, and the shot's picture ended before its narration.
        if len(rows) > 1 and index < len(rows) - 1:
            d = d + XF_FRAMES
        clip = beat_clip(s_["i"], k)
        if clip:
            want = d / FPS
            got = segment_for(s_["i"], k, clip, want)
            seg_files.append(got)
            seg_durs.append(probe_dur(got) or want)
            continue

        segp = os.path.join(work, f"c{s_['i']:02d}_{k}.mp4")
        vf = f"scale=3840:-2,{vpreset(cam, d)}"
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", fimg, "-filter_complex",
               f"[0:v]{vf}[v]", "-map", "[v]", "-frames:v", str(d),
               "-r", str(FPS), "-c:v", "libx264", "-preset", "fast", "-crf", "20",
               "-pix_fmt", "yuv420p", "-an", partial(segp)]
        result = run(cmd, check=False)
        if not result.returncode:
            commit(partial(segp), segp)
        else:
            discard(partial(segp))
            sys.exit(f"ffmpeg beat failed {s_['i']}/{k}: {(result.stderr or '')[-300:]}")
        seg_files.append(segp)
        seg_durs.append(d / FPS)

    if len(seg_files) > 1:
        xf = XF_FRAMES / FPS
        ins = "".join(f"[{j}:v]fps={FPS},scale=1024:576,setsar=1[v{j}];"
                      for j in range(len(seg_files)))
        chain, prev, acc = "", 0, seg_durs[0]
        for j in range(1, len(seg_files)):
            src = f"x{prev}" if prev else f"v{prev}"
            chain += (f"[{src}][v{j}]xfade=transition=fade:duration={xf:.6f}"
                      f":offset={max(acc - xf, 0):.6f}[x{j}];")
            prev, acc = j, acc + seg_durs[j] - xf
        last_label = f"x{len(seg_files) - 1}"
        chain = chain.rstrip(";") + f";[{last_label}]format=yuv420p[vout]"
        ai = len(seg_files)
        fc = (f"{ins}{chain};[{ai}:a]loudnorm=I=-16:TP=-1.5:LRA=11,"
              f"apad=pad_dur=0.6[a]")
        cmd = ["ffmpeg", "-y"] + sum([["-i", p] for p in seg_files], []) + \
              ["-i", wav, "-filter_complex", fc, "-map", "[vout]", "-map", "[a]",
               "-t", f"{clip_len:.2f}", "-c:v", "libx264", "-preset", "fast",
               "-crf", "20", "-c:a", "aac", "-ar", "48000", "-ac", "2", partial(shot_out)]
        result = run(cmd, check=False)
        if result.returncode:
            discard(partial(shot_out))
            sys.exit(f"ffmpeg xfade failed {shot['i']}: {(result.stderr or '')[-300:]}")
    else:
        listb = os.path.join(work, f"lb{shot['i']:02d}.txt")
        write_list(listb, [concat_line(p) for p in seg_files])
        result = run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", listb,
                      "-i", wav, "-filter_complex",
                      "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur=0.6[a]",
                      "-map", "0:v", "-map", "[a]", "-t", f"{clip_len:.2f}",
                      "-c:v", "copy" if all(p.startswith(work) for p in seg_files)
                      else "libx264",
                      "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                      "-c:a", "aac", "-ar", "48000", "-ac", "2", partial(shot_out)],
                     check=False)
        if result.returncode:
            discard(partial(shot_out))
            sys.exit(f"ffmpeg beat-concat failed {shot['i']}: {(result.stderr or '')[-300:]}")

    commit(partial(shot_out), shot_out)
    concat.append(concat_line(shot_out))
    cues.append((t + 0.15, t + 0.15 + dur, shot["narration"]))
    t += clip_len
    print(f"shot {shot['i']:02d} {cam:<9} {clip_len:5.2f}s  beats={len(rows)}  "
          f"total {t:6.1f}s", flush=True)

listp = os.path.join(work, "list.txt")
write_list(listp, concat)

srt = os.path.join(work, "chapter.srt")
write_srt(cues, srt)

joined = os.path.join(work, "joined.mp4")
run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", listp,
     "-c", "copy", joined], check=True)
run(["ffmpeg", "-y", "-i", joined,
     "-vf", f"subtitles={os.path.basename(srt)}:force_style="
            f"'FontName=Georgia,FontSize=21,PrimaryColour=&H00FFFFFF,"
            f"OutlineColour=&H00000000,BorderStyle=1,Outline=2,MarginV=26'",
     "-c:v", "libx264", "-preset", "medium", "-crf", "19",
     "-c:a", "copy", "-movflags", "+faststart", os.path.abspath(partial(out_mp4))],
    cwd=work, check=True)
commit(os.path.abspath(partial(out_mp4)), out_mp4)
print(f"ASSEMBLED {out_mp4} ({t:.1f}s)")
