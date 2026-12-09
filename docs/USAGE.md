# Using Opsis

## 1. Make a project

Open the app (`.\launch.ps1`) or the browser at the port it prints.

- **Drop a book** on the drop zone, or click to choose one. PDF, EPUB, DOCX, RTF, MD,
  HTML, TXT and images (scans go through on-device OCR) all work.
- **Or paste text**, **or give a link** — the link's article text is extracted; private
  and loopback addresses are refused.
- **Paragraphs per part** decides the unit that gets rendered. 13 is the proven size
  (22 shots, 52 beats, 412.8 s on the timeline). You can change it later; parts are re-planned, and
  anything that already has rendered work needs `force`.

A project folder appears under `%LOCALAPPDATA%\Opsis\projects\<slug>\` with the source
text, `chapters.json` and its parts.

## 2. Attach a workspace

A part needs somewhere to render. Either render one (later milestones) or attach an
existing workspace — a folder containing `shots.json`:

1. Open the project.
2. In **Attach a workspace**, paste the folder and pick the part.
3. `Attach`. The part's row gains an **open** button.

The one proven workspace is `ch01_1-13` on the author's machine
(`C:\Apps\FaradayFilm\batch\ch01_1-13`); no workspace ships with the repository.

## 3. The cockpit

```
← project   Project — ch01 ¶1–13                       [ Regenerate motion ] [ Keyframes ] [ Voice ] [ Assemble ]  worker: running
           22 shots · 52 beats · 412.8s · 5 without a clip · 25 stretched · film 100 MB
─────────────────────────────────────────────────────────────────────────────────
│ player (the film, or the clip under the selection) │ takes grid          │
│                                                     │ wanted / clip / …   │
├─────────────────────────────────────────────────────┤ beat text           │
│ 00:00    01:00    02:00    03:00    04:00    05:00   │                    │
│ [ s01b0 ][ s01b1 ][ s02b0 ][ s03b0 ][ s03b1 ][ … ]   │                    │
└─────────────────────────────────────────────────────┴────────────────────┘
```

- Each block is one beat, as wide as the beat really is. Hatched means no clip yet.
- A block's bottom edge carries the last job's state: amber queued, blue running, green
  done, red failed.
- Click a block to select it; **shift-click** another to select the span between them.
- The pane on the right shows the **takes** for the selected beat (click one to make it
  current), then the beat's numbers — wanted seconds, clip, clip length, handling,
  keyframe, camera — then the beat's own text.
- `▸` collapses the pane to a 46 px rail.

### Keys

| key | does |
|---|---|
| `←` `→` or `,` `.` | previous / next beat |
| `space` | play or pause the player |

### What the details mean

| label | meaning |
|---|---|
| wanted | seconds this beat occupies on screen, derived from the narration's pauses |
| clip | the file that will play — the current take |
| handling | `fits`, `×N slow` (≤1.9×), `×N ping-pong` (>1.9×), `no clip` (still + camera move) |
| keyframe | whether a still exists for this beat |

## 4. Ask for a render

1. Select a span of beats.
2. Choose **Regenerate motion**, **Keyframes** or **Voice**.
   - motion targets the selected beats; one take is added per beat and becomes current
   - keyframes re-render the stills for the shots those beats belong to, archiving the
     previous frame
   - voice re-synthesises narration for those **shots** — the whole shot re-times, and
     the timeline recomputes from the new WAV
3. **Assemble** cuts the film from whatever is on disk, honouring the current takes and
   `edits.json`.

Jobs need the worker. Start it once per session:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_worker_task.ps1
```

The pill in the cockpit says `worker: running` when it is alive (it reads a heartbeat
younger than 20 seconds). Nothing renders while it says `worker: off`; jobs simply wait
in the queue, which is safe.

## 5. Files worth knowing

| path | what |
|---|---|
| `%LOCALAPPDATA%\Opsis\config.json` | every interpreter and model path |
| `%LOCALAPPDATA%\Opsis\worker.json` | the worker heartbeat |
| `%LOCALAPPDATA%\Opsis\worker.log` | the worker's own output |
| `<project>\jobs\<id>.log` | one log per job |
| `<workspace>\takes.json` | which take each beat plays |
| `<workspace>\edits.json` | per-beat handling and trims |
| `<workspace>\frames\archive\` | keyframes that have been replaced |

## 6. When something goes wrong

- **`worker: off`** — start the task; check `worker.log`.
- **A job failed** — open its log; `detail` on the job record is the one-line reason
  (`no keyframe … render keyframes first`, `klein_python is missing`, …).
- **The film ignores a take** — re-assemble; the film is a snapshot and does not change
  when a take does.
- **"not installed" in the header** — a path in `config.json` moved. The health strip
  names it.
