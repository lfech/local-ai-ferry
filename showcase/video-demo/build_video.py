import json, os, pathlib, re, shutil, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
FF = os.environ.get('FFMPEG') or shutil.which('ffmpeg')
FP = os.environ.get('FFPROBE') or shutil.which('ffprobe')
if not FF or not FP:
    raise SystemExit('ffmpeg and ffprobe are required. Set FFMPEG and FFPROBE (ffmpeg 6+ with xfade).')

D = 0.55
FADE_IN = 0.6
FAST_FADE_OUT = 0.36
BUILD = HERE / 'build'
PARTS = BUILD / 'parts'
OUT_DIR = REPO_ROOT / 'data' / 'showcase'
OUT_DIR.mkdir(parents=True, exist_ok=True)
shutil.rmtree(PARTS, ignore_errors=True)
PARTS.mkdir(parents=True)

SEQUENCE = [
    ('01-intro', '01-intro', 5.2, None),
    ('01b-stinger-in', 'stinger', 4.0, 0.0),
    ('02-terminal', '02-terminal', 6.4, None),
    ('03-project', '03-project', 8.4, None),
    ('04-data', '04-data', 11.0, None),
    ('05-plan', '05-plan', 11.6, None),
    ('06-pt', '06-pt', 8.6, None),
    ('07-sft', '07-sft', 9.2, None),
    ('08-evaluate', '08-evaluate', 6.4, None),
    ('09-release', '09-release', 9.6, None),
    ('10-chat', '10-chat', 9.8, None),
    ('11-outro', '11-outro', 6.8, None),
    ('12-stinger-out', 'stinger', 8.16, 0.0),
]

manifest = {c['name']: c for c in json.loads((BUILD / 'recordings' / 'manifest.json').read_text())}


def probe_dur(path):
    out = subprocess.check_output([FP, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)], text=True).strip()
    return float(out)


parts = []
for i, (name, source, target, trim_override) in enumerate(SEQUENCE):
    clip = manifest[source]
    src = clip['file']
    ts = clip['trim_start'] if trim_override is None else trim_override
    frames = round(target * 25)
    dst = PARTS / f'{i:02d}_{name}.mp4'
    cmd = [FF, '-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-ss', f'{ts:.3f}',
           '-vf', 'fps=25,format=yuv420p,setpts=PTS-STARTPTS', '-frames:v', str(frames), '-an',
           '-c:v', 'libx264', '-preset', 'slow', '-crf', '15', '-pix_fmt', 'yuv420p',
           '-profile:v', 'high', '-level', '4.2', '-g', '50', '-keyint_min', '25', '-sc_threshold', '0',
           '-video_track_timescale', '12800', '-movflags', '+faststart', str(dst)]
    subprocess.run(cmd, check=True)
    dur = probe_dur(dst)
    if abs(dur - target) > 0.045:
        raise RuntimeError(f'part duration mismatch {name}: {dur} vs {target}')
    parts.append({'name': name, 'path': dst, 'dur': dur, 'target': target, 'source': source})
    print(f"part {i:02d} {name:16s} target={target:5.2f}s actual={dur:6.2f}s size={dst.stat().st_size // 1024}KB")

# xfade chain across all parts
inputs = []
for p in parts:
    inputs += ['-i', str(p['path'])]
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
    '-i', str(BUILD / 'soundtrack.wav'),
    '-filter_complex', filter_complex,
    '-map', '[v]', '-map', f'{len(parts)}:a',
    '-filter:a', f'volume=-2.5dB,afade=t=out:st={final_dur - FAST_FADE_OUT - 0.04:.4f}:d={FAST_FADE_OUT + 0.04:.4f}',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '16', '-pix_fmt', 'yuv420p',
    '-profile:v', 'high', '-level', '4.2', '-r', '25', '-g', '50', '-video_track_timescale', '12800',
    '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
    '-t', f'{final_dur:.4f}', '-shortest', '-movflags', '+faststart', str(final)
]
subprocess.run(cmd, check=True)

# poster from the intro title frame
poster = OUT_DIR / 'loaf-luntu-workflow-demo-poster.png'
subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-ss', '2.8', '-i', str(final), '-frames:v', '1', '-y', str(poster)], check=True)

info = subprocess.run([FF, '-hide_banner', '-i', str(final)], capture_output=True, text=True).stderr
print('\n--- FINAL ---')
for line in info.splitlines():
    if any(k in line for k in ('Duration:', 'Stream #0', 'Video:', 'Audio:')):
        print(line.strip())
print('file:', final, 'size:', round(final.stat().st_size / 1024 / 1024, 2), 'MB')
(BUILD / 'final_timings.json').write_text(json.dumps({'D': D, 'final_dur': final_dur, 'parts': [{'name': p['name'], 'dur': p['dur']} for p in parts]}, indent=2))
