"""Wan 2.2 A14B image-to-video graph, parameterised.

A faithful copy of the FaradayFilm wrapper's `fast` tier (Lightning 4-step LoRA,
two samplers over high/low noise, block swap) with every choice that was hardcoded
becoming an argument: model files, LoRA files, steps split, frames, block swap,
size, prompt, seed.

Nothing here talks to Comfy — it returns the graph dict; `opsis.comfy` submits it.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MotionConfig:
    high_model: str = "Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf"
    low_model: str = "Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf"
    lora_high: str = "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1__high_noise_model.safetensors"
    lora_low: str = "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1__low_noise_model.safetensors"
    vae: str = "Wan2_1_VAE_bf16.safetensors"
    text_encoder: str = "umt5-xxl-enc-fp8_e4m3fn.safetensors"
    width: int = 832
    height: int = 480
    frames: int = 97            # 4n+1 at 16 fps: 97 = 6.06 s, 129 = 8.06 s
    steps: int = 4              # the LoRA is distilled for four
    blocks_to_swap: int = 20
    shift: float = 8.0
    negative: str = (
        "static, worst quality, blurry, text, watermark, extra hands, extra arms, "
        "third arm, three hands, duplicate arms, mirrored limbs, disembodied hand, "
        "a second person, someone entering frame, cropped limb, plain white sleeve"
    )
    use_lora: bool = True
    extra: dict = field(default_factory=dict)

    @property
    def first_half(self) -> int:
        return max(1, self.steps // 2)


def build(cfg: MotionConfig, *, image: str, prompt: str, seed: int,
          prefix: str) -> dict:
    """The prompt graph. `image` is a file name inside ComfyUI's input folder."""
    split = cfg.first_half
    graph = {
        "1": {"class_type": "WanVideoModelLoader", "inputs": {
            "model": cfg.high_model, "base_precision": "fp16_fast",
            "quantization": "disabled", "load_device": "offload_device",
            "attention_mode": "sdpa"}},
        "2": {"class_type": "WanVideoModelLoader", "inputs": {
            "model": cfg.low_model, "base_precision": "fp16_fast",
            "quantization": "disabled", "load_device": "offload_device",
            "attention_mode": "sdpa"}},
        "3": {"class_type": "WanVideoBlockSwap", "inputs": {
            "blocks_to_swap": cfg.blocks_to_swap, "offload_img_emb": False,
            "offload_txt_emb": False, "use_non_blocking": False}},
        "4": {"class_type": "WanVideoSetBlockSwap",
              "inputs": {"model": ["1", 0], "block_swap_args": ["3", 0]}},
        "5": {"class_type": "WanVideoSetBlockSwap",
              "inputs": {"model": ["2", 0], "block_swap_args": ["3", 0]}},
        "6": {"class_type": "WanVideoVAELoader",
              "inputs": {"model_name": cfg.vae, "precision": "bf16"}},
        "7": {"class_type": "LoadWanVideoT5TextEncoder",
              # The file is the fp8 build; the node's `precision` stays bf16 because
              # that is the value the proven FaradayFilm graph uses. Confirm on the
              # card whether the node accepts an fp8 precision value.
              "inputs": {"model_name": cfg.text_encoder, "precision": "bf16"}},
        "8": {"class_type": "WanVideoTextEncode", "inputs": {
            "positive_prompt": prompt, "negative_prompt": cfg.negative,
            "t5": ["7", 0], "force_offload": True}},
        "9": {"class_type": "LoadImage", "inputs": {"image": image}},
        "10": {"class_type": "WanVideoImageToVideoEncode", "inputs": {
            "width": cfg.width, "height": cfg.height, "num_frames": cfg.frames,
            "noise_aug_strength": 0.0, "start_latent_strength": 1.0,
            "end_latent_strength": 1.0, "force_offload": False,
            "vae": ["6", 0], "start_image": ["9", 0]}},
        "13": {"class_type": "WanVideoSampler", "inputs": {
            "steps": cfg.steps, "cfg": 1.0, "shift": cfg.shift, "seed": seed,
            "force_offload": True, "scheduler": "unipc", "riflex_freq_index": 0,
            "model": ["4", 0], "text_embeds": ["8", 0], "image_embeds": ["10", 0],
            "start_step": 0, "end_step": split}},
        "14": {"class_type": "WanVideoSampler", "inputs": {
            "steps": cfg.steps, "cfg": 1.0, "shift": cfg.shift, "seed": seed,
            "force_offload": True, "scheduler": "unipc", "riflex_freq_index": 0,
            "model": ["5", 0], "text_embeds": ["8", 0], "image_embeds": ["10", 0],
            "samples": ["13", 0], "start_step": split, "end_step": cfg.steps}},
        "15": {"class_type": "WanVideoDecode", "inputs": {
            "vae": ["6", 0], "samples": ["14", 0], "enable_vae_tiling": False,
            "tile_x": 128, "tile_y": 128, "tile_stride_x": 64, "tile_stride_y": 64}},
        "16": {"class_type": "VHS_VideoCombine", "inputs": {
            "frame_rate": 16, "loop": 0, "ping": "a14b", "filename_prefix": prefix,
            "format": "video/h264-mp4", "pix_fmt": "yuv420p", "crf": 18,
            "pingpong": False, "save_output": True, "loop_count": 0,
            "images": ["15", 0]}},
    }

    if cfg.use_lora:
        graph["17"] = {"class_type": "WanVideoLoraSelect", "inputs": {
            "lora": cfg.lora_high, "strength": 1.0,
            "merge_loras": False, "pre_encode": False}}
        graph["18"] = {"class_type": "WanVideoLoraSelect", "inputs": {
            "lora": cfg.lora_low, "strength": 1.0,
            "merge_loras": False, "pre_encode": False}}
        graph["19"] = {"class_type": "WanVideoSetLoRAs",
                       "inputs": {"model": ["4", 0], "lora": ["17", 0]}}
        graph["20"] = {"class_type": "WanVideoSetLoRAs",
                       "inputs": {"model": ["5", 0], "lora": ["18", 0]}}
        graph["13"]["inputs"]["model"] = ["19", 0]
        graph["14"]["inputs"]["model"] = ["20", 0]

    return graph


def models_for(quant: str) -> tuple[str, str]:
    """The two file names for a quant suffix, e.g. 'Q3_K_M'."""
    suffix = quant if quant.startswith("Q") else f"Q{quant}"
    return (f"Wan2.2-I2V-A14B-HighNoise-{suffix}.gguf",
            f"Wan2.2-I2V-A14B-LowNoise-{suffix}.gguf")


def motion_prompt(style: str, subject: str, action: str, identity: str = "") -> str:
    """Compose the motion prompt so the action belongs to the one character.

    A beat like "a hand adjusts a copper loop" names a body part, not a person, and
    the model obliges by growing a hand in from off-frame — the sleeve of a stranger
    who is in no other frame. Naming the character and saying the action is his own
    keeps the figure intact; the negative prompt forbids the extra limbs.

    Extra arms are the other failure: a beat that names two things being touched at
    once invites a third hand, so the prompt asks for one gesture and keeps both
    arms attached.
    """
    who = subject.strip() or "the man"
    parts = [p for p in (identity, style) if p.strip()]
    body = ". ".join(parts) if parts else "hand-painted cel animation"
    return (f"{body}. {who} is the only person in frame. He has exactly two arms, both "
            f"attached at the shoulders and visible in frame, and he performs one "
            f"gesture with his own hands; nobody else enters the frame. "
            f"ACTION: {action.strip()[:180]}")


def frames_for(seconds: float, cap: int = 97) -> int:
    """4n+1 frames that cover `seconds` at 16 fps, never above the model's cap."""
    want = max(1.0, float(seconds))
    n = round((16 * want - 1) / 4)
    n = max(5, min((cap - 1) // 4, n))
    return 4 * n + 1
