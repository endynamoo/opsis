# Models: what runs, at what precision, under what licence

Every asset Opsis renders with, so a build can be shipped without a licensing
surprise. Weights are **not bundled** with the app — they are downloaded — but
each one must have a declared licence that permits redistribution and commercial
use, and we record the source and the hash we verified.

Re-check a machine's assets with `tools/model_audit.py` (prints the table below
for files actually present).

## The stack

| role | file | size | source | licence |
|---|---|---|---|---|
| motion DiT (high + low noise) | `Wan2.2-I2V-A14B-{High,Low}Noise-Q4_K_M.gguf` | 8.99 GB each | `QuantStack/Wan2.2-I2V-A14B-GGUF` | **Apache-2.0** |
| 4-step distill LoRA (high + low) | `…Seko-V1__{high,low}_noise_model.safetensors` | 1.14 GB each | `lightx2v/Wan2.2-Lightning` | **Apache-2.0** |
| text encoder | `umt5-xxl-enc-fp8_e4m3fn.safetensors` | 6.27 GB | `Kijai/WanVideo_comfy` | **not declared** (upstream umt5-xxl is Apache-2.0) |
| VAE (A14B path) | `Wan2_1_VAE_bf16.safetensors` | 0.24 GB | `Kijai/WanVideo_comfy` | **not declared** (upstream is Apache-2.0) |
| keyframes | `FLUX.2-klein-4B` bf16 (14.9 GB resident) or the q4 GGUF (2.43 GB, ~5 GB peak) | 8 / 2.4 GB | `black-forest-labs/FLUX.2-klein-4B`, `unsloth/FLUX.2-klein-4B-GGUF` | **Apache-2.0** |
| storyboard lane | Qwen3-4B-Instruct GGUF | 2.5 GB | `lmstudio-community/Qwen3-4B-Instruct-2507-GGUF` | **Apache-2.0** |
| narration | Chatterbox-Turbo | — | local spike venv | **not yet recorded** (`docs/licenses.md` does not cover it; a known gap) |

### Provenance we verified

The 4-step LoRA on disk is **byte-identical** to the file `lightx2v/Wan2.2-Lightning`
serves (a reupload with no licence exists under another account — we do not depend on it):

```
high_noise_model.safetensors  1226977424  d176c808d6fc461999b68e321efcb7501b20b8c3797523ed0df14f7d1deff11e
low_noise_model.safetensors   1226977424  024f21de095bc8fad9809ded3e9e49a2e170dcf27075da8145ba7d60d8aab7f9
```

### Known gap

`Kijai/WanVideo_comfy` declares no licence in its metadata. The bytes are
conversions of Apache-2.0 upstream models (Google's umt5-xxl, Wan's VAE), but a
shipping audit wants a declaration, not an inference. The replacement path is
`Comfy-Org/Wan_2.2_ComfyUI_Repackaged` (Apache-2.0, `umt5_xxl_fp8_e4m3fn_scaled.safetensors`
+ `wan_2.1_vae.safetensors`) — but those files are in Comfy-core layout and need
`CLIPLoader(type=wan)` instead of Kijai's `LoadWanVideoT5TextEncoder`. That is a
graph change, so it rides with the M4 wrapper work rather than being forced now.

## Quantisation ladder (A14B, per half)

From the QuantStack repo; both halves must exist on disk, one is resident at a time.

| quant | GB/half | both | machine that can carry it |
|---|---|---|---|
| Q2_K | 4.94 | 9.9 | 8 GB VRAM, 32 GB RAM, 480p, short clips |
| Q3_K_S | 6.07 | 12.1 | 8–10 GB |
| Q3_K_M | 6.68 | 13.4 | 10–12 GB |
| Q4_0 / Q4_K_S | 7.97 / 8.15 | 16.0 / 16.3 | 12 GB |
| **Q4_K_M (current)** | 8.99 | 18.0 | 12–16 GB |
| Q5_K_M | 10.05 | 20.1 | 16 GB with block swap |
| Q6_K | 11.18 | 22.4 | 16 GB, tight |
| Q8_0 | 14.35 | 28.7 | 24 GB+ |

Measured on the RX 9070 XT (16 GB), 832×480, 97 frames, 6 steps, `blocks_to_swap=20`:
**peak 10.92 GB allocated / 11.27 GB reserved**. Read that line out of
`comfy/server_*.log` after any configuration change — it is the only honest measure.

Smaller quant is not automatically faster: the resident part shrinks, but every
swapped block still crosses PCIe each step. Sizing down only pays when you also
**lower `blocks_to_swap`** so the smaller model fits more completely.

## Efficiency workflow (in order of value)

1. **4 steps, not 6** — the LoRA is distilled for 4 (2 high + 2 low). ~30% off every render, no download.
2. **fp8 text encoder** — 10.58 GB → 6.27 GB at the encode peak. Already on disk.
3. **Right model for the job** — Wan 2.2 **TI2V-5B** looked 2–3× cheaper on paper; on this card it was slower and heavier, and its route has been removed (see below).
4. **Quant down to fit** — Q3_K_M + `blocks_to_swap` 12–16, not Q4_K_M + 20. Expect a modest gain, not a doubling.
5. **Frames/resolution last** — 97 frames at 832×480 is already the low end for this model; going lower costs visible quality.

**What the code does today** — `opsis/pipeline/a14b.py` defaults: 4 steps (2 + 2),
97 frames, `blocks_to_swap=20`, LoRA on, the fp8 text-encoder file with the loader's
`precision` left at `bf16` (the proven value — see the open question in
[STATUS.md](STATUS.md)). Every one of those is a `MotionConfig` field or a job `params`
entry, so the benchmark matrix below is a parameter change, not a code change.

## Measured on the author's machine

RX 9070 XT, 16 GB, ROCm 7.14. Peak is Comfy's own line
(`[Sampling] Max allocated memory`), wall time is the job's start-to-finish.

| run | settings | peak | wall | outcome |
|---|---|---|---|---|
| Q4_K_M (the proven FaradayFilm wrapper) | 97 f, 6 steps, swap 20 | 10.92 GB | 7–9 min | clip |
| Q4_K_M, first Opsis probe | 81 f, 4 steps, **swap 30** | 13.5 GB | 19+ min | no clip — abandoned |
| **Q3_K_M, Opsis probe** | 49 f, 4 steps, swap 20 | **7.14 GB** | **4.2 min** | **clip: 3.08 s, 1024×576, 2.0 MB** |

Two lessons with numbers behind them:

- **`blocks_to_swap=30` is not a memory lever.** It used 4 GB *more* than swap 20 and
  never finished in 19 minutes. Applying the LoRA after the swap re-materialises weights;
  the swap does not save what it looks like it saves.
- **Quant is the lever that works.** Q3_K_M at 49 frames peaks at 7.14 GB — the same
  clip class as Q4 at 97 frames used 10.92 GB of a 15.92 GB card.

## TI2V-5B, measured and rejected (2026-11-17)

The 5B was fetched as a small-card option: one transformer, 3.20 GB at Q4_K_M,
no high/low pair. It is *not* smaller or faster in practice on this box:

| configuration | peak VRAM | time, one 49-frame beat |
|---|---|---|
| A14B Q3_K_M, 4 steps (kept) | 7.1 GB | 4.2 min |
| 5B Q4, fp8 text encoder, 8 steps | 11.1 GB | >13 min, stopped |
| 5B Q4, fp8 encoder, 20 steps | — | >15 min, stopped |
| 5B Q4, **Q4 text encoder** (CLIPLoaderGGUF), 8 steps | 9.8 GB | **62 s/step** → ~14 min |

Two reasons it loses here:

- Comfy-core keeps the text encoder resident (6.27 GB fp8, or 3.40 GB as a Q4 GGUF);
  Kijai's A14B wrapper offloads it. Quantising the encoder saved only ~1.3 GB of peak,
  not the 2.9 GB the file size suggests — dequant buffers eat the difference.
- **62 s per step** against roughly 15 s per step for A14B at the same size on this
  ROCm build. The 5B has no 4-step distill LoRA published (LightX2V covers A14B only),
  so it needs 8–20 steps where A14B needs 4.

The code path was removed (`opsis/pipeline/ti2v.py` and its tests); a job that asks
for `model: ti2v5b` is refused. A14B Q3_K_M is the one motion model. If a 5B distill
appears or the driver's kernels improve, the graph is in git history to start from.

## Sharing the card

Budget on a 15.92 GB card with Rhapsode's `fluxgen --serve` beside us:

| occupant | GB |
|---|---|
| Opsis motion, Q3_K_M, 49–81 f, swap 20 | 7.1 |
| Rhapsode `fluxgen --serve` | 5.2 |
| `llama-server` (storyboard lane) | 1.5 |
| desktop (dwm, browser, editor) | ~1.5 |
| **total** | **~15.3** — fits, with little slack |

Q4_K_M does **not** fit in that list (10.9 + 5.2 + 1.5 is already over). That is why
`config.json` defaults motion to `Q3_K_M` and 4 steps, and why a job that wants Q4 has
to ask for it explicitly.

`blocks_to_swap` was 20 in this budget, but two beats then died at the first sampling
step, so the default in `opsis/config.py` (`DEFAULT_MOTION`) is now **30**: it peaks
near 13.5 GB and rendered four beats in a row. That leaves no room for a co-tenant on
the card; a job can still pass a lower value.

## Benchmark matrix (partly run)

One clip each, same keyframe and seed:

| run | model | steps | swap | T5 | question | state |
|---|---|---|---|---|---|---|
| A | A14B Q4_K_M | 4 | 20 | fp8 | the free-wins baseline | not run |
| B | A14B Q3_K_M | 4 | 20 | fp8 | does sizing down cost quality? | **ran** (49 f, 7.14 GB, 4.2 min) |
| C | A14B Q4_K_M | 6 | 20 | fp8 | is 4 steps worse than 6? | not run |
| D | TI2V-5B | 4 | — | fp8 | the efficiency play | dropped: rejected, route removed |

Record for each: wall time, peak `max_memory` from the server log, and frames at
t=0 / mid / end for a side-by-side look.

