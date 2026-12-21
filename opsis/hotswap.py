"""One heavy model on the card at a time.

This box has 16 GB and four things that want it: the motion renderer (~8 GB),
the keyframe renderer (~5 GB), the voice model (~3 GB) and the storyboard lane
(~4.9 GB measured, context included). Two fit; three do not.

So every job kind declares what it needs and this module makes room:

    storyboard, director, continuity -> the lane up, Comfy down
    motion              -> Comfy up, the lane down
    keyframes, voice    -> both down (their own model loads inside the job)

A job can opt out with `params.hotswap = false`, and the box can opt out with
`"hotswap": false` in config.json. Nothing is imported or started here: the
clients are passed in, which is what makes this testable without a GPU.
"""
from __future__ import annotations

RULES = {
    "storyboard": {"stop": ("comfy",), "start": ("lane",)},
    "director": {"stop": ("comfy",), "start": ("lane",)},
    "continuity": {"stop": ("comfy",), "start": ("lane",)},
    "motion": {"stop": ("lane",), "start": ("comfy",)},
    "keyframes": {"stop": ("lane", "comfy"), "start": ()},
    "voice": {"stop": ("lane", "comfy"), "start": ()},
    "assemble": {"stop": (), "start": ()},
}

STAGES = {"storyboard": "text", "director": "text", "continuity": "text", "motion": "comfy",
          "keyframes": "image", "voice": "image", "assemble": "cpu"}


class HotswapError(ValueError):
    pass


def stage_for(kind: str) -> str:
    """The coarse stage for a job kind: text, comfy, image or cpu."""
    return STAGES.get(kind, "cpu")


def enabled(cfg, params: dict | None = None) -> bool:
    """Job params win over the box setting."""
    if params and "hotswap" in params:
        return bool(params["hotswap"])
    return bool(getattr(cfg, "hotswap", True))


def rule_for(kind: str) -> dict:
    stage_for(kind)                      # raises nothing; "cpu" for unknown kinds
    return RULES.get(kind, {"stop": (), "start": ()})


def make_room(cfg, kind: str, *, lane=None, comfy=None, params: dict | None = None,
              log=None) -> list[str]:
    """Stop what this job does not need, start what it does.

    Returns what was stopped, so a job record can say why it took a while.
    """
    rule = rule_for(kind)
    if not enabled(cfg, params):
        return []

    stopped: list[str] = []
    for model in rule["stop"]:
        if model == "lane" and lane is not None:
            lane.stop()
            stopped.append("lane")
        elif model == "comfy" and comfy is not None:
            if comfy.stop():
                stopped.append("comfy")
    for model in rule["start"]:
        if model == "lane" and lane is not None:
            lane.ensure()
        elif model == "comfy" and comfy is not None:
            comfy.ensure()
    if stopped and log is not None:
        _note(log, "hotswap: stopped " + ", ".join(stopped))
    return stopped


def _note(log, text: str) -> None:
    try:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except OSError:
        pass
