"""What model assets are on this machine, at what precision, under what licence.

Usage:  .venv\\Scripts\\python.exe tools\\model_audit.py

Paths default to this box's FaradayFilm install; override with FF_ROOT.
Nothing here touches the GPU.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("FF_ROOT", r"C:\Apps\FaradayFilm"))
COMFY = ROOT / "comfy"
MODELS = COMFY / "ComfyUI" / "models"
QUANTSTACK = Path.home() / ".cache/huggingface/hub/models--QuantStack--Wan2.2-I2V-A14B-GGUF"


def gguf(name: str) -> Path:
    snapshots = QUANTSTACK / "snapshots"
    if snapshots.exists():
        for entry in snapshots.iterdir():
            candidate = entry / ("HighNoise" if "High" in name else "LowNoise") / name
            if candidate.exists():
                return candidate
    return MODELS / "diffusion_models" / name


ASSETS = [
    ("motion DiT high", gguf("Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf"),
     "apache-2.0", "QuantStack/Wan2.2-I2V-A14B-GGUF"),
    ("motion DiT low", gguf("Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf"),
     "apache-2.0", "QuantStack/Wan2.2-I2V-A14B-GGUF"),
    ("4-step LoRA high", COMFY / "loras_flat"
     / "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1__high_noise_model.safetensors",
     "apache-2.0", "lightx2v/Wan2.2-Lightning"),
    ("4-step LoRA low", COMFY / "loras_flat"
     / "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1__low_noise_model.safetensors",
     "apache-2.0", "lightx2v/Wan2.2-Lightning"),
    ("text encoder", MODELS / "text_encoders" / "umt5-xxl-enc-fp8_e4m3fn.safetensors",
     "NOT DECLARED (upstream Apache-2.0)", "Kijai/WanVideo_comfy"),
    ("VAE", MODELS / "vae" / "Wan2_1_VAE_bf16.safetensors",
     "NOT DECLARED (upstream Apache-2.0)", "Kijai/WanVideo_comfy"),
]


def main() -> int:
    print(f"{'asset':18} {'present':8} {'GB':>6}  {'licence':38} source")
    for role, path, licence, source in ASSETS:
        path = Path(path)
        present = path.exists()
        size = f"{path.stat().st_size / 1073741824:.2f}" if present else "-"
        print(f"{role:18} {str(present):8} {size:>6}  {licence:38} {source}")

    missing = [role for role, path, _l, _s in ASSETS if not Path(path).exists()]
    if missing:
        print("\nmissing:", ", ".join(missing), file=sys.stderr)
    undeclared = [role for role, _p, licence, _s in ASSETS if licence.startswith("NOT")]
    if undeclared:
        print("no declared licence:", ", ".join(undeclared), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
