"""Wan 2.2 TI2V-5B — one transformer, ComfyUI's core nodes, no A14B high/low pair.

A14B splits into a high-noise and a low-noise model and runs two samplers; the 5B
is a single model, so the graph is one KSampler and roughly half the weights. That
is the point: on a shared card it costs less VRAM, and it is quantised (GGUF) so the
file is 3.2 GB instead of 6.7.

The node names are Comfy-core (plus the GGUF loader); `required_nodes()` lists what
must exist before a render, and the executor checks them, so a missing custom node
reads as a sentence instead of an opaque 400 from `/prompt`.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Ti2vConfig:
    unet: str = "Wan2.2-TI2V-5B-Q4_K_M.gguf"
    loader: str = "UnetLoaderGGUF"      # "UNETLoader" if a safetensors build is used
    text_encoder: str = "umt5-xxl-encoder-Q4_K_M.gguf"
    text_loader: str = "CLIPLoaderGGUF"  # "CLIPLoader" for the fp8 safetensors build
    vae: str = "wan2.2_vae.safetensors"
    width: int = 832
    height: int = 480
    frames: int = 97            # 4n+1; 97 = 6.06 s at 16 fps
    steps: int = 20             # the 5B has no 4-step distill of its own
    cfg: float = 5.0
    shift: float = 8.0
    sampler: str = "uni_pc"
    scheduler: str = "simple"
    fps: int = 16
    negative: str = (
        "static, worst quality, blurry, text, watermark, extra hands, extra arms, "
        "disembodied hand, a second person, someone entering frame, cropped limb"
    )


def required_nodes(config: Ti2vConfig | None = None) -> list[str]:
    config = config or Ti2vConfig()
    return [config.loader, config.text_loader, "ModelSamplingSD3", "VAELoader",
            "CLIPTextEncode", "LoadImage", "WanImageToVideo", "KSampler",
            "VAEDecode", "VHS_VideoCombine"]


def build(config: Ti2vConfig, *, image: str, prompt: str, seed: int,
          prefix: str) -> dict:
    """The prompt graph. `image` is a file name inside ComfyUI's input folder."""
    return {
        "1": {"class_type": config.loader, "inputs": {"unet_name": config.unet}},
        "2": {"class_type": "ModelSamplingSD3",
              "inputs": {"model": ["1", 0], "shift": config.shift}},
        "3": {"class_type": config.text_loader,
              "inputs": {"clip_name": config.text_encoder, "type": "wan"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": config.vae}},
        "5": {"class_type": "CLIPTextEncode",
              "inputs": {"clip": ["3", 0], "text": prompt}},
        "6": {"class_type": "CLIPTextEncode",
              "inputs": {"clip": ["3", 0], "text": config.negative}},
        "7": {"class_type": "LoadImage", "inputs": {"image": image}},
        "8": {"class_type": "WanImageToVideo", "inputs": {
            "positive": ["5", 0], "negative": ["6", 0], "vae": ["4", 0],
            "width": config.width, "height": config.height,
            "length": config.frames, "batch_size": 1, "start_image": ["7", 0]}},
        "9": {"class_type": "KSampler", "inputs": {
            "model": ["2", 0], "positive": ["8", 0], "negative": ["8", 1],
            "latent_image": ["8", 2], "seed": seed, "steps": config.steps,
            "cfg": config.cfg, "sampler_name": config.sampler,
            "scheduler": config.scheduler, "denoise": 1.0}},
        "10": {"class_type": "VAEDecode",
               "inputs": {"samples": ["9", 0], "vae": ["4", 0]}},
        "11": {"class_type": "VHS_VideoCombine", "inputs": {
            "images": ["10", 0], "frame_rate": config.fps, "loop_count": 0,
            "filename_prefix": prefix, "format": "video/h264-mp4",
            "pix_fmt": "yuv420p", "crf": 18, "pingpong": False,
            "save_output": True}},
    }


def frames_for(seconds: float, cap: int = 97) -> int:
    """4n+1 frames covering `seconds` at 16 fps, never above the cap."""
    want = max(1.0, float(seconds))
    n = round((16 * want - 1) / 4)
    n = max(5, min((cap - 1) // 4, n))
    return 4 * n + 1
