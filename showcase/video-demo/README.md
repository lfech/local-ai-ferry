# Loaf × Luntu workflow demo video

Generated demo video showing the Local AI Ferry (`loaf`) training workflow in Luntu:
start Luntu with `loaf run`, start the chat services from Luntu's Overview, create a project, import datasets, plan and run chained
pre-training + SFT LoRA stages, evaluate checkpoints, release a GGUF model to Ollama
and chat with it in Open WebUI.

## Deliverables

| File | Description |
| --- | --- |
| `../../data/showcase/loaf-luntu-workflow-demo.mp4` | Final video, 1920×1080, 50 fps, H.264/AAC, about 108 s |
| `../../data/showcase/loaf-luntu-workflow-demo-poster.png` | Intro poster frame |
| `../../data/showcase/loaf-luntu-workflow-demo-thumbnail.png` | 1280×720 YouTube thumbnail (PNG) |
| `../../data/showcase/loaf-luntu-workflow-demo-thumbnail.jpg` | Same thumbnail as JPEG for upload |

The final MP4 and poster are always written into the repository-level
`data/showcase/` folder (`REPO_ROOT / 'data' / 'showcase'`), which is git-ignored;
they are not stored in this source folder.

The film has two README-logo stingers built from the elements of
`docs/luntu/luntu-logo.svg`:

1. `intro` → logo elements assemble (sky, sun, waves, ferry deck/hull, chimney,
   windows, front waves, sparkle, wordmark) → `02-terminal`
2. `outro` → the same logo assembly → logo stands for 5 s → fast 0.36 s fade to black

## Scene timing

The final video uses 0.55 s crossfades between all clips. `timeline.py` holds the order and the minimum length of
each clip; a recorded scene whose actions run longer gets the length it needed (actions plus a short hold, written
into `build/recordings/manifest.json`), so no scene ends before its last highlight is readable. The soundtrack and
the assembly read the same lengths. Lengths below are from the current render.

| # | Clip | Shows | Length | Final start |
| --- | --- | --- | ---: | ---: |
| 1 | `01-intro` | Title card | 5.20 s | 0.00 s |
| 2 | `stinger` | Logo stinger (intro transition) | 4.00 s | 4.65 s |
| 3 | `02-terminal` | `loaf run` in a terminal with its real output: `Start Luntu: [ok]`, `Ready, offline:` and Luntu's URL `http://localhost:3002/luntu/` | 5.80 s | 8.10 s |
| 4 | `02b-overview` | Luntu's System Overview: Start all → confirmation → Ollama, Open WebUI, terminal, web search and the training runner run (offline) | 8.20 s | 13.35 s |
| 5 | `03-project` | New project `pcb-assistant` from the sidebar | 8.52 s | 21.00 s |
| 6 | `04-data` | Host-path upload of `pcb-corpus` (text, 18,240 rows) and `pcb-qa` (messages, 4,120 rows), sample preview | 11.68 s | 28.97 s |
| 7 | `05-plan` | Two training steps: PT LoRA on Qwen3-4B, then SFT LoRA from the result of step 1, with the estimates; Start all → step 2 waits | 11.84 s | 40.10 s |
| 8 | `06-pt` | Step 1 trains live (570 steps); best checkpoint 570, eval loss 0.91 | 8.40 s | 51.39 s |
| 9 | `07-sft` | Step 2 starts from checkpoint-570 (387 steps); best checkpoint 300, eval loss 0.63, not the last one | 9.84 s | 59.24 s |
| 10 | `08-evaluate` | Evaluate stage: all checkpoints, best overall SFT checkpoint-300 | 6.60 s | 68.53 s |
| 11 | `09-release` | Release: checkpoint-300 (best) → `qwen3-4b-pcb-assistant` (Luntu's default `<source model>-<project>` name), Q4_K_M, export job succeeds | 9.60 s | 74.58 s |
| 12 | `10-chat` | Open WebUI mock-up (`localhost:3000`): model `granite-4.0-h-350m:latest` → `qwen3-4b-pcb-assistant:latest`, question and answer | 10.76 s | 83.63 s |
| 13 | `11-outro` | Data → Train → Evaluate → Release → Chat, `loaf build`, `loaf run` | 6.80 s | 93.84 s |
| 14 | `stinger` | Logo stinger + 5 s hold + fast fade | 8.16 s | 100.09 s |

Highlight rectangles and the custom cursor are positioned from Playwright element
bounding boxes, which already include iframe scale and app zoom, so overlays stay
aligned in both zoomed and unzoomed shots. The app scene is clipped below the top bar
and above the caption, so a zoomed Luntu window never covers them.

## How it is generated

- **Stage** (`stage/`): a 1920×1080 HTML presentation with intro, stinger, terminal,
  Open WebUI chat mock-up and outro scenes. App scenes embed the real, current Luntu web UI in an iframe
  and drive it with Playwright at 1440×810, scaled into the stage.
- **Mock backend** (`mock/`): `server-demo.mjs` and `system.mjs` are copies of the current
  `python-package/src/loaf/data/docker/luntu/web/mock/server.mjs` and `system.mjs`; the demo changes in
  `server-demo.mjs` are marked `DEMO:` (demo fixtures, a training stream that finishes in a few seconds with the
  planned step counts, demo checkpoints, faster export phases, PCB dataset uploads and samples, idle GPU until a
  step runs, the default export name from the base model of a chain as app.py derives it).
  `fixtures-demo.json` is the current `fixtures.json` with empty research data, offline mode, the chat services and
  the training runner stopped, secrets already encrypted (no seal dialog or banner), only the shipped Granite chat model
  (222 MB) and the image sizes of `config/luntu.ini` (Ollama cuda13 1.34 GB, Open WebUI slim 610 MB, MS-SWIFT
  cuda 26.4 GB). When the Luntu mock changes its routes or answer shapes, copy `server.mjs`/`system.mjs` again and
  re-apply the `DEMO:` changes.
- **Luntu web build**: `demo_env.py` copies `python-package/src/loaf/data/docker/luntu/web` into
  `.work/luntu-web` and builds it with Vite whenever the source changed (stamp file `.demo-source-stamp`;
  `LOAF_DEMO_REBUILD=1` forces a build). `npm ci` runs only when `node_modules` is missing.
- **Recording** (`record_demo.py`): records each scene as 1920×1080 WebM with
  Playwright video, including cursor moves, zooms, highlights and dataset preview.
  The intro, stinger and outro are pure CSS animation and are rendered frame by frame at 50 fps instead
  (fake page clock, paused CSS animations set to each frame's time, one screenshot per frame), because a live
  recording drops frames on their large blurred gradients.
  `python record_demo.py 02-terminal 10-chat` records only the named scenes and merges them into the
  manifest; app scenes build on the mock state of the scenes before them (record `02b-overview` … up to the scene).
- **Soundtrack** (`make_audio.py`): an original, numpy-only ambient score (no third-party audio) that follows a
  five-phase arc over the scenes of `timeline.py`, blending over about 3 s around the scene cut where a phase changes:
  1. Exposition (intro, logo, terminal, Overview): sparse dark pad on C, long chords, a slow bass note.
  2. Rising action (project, data, plan): moving harmony (C–Am–F–G), a brighter pad, soft arpeggio and light pulse.
  3. Climax (PT and SFT training): fullest texture, rhythmic pulse, a second arpeggio voice and a wider stereo image,
     building up to the best checkpoint at the end of SFT.
  4. Falling action (evaluate, release): layers thin out, a cadence (F–G–Em–Am … F–Gsus) resolves into C.
  5. Resolution (chat, outro, final logo): back on the tonic, warm and wide, a final chime on the logo hold.

  Scene cuts get a soft kalimba-like pluck in the current chord plus a short pure-tone swell instead of a noise
  swoosh; the stingers keep their chimes. The mix is normalized to -16 LUFS integrated (BS.1770 gating, computed in
  numpy); `python make_audio.py --preview` also writes a 30 s preview around the phase 2→3 change to
  `data/showcase/soundtrack-preview.wav`.
- **Assembly** (`build_video.py`): trims/normalizes clips, chains xfade crossfades,
  applies the fast final fade, muxes AAC audio and writes the poster. A Windows `ffmpeg.exe` under WSL gets
  Windows paths (`wslpath -w`).

The terminal shows the real output format of `loaf run` (`cli.py`: status line `Start Luntu: [ok]`, `print_ready`,
the hint to `loaf run all`); plain `loaf run` starts only Luntu. Training/export progress is accelerated by the demo
mock server. The Open WebUI chat scene is a stage mock-up.

## Open WebUI branding

Open WebUI's license keeps its branding: the name "Open WebUI" and its logo must stay visible and unaltered
(see `stage/assets/open-webui/BRANDING.md`, copied from the image, and https://docs.openwebui.com/license/,
referenced in the repository's `THIRD_PARTY_NOTICES.txt`). The chat mock-up therefore shows the real logo, not a
drawn substitute:

- `stage/assets/open-webui/favicon.png`, `logo.png` and `BRANDING.md` are copied unaltered from
  `/app/build/static/` of the local `loaf/open-webui:latest` image (Open WebUI 0.13.4-slim), without running it:
  `c=$(docker create loaf/open-webui:latest); docker cp $c:/app/build/static/favicon.png .; docker rm $c`.
- The logo appears where Open WebUI itself shows it: next to the name "Open WebUI" in the sidebar, as the model
  avatar on the empty chat, in the model menu and beside each answer. The outro's Chat step and the thumbnail's
  Open WebUI chip show it too. It is only scaled, never recolored, cropped or redrawn.
- The image carries no `/app/LICENSE` file; the terms are the ones linked above.

## Prerequisites

- Python 3.10+ with `pip install -r requirements.txt` (Playwright, numpy)
- Playwright Chromium (`python -m playwright install chromium` plus required system
  libraries), or run the Playwright scripts in a Playwright Python image with `--network host`
- Node.js (`NODE_BIN`; Playwright's bundled `driver/node` runs the mock server) and npm only when
  `.work/luntu-web/node_modules` is missing
- FFmpeg + ffprobe 6.1 or newer with `xfade`, `libx264` and AAC (`FFMPEG` / `FFPROBE`
  environment variables, or on `PATH`)
- Fonts used by the render: Segoe UI (`segoeui.ttf`, `seguisb.ttf`, `segoeuib.ttf`),
  Consolas Bold (`consolab.ttf`) and Cascadia Mono (`CascadiaMono.ttf`). Font binaries
  are not committed. `prepare_assets.py` copies them from `LOAF_FONT_SOURCE`
  (default `/mnt/c/Windows/Fonts`) into `stage/fonts/` (git-ignored).

## Regenerate

From this folder:

```bash
python prepare_assets.py
python record_demo.py
python make_audio.py
FFMPEG=/path/to/ffmpeg FFPROBE=/path/to/ffprobe python build_video.py
python make_thumbnail.py
python make_channel_art.py
```

Or run everything in one go:

```bash
FFMPEG=/path/to/ffmpeg FFPROBE=/path/to/ffprobe python generate.py
```

Useful environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `NODE_BIN` | node on `PATH` | Node executable used by the mock server and web build |
| `LOAF_DEMO_REBUILD` | unset | `1` rebuilds the Luntu web app even when its source did not change |
| `DEMO_SPEED` | `1` | Speeds up the mock's training stream and export phases |
| `LOAF_DEMO_WORKDIR` | `.work/luntu-web` | Working copy/build of the Luntu web app and mock |
| `LOAF_FONT_SOURCE` | `/mnt/c/Windows/Fonts` | Folder to copy render fonts from |
| `FFMPEG`, `FFPROBE` | on `PATH` | FFmpeg tools with `xfade` support |

`build/` (raw recordings, normalized parts, soundtrack and timing JSON) and
`.work/` are git-ignored. Final outputs always go to repository `data/showcase/`.

## Files

| Path | Role |
| --- | --- |
| `stage/index.html`, `stage/stage.css`, `stage/stage.js` | Stage scenes, stinger, zoom and highlight overlays |
| `stage/assets/luntu-logo.svg` | Copy of `docs/luntu/luntu-logo.svg` used as stinger reference |
| `stage/assets/open-webui/` | Open WebUI logo files and `BRANDING.md`, unaltered from the `loaf/open-webui` image |
| `timeline.py` | Clip order, minimum lengths and crossfade shared by recording, soundtrack and assembly |
| `mock/server-demo.mjs`, `mock/fixtures-demo.json`, `mock/system.mjs` | Current Luntu mock with the `DEMO:` changes and demo fixtures |
| `demo_env.py` | Starts the mock and stage servers, prepares the Luntu web build |
| `demo_driver.py` | Playwright helpers: cursor, zoom, highlights, scrolling, app CSS |
| `record_demo.py` | Records the scene clips and writes `build/recordings/manifest.json` |
| `make_audio.py` | Writes `build/soundtrack.wav` |
| `build_video.py` | Crossfades, muxes audio and writes the final MP4 + poster into repository `data/showcase/` |
| `stage/thumbnail.html`, `make_thumbnail.py` | 1280×720 thumbnail layout and renderer -> `data/showcase/loaf-luntu-workflow-demo-thumbnail.{png,jpg}` |
| `stage/channel.html`, `make_channel_art.py` | Channel banner 2560×1440 (content in the 1546×423 safe area), 800×800 profile picture with the combined logo and transparent 1400×360 combined logo -> `data/showcase/channel-{banner,profile,logo}.png` |
| `stage/assets/loaf-logo.svg`, `stage/assets/luntu-mark.svg` | The two halves of the combined logo: the ferry of the Luntu logo at sunset for Local AI Ferry, and the Luntu logo without the ferry (sun and sea) for Luntu |
| `prepare_assets.py`, `generate.py`, `requirements.txt` | Setup and orchestration helpers |
