import json, os, pathlib, re, shutil, subprocess, sys
import timeline

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
FF = os.environ.get('FFMPEG') or shutil.which('ffmpeg')
FP = os.environ.get('FFPROBE') or shutil.which('ffprobe')
if not FF or not FP:
    raise SystemExit('ffmpeg and ffprobe are required. Set FFMPEG and FFPROBE (ffmpeg 6+ with xfade).')

D = timeline.XFADE
FPS = 50  # the intro, stinger and outro are rendered at 50 fps; screen-recorded scenes repeat their frames
FADE_IN = 0.6
FAST_FADE_OUT = 0.36
BUILD = HERE / 'build'
PARTS = BUILD / 'parts'
OUT_DIR = REPO_ROOT / 'data' / 'showcase'
OUT_DIR.mkdir(parents=True, exist_ok=True)
shutil.rmtree(PARTS, ignore_errors=True)
PARTS.mkdir(parents=True)

manifest = timeline.manifest()
SEQUENCE = timeline.parts()


def native(path):
    """A path as FFmpeg reads it: a Windows ffmpeg.exe under WSL needs Windows paths."""
    if str(FF).lower().endswith('.exe') and shutil.which('wslpath'):
        return subprocess.check_output(['wslpath', '-w', str(path)], text=True).strip()
    return str(path)


def probe_dur(path):
    out = subprocess.check_output([FP, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', native(path)], text=True).strip()
    return float(out)


parts = []
for i, (name, source, target, trim_override) in enumerate(SEQUENCE):
    clip = manifest[source]
    if 'frames' in clip:  # a frame-by-frame render (record_demo.render_cinematic)
        src_in = ['-framerate', str(clip['fps']), '-start_number', '0', '-i', native(pathlib.Path(clip['frames']) / '%05d.png')]
    else:
        src_in = ['-i', native(clip['file'])]
    ts = clip['trim_start'] if trim_override is None else trim_override
    frames = round(target * FPS)
    dst = PARTS / f'{i:02d}_{name}.mp4'
    cmd = [FF, '-hide_banner', '-loglevel', 'error', '-y'] + src_in + ['-ss', f'{ts:.3f}',
           '-vf', f'fps={FPS},format=yuv420p,setpts=PTS-STARTPTS', '-frames:v', str(frames), '-an',
           '-c:v', 'libx264', '-preset', 'slow', '-crf', '15', '-pix_fmt', 'yuv420p',
           '-profile:v', 'high', '-level', '4.2', '-g', str(2 * FPS), '-keyint_min', str(FPS), '-sc_threshold', '0',
           '-video_track_timescale', '12800', '-movflags', '+faststart', native(dst)]
    subprocess.run(cmd, check=True)
    dur = probe_dur(dst)
    if abs(dur - target) > 0.045:
        raise RuntimeError(f'part duration mismatch {name}: {dur} vs {target}')
    parts.append({'name': name, 'path': dst, 'dur': dur, 'target': target, 'source': source})
    print(f"part {i:02d} {name:16s} target={target:5.2f}s actual={dur:6.2f}s size={dst.stat().st_size // 1024}KB")

# xfade chain across all parts
inputs = []
for p in parts:
    inputs += ['-i', native(p['path'])]
chain = []
cur = parts[0]['dur']
for i in range(1, len(parts)):
    off = cur - D
    a = '[0:v]' if i == 1 else f'[x{i - 1}]'
    out = f'[x{i}]'
    chain.append(f"{a}[{i}:v]xfade=transition=fade:duration={D}:offset={off:.4f}{out}")
    cur = cur + parts[i]['dur'] - D
final_dur = round(cur, 4)
last = f'[x{len(parts) - 1}]'
chain.append(f"{last}fade=t=in:st=0:d={FADE_IN},fade=t=out:st={final_dur - FAST_FADE_OUT:.4f}:d={FAST_FADE_OUT},format=yuv420p[v]")
filter_complex = ';'.join(chain)
(PARTS / 'filter.txt').write_text(filter_complex)
print('xfade chain built; final duration', final_dur)

final = OUT_DIR / 'loaf-luntu-workflow-demo.mp4'
cmd = [FF, '-hide_banner', '-loglevel', 'error', '-y'] + inputs + [
    '-i', native(BUILD / 'soundtrack.wav'),
    '-filter_complex', filter_complex,
    '-map', '[v]', '-map', f'{len(parts)}:a',
    '-filter:a', f'afade=t=out:st={final_dur - FAST_FADE_OUT - 0.04:.4f}:d={FAST_FADE_OUT + 0.04:.4f}',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '16', '-pix_fmt', 'yuv420p',
    '-profile:v', 'high', '-level', '4.2', '-r', str(FPS), '-g', str(2 * FPS), '-video_track_timescale', '12800',
    '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
    '-t', f'{final_dur:.4f}', '-shortest', '-movflags', '+faststart', native(final)
]
subprocess.run(cmd, check=True)

# poster from the intro title frame
poster = OUT_DIR / 'loaf-luntu-workflow-demo-poster.png'
subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-ss', '2.8', '-i', native(final), '-frames:v', '1', '-y', native(poster)], check=True)

info = subprocess.run([FF, '-hide_banner', '-i', native(final)], capture_output=True, text=True).stderr
print('\n--- FINAL ---')
for line in info.splitlines():
    if any(k in line for k in ('Duration:', 'Stream #0', 'Video:', 'Audio:')):
        print(line.strip())
print('file:', final, 'size:', round(final.stat().st_size / 1024 / 1024, 2), 'MB')
(BUILD / 'final_timings.json').write_text(json.dumps({'D': D, 'final_dur': final_dur, 'parts': [{'name': p['name'], 'dur': p['dur']} for p in parts]}, indent=2))
