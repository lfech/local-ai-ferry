# Loaf × Luntu workflow demo video

Generated demo video showing the Local AI Ferry (`loaf`) training workflow in Luntu:
launch the offline stack, create a project, import datasets, plan and run chained
pre-training + SFT LoRA stages, evaluate checkpoints, release a GGUF model to Ollama
and chat with it in Open WebUI.

## Deliverables

| File | Description |
| --- | --- |
| `../../data/showcase/loaf-luntu-workflow-demo.mp4` | Final video, 1920×1080, 25 fps, H.264/AAC, 98.56 s |
| `../../data/showcase/loaf-luntu-workflow-demo-poster.png` | Intro poster frame |
| `../../data/showcase/loaf-luntu-workflow-demo-thumbnail.png` | 1280×720 YouTube thumbnail (PNG) |
| `../../data/showcase/loaf-luntu-workflow-demo-thumbnail.jpg` | Same thumbnail as JPEG for upload |

The final MP4 and poster are always written into the repository-level
`data/showcase/` folder (`REPO_ROOT / 'data' / 'showcase'`), which is git-ignored;
they are not stored in this source folder.

The film has two README-logo stingers built from the elements of
`docs/luntu-logo.svg`:

1. `intro` → logo elements assemble (sky, sun, waves, ferry deck/hull, chimney,
   windows, front waves, sparkle, wordmark) → `terminal`
2. `outro` → the same logo assembly → logo stands for 5 s → fast 0.36 s fade to black

## Scene timing

The final video uses 0.55 s crossfades between all clips. Clip durations are the
trimmed lengths before crossfade overlap.

| # | Clip | Length | Final start |
| --- | --- | ---: | ---: |
| 1 | Intro | 5.20 s | 0.00 s |
| 2 | Logo stinger (intro transition) | 4.00 s | 4.65 s |
| 3 | Launch stack (terminal) | 6.40 s | 8.10 s |
| 4 | Create project in Luntu | 8.40 s | 13.95 s |
| 5 | Import datasets + sample preview | 11.00 s | 21.80 s |
| 6 | Plan PT → SFT pipeline | 11.60 s | 32.25 s |
| 7 | Stage 1 — Continued pre-training | 8.60 s | 43.30 s |
| 8 | Stage 2 — LoRA fine-tuning | 9.20 s | 51.35 s |
| 9 | Evaluate checkpoints | 6.40 s | 60.00 s |
| 10 | Release to chat (GGUF Q4_K_M) | 9.60 s | 65.85 s |
| 11 | Open WebUI chat | 9.80 s | 74.90 s |
| 12 | Outro | 6.80 s | 84.15 s |
| 13 | Logo stinger + 5 s hold + fast fade | 8.16 s | 90.40 s |

Highlight rectangles and the custom cursor are positioned from Playwright element
bounding boxes, which already include iframe scale and app zoom, so overlays stay
aligned in both zoomed and unzoomed shots.

## How it is generated

- **Stage** (`stage/`): a 1920×1080 HTML presentation with intro, stinger, terminal,
  chat mock-up and outro scenes. App scenes embed the real Luntu web UI in an iframe
  and drive it with Playwright at 1440×810, scaled into the stage.
- **Mock backend** (`mock/`): an accelerated copy of Luntu's development mock server
  (`server-demo.mjs`) with clean demo fixtures and fast training/export progress.
  The Luntu web app is built from the repository source
  (`python-package/src/loaf/data/docker/luntu/web`) into `.work/luntu-web` on the
  first run.
- **Recording** (`record_demo.py`): records each scene as 1920×1080 WebM with
  Playwright video, including cursor moves, zooms, highlights and dataset preview.
- **Soundtrack** (`make_audio.py`): synthesizes an original ambient bed, transition
  swells and stinger chimes with numpy; no third-party audio assets are used.
- **Assembly** (`build_video.py`): trims/normalizes clips, chains xfade crossfades,
  applies the fast final fade, muxes AAC audio and writes the poster.

The Open WebUI chat scene is a stage mock-up. Training/export progress is accelerated
by the demo mock server.

## Prerequisites

- Python 3.10+ with `pip install -r requirements.txt`
- Playwright Chromium (`python -m playwright install chromium` plus required system
  libraries)
- Node.js 22 + npm (only needed to build the Luntu web app the first time)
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
```

Or run everything in one go:

```bash
FFMPEG=/path/to/ffmpeg FFPROBE=/path/to/ffprobe python generate.py
```

Useful environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `NODE_BIN` | node on `PATH` | Node executable used by the mock server and web build |
| `LOAF_DEMO_WORKDIR` | `.work/luntu-web` | Working copy/build of the Luntu web app and mock |
| `LOAF_FONT_SOURCE` | `/mnt/c/Windows/Fonts` | Folder to copy render fonts from |
| `FFMPEG`, `FFPROBE` | on `PATH` | FFmpeg tools with `xfade` support |

`build/` (raw recordings, normalized parts, soundtrack and timing JSON) and
`.work/` are git-ignored. Final outputs always go to repository `data/showcase/`.

## Files

| Path | Role |
| --- | --- |
| `stage/index.html`, `stage/stage.css`, `stage/stage.js` | Stage scenes, stinger, zoom and highlight overlays |
| `stage/assets/luntu-logo.svg` | Copy of `docs/luntu-logo.svg` used as stinger reference |
| `mock/server-demo.mjs`, `mock/fixtures-demo.json`, `mock/system.mjs` | Accelerated Luntu mock server and fixtures |
| `demo_env.py` | Starts the mock and stage servers, prepares the Luntu web build |
| `demo_driver.py` | Playwright helpers: cursor, zoom, highlights, scrolling, app CSS |
| `record_demo.py` | Records the scene clips and writes `build/recordings/manifest.json` |
| `make_audio.py` | Writes `build/soundtrack.wav` |
| `build_video.py` | Crossfades, muxes audio and writes the final MP4 + poster into repository `data/showcase/` |
| `stage/thumbnail.html`, `make_thumbnail.py` | 1280×720 thumbnail layout and renderer -> `data/showcase/loaf-luntu-workflow-demo-thumbnail.{png,jpg}` |
| `prepare_assets.py`, `generate.py`, `requirements.txt` | Setup and orchestration helpers |
