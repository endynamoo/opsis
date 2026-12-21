"""Real job executors.

Each one takes `(project_dir, job, cfg)` and returns a one-line detail for the job
record. Rendering kinds shell out to the vendored scripts under their own
interpreters (config `klein_python`, `chatter_python`); motion is submitted to
ComfyUI over HTTP, which the worker starts and stops.

Every executor raises `ExecutorUnavailable` when its backend is missing, so the
job fails with a reason a person can act on instead of a traceback.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from . import comfy as comfy_service
from . import (continuity as continuity_mod, hotswap, jobs, lane as lane_service, proc,
               shotfile, store, takes, workspace)
from . import storyboard_writers as writers
from .pipeline import a14b, director as director_mod, storyboard as storyboard_mod, ti2v
from .pipeline.segcut import plan as plan_beats

REPO = Path(__file__).resolve().parents[1]


class ExecutorUnavailable(RuntimeError):
    """The stage is not wired up yet, or its backend is missing."""


# ---------------------------------------------------------------- helpers

def _load(project_dir: Path) -> store.Project:
    project_dir = Path(project_dir)
    return store.load(project_dir.parent, project_dir.name)


def _workspace(project_dir: Path, part_id: str) -> Path:
    project = _load(project_dir)
    folder = workspace.workspace_for(project, part_id)
    if folder is None:
        raise ExecutorUnavailable(f"no workspace attached to part {part_id}")
    if not (folder / "shots.json").exists():
        raise ExecutorUnavailable(f"{folder} has no shots.json")
    return folder


def _shots(folder: Path) -> list[dict]:
    return json.loads((folder / "shots.json").read_text(encoding="utf-8"))


def _shots_from_targets(folder: Path, targets: list[str]) -> list[int]:
    """'03_2' and '03' both mean shot 3."""
    shot_numbers = set()
    for target in targets:
        head = str(target).split("_")[0]
        try:
            shot_numbers.add(int(head))
        except ValueError as exc:
            raise ExecutorUnavailable(f"cannot read a shot number from {target!r}") from exc
    return sorted(shot_numbers)


def _interpreter(cfg, key: str, what: str) -> str:
    path = cfg.paths.get(key)
    if not path or not Path(path).exists():
        raise ExecutorUnavailable(
            f"{what} interpreter is missing ({key} = {path}); see docs/models.md")
    return str(path)


# A child that has produced nothing for this long is hung, not slow: the longest
# keyframe/voice runs are a whole part. Override per job with params["timeout"].
CHILD_TIMEOUT_SECONDS = 6 * 3600


def _cancelled(project_dir: Path, job_id: str) -> bool:
    try:
        return jobs.load(project_dir, job_id).get("state") == "cancelled"
    except (FileNotFoundError, OSError, ValueError):
        return False


def _run_child(cmd: list[str], project_dir: Path, job: dict, log: Path) -> None:
    """Run a job's child process so that cancel and a hang both stop it."""
    params = job.get("params") or {}
    try:
        timeout = float(params.get("timeout") or CHILD_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        timeout = CHILD_TIMEOUT_SECONDS
    try:
        proc.run(cmd, cwd=REPO, log_path=log, timeout=timeout,
                 should_stop=lambda: _cancelled(project_dir, job["id"]))
    except proc.Stopped as exc:
        raise jobs.Cancelled(f"job {job['id']} was cancelled; its process was stopped") from exc
    except proc.TimedOut as exc:
        raise ExecutorUnavailable(
            f"{job['kind']} ran past {timeout:.0f}s and was stopped") from exc


def _run_pipeline(cfg, key: str, what: str, args: list[str], project_dir: Path,
                  job: dict) -> None:
    python = _interpreter(cfg, key, what)
    _run_child([python, "-u", "-m", *args], project_dir, job, jobs.log_path(project_dir, job))


def _keyframe_args(folder: Path, look: dict, shots: list[int], params: dict,
                   cfg) -> list[str]:
    """The command line for one keyframe job, including the GGUF route when configured."""
    args = ["opsis.pipeline.keyframes", str(folder / "shots.json"), str(folder / "frames")]
    if look.get("image"):
        args += ["--portrait", str(look["image"])]
    if look.get("identity"):
        args += ["--identity", str(look["identity"])]
    if look.get("style"):
        args += ["--style", str(look["style"])]
    if shots:
        args += ["--only", ",".join(str(n) for n in shots)]
    gguf = params.get("gguf") or (cfg.paths.get("klein_gguf")
                                  if Path(cfg.paths.get("klein_gguf") or "").exists()
                                  else None)
    if gguf:
        args += ["--gguf", str(gguf)]
    for name in ("seeds", "steps", "width", "height"):
        if params.get(name) is not None:
            args += [f"--{name}", str(params[name])]
    args += ["--force"]          # a regeneration job wants a new frame, not a skip
    return args


# ------------------------------------------------------------- executors

def keyframes(project_dir: Path, job: dict, cfg, *, lane=None, comfy=None) -> str:
    """Render (or re-render) the keyframe for every shot the job touches."""
    folder = _workspace(project_dir, job.get("part") or "")
    project = _load(project_dir)
    look = project.data.get("look") or {}
    shots = _shots_from_targets(folder, job["targets"])
    params = job.get("params") or {}

    log = jobs.log_path(project_dir, job)
    args = _keyframe_args(folder, look, shots, params, cfg)
    hotswap.make_room(cfg, "keyframes",
                      lane=lane or lane_service.client(cfg, log),
                      comfy=comfy or comfy_service.client(cfg, log),
                      params=params, log=log)
    _run_pipeline(cfg, "klein_python", "keyframes", args, project_dir, job)
    route = "q4 GGUF" if "--gguf" in args else "bf16"
    return f"keyframes: {len(shots) or 'all'} shot(s), {route}"


def voice(project_dir: Path, job: dict, cfg, *, lane=None, comfy=None) -> str:
    """Re-synthesise narration for the shots the job touches (per shot, not per beat)."""
    folder = _workspace(project_dir, job.get("part") or "")
    project = _load(project_dir)
    look = project.data.get("look") or {}
    shots = _shots_from_targets(folder, job["targets"])

    args = ["opsis.pipeline.narration", str(folder / "shots.json"), str(folder / "audio")]
    if look.get("voice"):
        args += ["--ref", str(look["voice"])]
    if shots:
        args += ["--only", ",".join(str(n) for n in shots)]
    args += ["--force"]

    hotswap.make_room(cfg, "voice",
                      lane=lane or lane_service.client(cfg, jobs.log_path(project_dir, job)),
                      comfy=comfy or comfy_service.client(cfg, jobs.log_path(project_dir, job)),
                      params=job.get("params") or {},
                      log=jobs.log_path(project_dir, job))
    _run_pipeline(cfg, "chatter_python", "narration", args, project_dir, job)
    return f"voice: {len(shots) or 'all'} shot(s) re-timed"


def _transcode(source: Path, target: Path) -> None:
    """Comfy writes 16 fps at 832x480; the film is 24 fps at 1024x576."""
    proc.run(["ffmpeg", "-y", "-i", str(source), "-vf",
              "scale=1024:576:flags=lanczos,fps=24", "-c:v", "libx264",
              "-preset", "fast", "-crf", "19", "-an", str(target)])


def motion(project_dir: Path, job: dict, cfg, *, client=None,
           transcode=None, ensure: bool = True) -> str:
    """Render a new take for each beat in the job, then make it the current one."""
    folder = _workspace(project_dir, job.get("part") or "")
    project = _load(project_dir)
    look = project.data.get("look") or {}
    params = job.get("params") or {}
    log = jobs.log_path(project_dir, job)
    transcode = transcode or _transcode

    # Job params win, then the box's config defaults, then MotionConfig's own.
    defaults = dict(getattr(cfg, "motion", {}) or {})

    def setting(name: str, fallback, cast=int):
        value = params.get(name)
        if value is None or value == "":
            value = defaults.get(name)
        if value is None or value == "":
            return fallback
        return cast(value) if cast is not None else value

    frames_setting = setting("frames", 0)
    model_kind = str(params.get("model") or defaults.get("model") or "a14b").lower()
    use_ti2v = model_kind in ("ti2v", "ti2v5b", "5b", "ti2v-5b")

    config = a14b.MotionConfig(
        frames=frames_setting or 97,
        steps=setting("steps", 4),
        blocks_to_swap=setting("blocks_to_swap", 30),
        width=setting("width", 832),
        height=setting("height", 480),
        use_lora=bool(params.get("use_lora", True)),
    )
    quant = params.get("quant") or defaults.get("quant")
    if quant and not use_ti2v:
        from dataclasses import replace

        high, low = a14b.models_for(str(quant))
        config = replace(config, high_model=high, low_model=low)

    ti2v_config = ti2v.Ti2vConfig(
        frames=frames_setting or 97,
        steps=setting("steps", 20),
        width=setting("width", 832),
        height=setting("height", 480),
        cfg=float(params.get("cfg") or 5.0),
    )
    if params.get("unet"):
        from dataclasses import replace

        ti2v_config = replace(ti2v_config, unet=str(params["unet"]))
    if params.get("high_model"):
        from dataclasses import replace

        config = replace(config, high_model=str(params["high_model"]))
    if params.get("low_model"):
        from dataclasses import replace

        config = replace(config, low_model=str(params["low_model"]))

    comfy = client or comfy_service.client(cfg, log)
    if ensure:
        hotswap.make_room(cfg, "motion", lane=lane_service.client(cfg, log),
                          comfy=comfy, params=params, log=log)
        comfy.ensure()

    shots = _shots(folder)
    by_number = {shot["i"]: shot for shot in shots}
    wanted = _wanted_seconds(folder, shots)

    made = []
    for target in job["targets"]:
        _abort_if_cancelled(project_dir, job["id"])
        shot_number, beat_number = _split_target(target)
        shot = by_number.get(shot_number)
        if shot is None:
            raise ExecutorUnavailable(f"shot {shot_number} is not in shots.json")
        frame = folder / "frames" / f"shot{shot_number:02d}_b{beat_number}.png"
        if not frame.exists():
            frame = folder / "frames" / f"shot{shot_number:02d}.png"
        if not frame.exists():
            raise ExecutorUnavailable(
                f"no keyframe for shot {shot_number} beat {beat_number}; render keyframes first")

        image_name = f"opsis_{folder.name}_s{shot_number:02d}_b{beat_number}.png"
        _copy_into_comfy_input(frame, image_name, cfg)

        beat_text = _beat_text(shot, beat_number)
        prompt = a14b.motion_prompt(look.get("style", ""), look.get("subject", ""),
                                    beat_text, look.get("identity", ""))
        seed = int(params.get("seed") or (42 + beat_number))
        if not frames_setting:
            if use_ti2v:
                from dataclasses import replace

                ti2v_config = replace(
                    ti2v_config, frames=ti2v.frames_for(wanted.get(target) or 6.0,
                                                        cap=ti2v_config.frames))
            else:
                config = _with_frames(config, wanted.get(target) or 6.0)

        if use_ti2v:
            missing = comfy.has_nodes(ti2v.required_nodes(ti2v_config))
            if missing:
                raise ExecutorUnavailable(
                    "Comfy is missing node classes this graph needs: "
                    + ", ".join(missing))
            graph = ti2v.build(ti2v_config, image=image_name, prompt=prompt,
                               seed=seed,
                               prefix=f"opsis5b_{folder.name}_s{shot_number:02d}_b{beat_number}")
        else:
            graph = a14b.build(config, image=image_name, prompt=prompt, seed=seed,
                               prefix=f"opsis_{folder.name}_s{shot_number:02d}_b{beat_number}")
        prompt_id = comfy.submit(graph)
        try:
            produced = comfy.wait(prompt_id,
                                  should_stop=lambda: _cancelled(project_dir, job["id"]))
        except comfy_service.Interrupted as exc:
            raise jobs.Cancelled(f"job {job['id']} was cancelled mid-beat") from exc
        # A cancel that lands as the render returns must not make it the current take.
        _abort_if_cancelled(project_dir, job["id"])

        index = _reserve_take(folder, shot_number, beat_number, seed, {
            "tier": "5b" if use_ti2v else "fast",
            "frames": ti2v_config.frames if use_ti2v else config.frames,
            "steps": ti2v_config.steps if use_ti2v else config.steps,
            "swap": 0 if use_ti2v else config.blocks_to_swap,
        })
        name = f"m{shot_number:02d}_{beat_number}_t{index}.mp4"
        target_path = folder / "motion" / name
        target_path.parent.mkdir(parents=True, exist_ok=True)
        transcode(Path(produced), target_path)
        _commit_take(folder, shot_number, beat_number, index, name, _probe(target_path))
        made.append(name)

    return f"motion: {len(made)} clip(s) - {', '.join(made)}"


# ------------------------------------------------------------- internals

def _split_target(target: str) -> tuple[int, int]:
    bits = str(target).split("_")
    if len(bits) != 2:
        raise ExecutorUnavailable(f"a motion job targets beats like '03_2', not {target!r}")
    return int(bits[0]), int(bits[1])


def _wanted_seconds(folder: Path, shots: list[dict]) -> dict[str, float]:
    """Beat key -> seconds the timeline wants, straight from the narration."""
    rows = plan_beats(shots, folder / "frames", folder / "audio", fps=24)
    wanted = {}
    for (shot, k, _img, n_frames, _clip_len, _dur) in rows:
        wanted[f"{shot['i']:02d}_{k}"] = n_frames / 24.0
    return wanted


def _with_frames(config: a14b.MotionConfig, seconds: float) -> a14b.MotionConfig:
    from dataclasses import replace

    return replace(config, frames=a14b.frames_for(seconds, cap=config.frames))


def _beat_text(shot: dict, k: int) -> str:
    beats = shot.get("beats") or []
    if 0 <= k < len(beats) and beats[k]:
        return str(beats[k])
    return str(shot.get("scene") or "")


def _reserve_take(folder: Path, shot: int, beat: int, seed: int,
                  params: dict) -> int:
    """Append an empty take slot, promoting the bare clip to take 0 first."""
    with takes.editing(folder):
        data = takes.load(folder)
        entry = data.setdefault(takes.key(shot, beat), {"current": 0, "takes": []})
        entry.setdefault("takes", [])
        if not entry["takes"]:
            bare = f"m{shot:02d}_{beat}.mp4"
            if (folder / "motion" / bare).exists():
                entry["takes"].append({"file": bare, "secs": None, "seed": None,
                                       "params": {"implicit": True}})
        entry["takes"].append({"file": "", "secs": None, "seed": seed, "params": params})
        takes.save(folder, data)
        return len(entry["takes"]) - 1


def _commit_take(folder: Path, shot: int, beat: int, index: int,
                 name: str, secs: float | None) -> None:
    with takes.editing(folder):
        data = takes.load(folder)
        entry = data[takes.key(shot, beat)]
        entry["takes"][index].update(file=name, secs=secs)
        entry["current"] = index
        takes.save(folder, data)


def _copy_into_comfy_input(frame: Path, name: str, cfg) -> None:
    from . import comfy as comfy_service

    client = comfy_service.client(cfg)
    app_dir = client.app_dir
    if app_dir is None:
        raise ExecutorUnavailable(
            f"ComfyUI's main.py is nowhere under {cfg.paths.get('comfy_root')}")
    target = app_dir / "input" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(frame, target)


def _probe(path: Path) -> float | None:
    result = proc.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                       "-of", "csv=p=0", str(path)], check=False)
    try:
        return round(float((result.stdout or "").strip()), 3)
    except ValueError:
        return None


def director(project_dir: Path, job: dict, cfg, *, lane=None) -> str:
    """Rewrite the beats of the touched shots so the action belongs to the character."""
    folder = _workspace(project_dir, job.get("part") or "")
    project = _load(project_dir)
    look = project.data.get("look") or {}
    params = job.get("params") or {}
    log = jobs.log_path(project_dir, job)

    targets = [str(t) for t in job["targets"]]
    only = None if "all" in targets else set(_shots_from_targets(folder, targets))
    subject = params.get("subject") or look.get("subject") or "the man"
    style = params.get("style") or look.get("style") or "hand-painted cel animation"

    lane = lane or lane_service.client(cfg, log)
    hotswap.make_room(cfg, "director", lane=lane,
                      comfy=comfy_service.client(cfg, log), params=params, log=log)

    try:
        report = director_mod.rewrite(folder / "shots.json", lane=lane, subject=subject,
                                      style=style, only=only, force=True,
                                      paragraphs=director_mod.load_paragraphs(project_dir))
    finally:
        # The lane holds measured 4.9 GB of VRAM on this box (context included), which
        # competes with the renderer. Nothing needs it between text jobs.
        lane.stop()
    if report["problems"]:
        bad = ", ".join(str(k) for k in sorted(report["problems"]))
        raise ExecutorUnavailable(
            f"the director could not fix shots {bad}; their beats were kept")
    grounded = report.get("grounding") or {}
    thin = [str(k) for k, v in grounded.items()
            if v.split("/")[0] == "0"]
    note = f"; no shared wording in shots {', '.join(sorted(thin))}" if thin else ""
    return f"director: {report['changed']} shot(s) rewritten{note}"


def storyboard(project_dir: Path, job: dict, cfg, *, lane=None) -> str:
    """Cut a part's paragraphs into shots and paint their beats: a new shots.json.

    The server records the part's workspace when the job is queued (inside the project,
    `parts/<part>/`, for a part that had none), because only the server writes
    project.json; this only creates the folder and its shots.json. A part that already
    has shots is refused unless the job says `force`; then the old file is backed up
    first, as the Director does.
    """
    project_dir = Path(project_dir)
    project = _load(project_dir)
    part_id = job.get("part") or ""
    part = next((p for p in project.data.get("parts", []) if p.get("id") == part_id), None)
    if part is None:
        raise ExecutorUnavailable(f"no part {part_id} in this project")
    params = job.get("params") or {}
    look = project.data.get("look") or {}
    subject = params.get("subject") or look.get("subject") or "the man"
    style = params.get("style") or look.get("style") or "hand-painted cel animation"

    raw = (project.data.get("workspaces") or {}).get(part_id)
    if not raw:
        raise ExecutorUnavailable(f"part {part_id} has no workspace recorded; queue the "
                                  "storyboard from the app")
    folder = workspace.resolve(project_dir, raw)
    inside = folder.resolve().is_relative_to(project_dir.resolve())
    if not folder.exists() and not inside:
        raise ExecutorUnavailable(f"the attached folder is missing: {folder}; attach it "
                                  "again from where it is now")
    shots_path = shotfile.path_in(folder)
    if shots_path.exists() and not params.get("force"):
        raise ExecutorUnavailable(
            f"part {part_id} already has shots; queue it with force to replace them "
            "(the old file is backed up)")

    paragraphs = director_mod.load_paragraphs(project_dir)
    numbers = [n for n in range(int(part["from"]), int(part["to"]) + 1) if n in paragraphs]
    settings = project.data.get("storyboard") or {}
    choice = str(params.get("writer") or settings.get("writer") or "local")
    log = jobs.log_path(project_dir, job)
    if choice not in ("", "local"):
        lane = None
    if choice in ("", "local"):
        # Only the local writer needs the card; Claude leaves Comfy running.
        lane = lane or lane_service.client(cfg, log)
        hotswap.make_room(cfg, "storyboard", lane=lane,
                          comfy=comfy_service.client(cfg, log), params=params, log=log)
    try:
        writer = writers.choose(choice, lane=lane, model_path=cfg.paths.get("lane_model"),
                                claude_model=params.get("model") or settings.get("model"),
                                effort=params.get("effort") or settings.get("effort")
                                or "medium")
        shots, report = storyboard_mod.storyboard(
            paragraphs, numbers, writer=writer, subject=subject, style=style,
            brief_text=(project.data.get("prompts") or {}).get("storyboard"))
    except (storyboard_mod.StoryboardError, writers.WriterError) as exc:
        raise ExecutorUnavailable(str(exc)) from exc
    finally:
        if lane is not None:
            lane.stop()
    _abort_if_cancelled(project_dir, job["id"])

    if shots_path.exists():
        director_mod.backup(shots_path)

        def replace_all(current):
            current[:] = shots
        shotfile.update(shots_path, replace_all)
    else:
        shotfile.create(shots_path, shots)

    words = report["narration_words"]
    note = "; it needed one correction" if report["corrected"] else ""
    return (f"storyboard by {report['writer']}: {report['shots']} shot(s), narration "
            f"{words[0]}-{words[1]} words a shot{note}")


def assemble(project_dir: Path, job: dict, cfg) -> str:
    """Cut the part's film from what is on disk, honouring takes.json and edits.json."""
    folder = _workspace(project_dir, job.get("part") or "")
    out = folder / f"{folder.name}.mp4"
    log = jobs.log_path(project_dir, job)
    _run_child([sys.executable, "-m", "opsis.pipeline.assemble",
                str(folder / "shots.json"), str(folder / "frames"),
                str(folder / "audio"), str(out), str(folder / "motion")],
               project_dir, job, log)
    return f"assembled {out.name}"


def continuity(project_dir: Path, job: dict, cfg, *, lane=None) -> str:
    """Extract facts, then judge this part's beats against everything before them.

    Runs on the CPU plus the Qwen lane; no Comfy, no GPU context, no render. Facts
    for every attached part up to the target are re-extracted first, so a chapter
    checked for the first time still has the whole book behind it.
    """
    folder = _workspace(project_dir, job.get("part") or "")
    project = _load(project_dir)
    part_id = str(job.get("part") or "")
    part = next((p for p in project.data.get("parts") or [] if p["id"] == part_id), None)
    if part is None:
        raise ExecutorUnavailable(f"no such part in this project: {part_id}")
    params = job.get("params") or {}
    chapter = str(part["chapter"])
    shots = _shots(folder)
    look = project.data.get("look") or {}
    subject = str(params.get("subject") or look.get("subject") or "").strip()
    characters = [subject] if subject else []

    parts = project.data.get("parts") or []
    order = continuity_mod.order_key(parts)
    if part_id not in order:
        raise ExecutorUnavailable(f"part {part_id} is not in the project's part plan")
    limit = _clamp(params.get("retrieve"), continuity_mod.DEFAULT_RETRIEVAL, 3, 20)

    # Facts first, for every attached part at or before this one.
    for candidate in parts:
        candidate_id = str(candidate.get("id") or "")
        if candidate_id not in order or order[candidate_id] > order[part_id]:
            continue
        candidate_folder = workspace.workspace_for(project, candidate_id)
        if candidate_folder is None or not (candidate_folder / "shots.json").exists():
            continue
        facts = continuity_mod.extract(
            _shots(candidate_folder), chapter=str(candidate["chapter"]),
            part=candidate_id, characters=characters)
        continuity_mod.replace_part_facts(
            project_dir, chapter=str(candidate["chapter"]), part=candidate_id,
            facts=facts, workspace=str(candidate_folder))

    all_facts = continuity_mod.all_facts(project_dir)
    only = _continuity_shots(job["targets"])

    log = jobs.log_path(project_dir, job)
    lane = lane or lane_service.client(cfg, log)
    try:
        lane.ensure()
    except lane_service.LaneError as exc:
        raise ExecutorUnavailable(
            "the storyboard lane on 8091 is not available, so no beat can be judged. "
            "Check llama_server and lane_model in config (docs/models.md) and that "
            f"nothing else holds the port: {exc}"
        ) from exc

    continuity_mod.ensure_part(project_dir, part_id, chapter=chapter,
                               workspace=str(folder))
    force = bool(params.get("force"))
    checked = skipped = errors = found = 0
    first_error = ""
    beats = continuity_mod.part_report(project_dir, part_id).get("beats") or {}

    for shot in sorted(shots, key=lambda s: int(s.get("i", 0))):
        shot_i = int(shot["i"])
        if only is not None and shot_i not in only:
            continue
        for k in range(len(shot.get("beats") or [])):
            text = _beat_text(shot, k)
            if not str(text).strip():
                continue
            target = f"{shot_i:02d}_{k}"
            _abort_if_cancelled(project_dir, job["id"])
            existing = beats.get(target) or {}
            # A beat the lane could not answer is retried; a judged one is kept.
            if existing and existing.get("state") != "error" and not force:
                skipped += 1
                continue
            position = (order[part_id][0], order[part_id][1], shot_i, k)
            retrieved = continuity_mod.retrieve(text, all_facts, position=position,
                                                order=order, limit=limit)
            if not retrieved:
                continuity_mod.record_beat(project_dir, part_id, target, [])
                checked += 1
                continue
            prior = [fact for _score, fact in retrieved]
            try:
                parsed = continuity_mod.judge(text, prior, lane)
            except lane_service.LaneError as exc:
                if not first_error:
                    first_error = f"{target}: {exc}"
                errors += 1
                continuity_mod.record_beat(project_dir, part_id, target, [],
                                           error=str(exc))
                continue
            made = continuity_mod.make_findings(parsed, chapter=chapter, part=part_id,
                                                shot=shot_i, beat=k, target=target)
            continuity_mod.record_beat(project_dir, part_id, target, made)
            checked += 1
            found += len(made)

    if errors and not checked:
        raise ExecutorUnavailable(
            f"the storyboard lane answered none of the {errors} beat(s) it was asked "
            f"about; first failure: {first_error}")

    detail = f"continuity: {found} finding(s) across {checked} beat(s)"
    if skipped:
        detail += f", {skipped} already checked"
    if errors:
        detail += f", {errors} beat(s) the lane did not answer"
    return detail


def _clamp(value, fallback: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return fallback


def _continuity_shots(targets: list[str]) -> set[int] | None:
    """None means every shot; otherwise the shot numbers named by the job."""
    cleaned = [str(t) for t in targets if str(t).strip()]
    if not cleaned or any(t.lower() == "all" for t in cleaned):
        return None
    shots = set()
    for target in cleaned:
        head = target.split("_")[0]
        try:
            shots.add(int(head))
        except ValueError as exc:
            raise ExecutorUnavailable(
                f"a continuity job targets shots or 'all', not {target!r}") from exc
    return shots


def _abort_if_cancelled(project_dir: Path, job_id: str) -> None:
    try:
        state = jobs.load(project_dir, job_id).get("state")
    except (FileNotFoundError, OSError, ValueError):
        return
    if state == "cancelled":
        raise jobs.Cancelled(f"job {job_id} was cancelled; stopping between beats")


EXECUTORS = {
    "storyboard": storyboard,
    "keyframes": keyframes,
    "motion": motion,
    "voice": voice,
    "assemble": assemble,
    "director": director,
    "continuity": continuity,
}


def build(cfg):
    """The executor the worker runs: one callable dispatching on job kind."""
    def execute(project_dir: Path, job: dict, _cfg=cfg):
        kind = job.get("kind")
        handler = EXECUTORS.get(kind)
        if handler is None:
            raise ExecutorUnavailable(f"unknown job kind: {kind}")
        return handler(project_dir, job, cfg)
    return execute
