"""On-device OCR through Windows.Media.Ocr (`winsdk`).

No model download, no GPU, no extra binary: it reads with the language packs
Windows already has. Ported from Rhapsode's `murmur/ocr.py` Windows backend, which
is the same engine behind Snipping Tool's "copy text".

Public surface:
    available() -> bool
    backend_name() -> str
    recognize_bytes(data) -> str       raises OCRUnavailable
"""
from __future__ import annotations

import io
import re
import sys
import threading

MAX_DIMENSION_CACHE: dict[str, int] = {}


class OCRUnavailable(RuntimeError):
    """Windows has no OCR language pack, or winsdk is missing."""


def _engine():
    from winsdk.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise OCRUnavailable(
            "Windows has no OCR language pack installed "
            "(Settings > Time & language > Language & region)."
        )
    return engine


def available() -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        _engine()
        return True
    except Exception:
        return False


def backend_name() -> str:
    return "windows" if available() else "none"


def _prepare(data: bytes) -> bytes:
    """Scale past the engine's limit; OCR does not need that detail."""
    from winsdk.windows.media.ocr import OcrEngine

    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            limit = OcrEngine.max_image_dimension
            MAX_DIMENSION_CACHE["limit"] = limit
            if max(image.size) <= limit:
                return data
            ratio = limit / max(image.size)
            size = (max(1, int(image.width * ratio)), max(1, int(image.height * ratio)))
            buffer = io.BytesIO()
            image.convert("RGB").resize(size, Image.LANCZOS).save(buffer, format="PNG")
            return buffer.getvalue()
    except Exception:
        return data


def _lines(data: bytes):
    import asyncio

    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    engine = _engine()

    async def recognise():
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(_prepare(data))
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        result = await engine.recognize_async(bitmap)
        return [[word.text for word in line.words] for line in result.lines]

    # Called from a server thread where asyncio.run() refuses to start; a private
    # loop on its own thread works from any thread.
    outcome: dict = {}

    def runner() -> None:
        loop = asyncio.new_event_loop()
        try:
            outcome["value"] = loop.run_until_complete(recognise())
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            outcome["error"] = exc
        finally:
            loop.close()

    thread = threading.Thread(target=runner, name="windows-ocr", daemon=True)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value", [])


def recognize_bytes(data: bytes) -> str:
    """Read text out of an image (PNG/JPEG bytes). Raises OCRUnavailable."""
    if not data:
        return ""
    try:
        lines = _lines(data)
    except OCRUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - one error type for the caller
        raise OCRUnavailable(f"Windows OCR could not read the image: {exc}") from exc

    text = "\n".join(" ".join(words).strip() for words in lines if words)
    return re.sub(r"(\w)-\n(\w)", r"\1\2", text)
