"""Who writes the storyboard: the local lane or Claude. Same brief, same schema.

A writer has a `name` and `write(system, conversation, schema) -> str`, the model's
JSON text. The storyboard stage holds every writer to the same brief; a writer that
cannot follow it fails the job rather than getting a softer brief.

Claude is opt-in per project (`storyboard.writer = "claude"` in project.json, or a
job's `writer` param): the passage leaves this machine. Credentials are the SDK's
own: `ant auth login`, or ANTHROPIC_API_KEY. Nothing here stores a key. The SDK is an
optional install (requirements-claude.txt); without it the Claude writer says so.
"""
from __future__ import annotations

from pathlib import Path

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
#: Server-side fallback on a refusal, routed by category (no model list to maintain).
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class WriterError(RuntimeError):
    pass


class LaneWriter:
    """The local storyboard lane (llama-server), held to the schema while it writes."""

    def __init__(self, lane, model_path: str | None = None):
        self.lane = lane
        self.name = f"local ({Path(model_path).stem})" if model_path else "local"

    def write(self, system: str, conversation: list[dict], schema: dict) -> str:
        return self.lane.chat([{"role": "system", "content": system}, *conversation],
                              max_tokens=8000,
                              response_format={"type": "json_schema",
                                               "json_schema": {"name": "storyboard",
                                                               "schema": schema}})


class ClaudeWriter:
    """Claude through the Messages API, with structured output."""

    def __init__(self, model: str | None = None, effort: str = "medium", client=None):
        self.model = model or DEFAULT_CLAUDE_MODEL
        self.effort = effort
        self._client = client
        self.name = f"claude ({self.model})"
        self.usage: list[dict] = []

    def client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise WriterError("the Claude writer needs the anthropic package: "
                                  "pip install -r requirements-claude.txt") from exc
            # Zero-argument client: ANTHROPIC_API_KEY, or the `ant auth login` profile.
            self._client = anthropic.Anthropic()
        return self._client

    def write(self, system: str, conversation: list[dict], schema: dict) -> str:
        client = self.client()
        try:
            response = client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=conversation,
                output_config={"effort": self.effort,
                               "format": {"type": "json_schema", "schema": schema}},
                cache_control={"type": "ephemeral"},   # the brief is byte-stable
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except Exception as exc:  # noqa: BLE001 - the SDK's errors, reported plainly
            raise WriterError(_explain(exc)) from exc
        usage = response.usage
        self.usage.append({
            "model": response.model,
            "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
            "cache_read_input_tokens": int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        })
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise WriterError(f"Claude declined this passage ({category or 'no category'})")
        if response.stop_reason == "max_tokens":
            raise WriterError("Claude ran out of room before the storyboard was complete")
        return "".join(block.text for block in response.content if block.type == "text")


def _explain(exc: Exception) -> str:
    name = type(exc).__name__
    if name == "AuthenticationError":
        return "Claude has no valid credentials here: run `ant auth login`, or set ANTHROPIC_API_KEY"
    if name == "RateLimitError":
        return "Claude is rate limited right now; try again shortly"
    if name == "APIConnectionError":
        return f"Claude could not be reached: {exc}"
    status = getattr(exc, "status_code", None)
    message = getattr(exc, "message", None) or str(exc)
    return f"Claude said {status}: {message}" if status else f"Claude failed: {message}"


def choose(name: str, *, lane=None, model_path: str | None = None,
           claude_model: str | None = None, effort: str = "medium"):
    if name == "claude":
        return ClaudeWriter(model=claude_model, effort=effort)
    if name in ("", "local", None):
        return LaneWriter(lane, model_path)
    raise WriterError(f"unknown storyboard writer: {name!r} (local or claude)")
