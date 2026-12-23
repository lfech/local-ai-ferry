"""The order and lengths of the clips in the final video, shared by make_audio.py and build_video.py."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'build' / 'recordings' / 'manifest.json'
XFADE = 0.55

# (part name, recorded clip, minimum length in seconds, fixed length or None).
# A recorded scene may run longer than its minimum: record_demo.py writes the length it needed (its actions plus a
# hold) into the manifest, so no scene ends before its last highlight was readable. Stinger parts keep fixed lengths.
SEQUENCE = [
    ('01-intro', '01-intro', 5.2, None),
    ('01b-stinger-in', 'stinger', 4.0, 4.0),
    ('02-terminal', '02-terminal', 5.8, None),
    ('02b-overview', '02b-overview', 8.2, None),
    ('03-project', '03-project', 8.4, None),
    ('04-data', '04-data', 11.4, None),
    ('05-plan', '05-plan', 11.8, None),
    ('06-pt', '06-pt', 8.4, None),
    ('07-sft', '07-sft', 9.8, None),
    ('08-evaluate', '08-evaluate', 6.6, None),
    ('09-release', '09-release', 9.6, None),
    ('10-chat', '10-chat', 10.6, None),
    ('11-outro', '11-outro', 6.8, None),
    ('12-stinger-out', 'stinger', 8.16, 8.16),
]
STINGERS = [i for i, part in enumerate(SEQUENCE) if part[1] == 'stinger']


def manifest():
    return {c['name']: c for c in json.loads(MANIFEST.read_text())} if MANIFEST.exists() else {}


def parts():
    """[(part name, clip name, length, trim start or None)] in film order; lengths rounded to whole frames (25 fps)."""
    clips = manifest()
    out = []
    for name, source, minimum, fixed in SEQUENCE:
        length = fixed if fixed is not None else max(minimum, float(clips.get(source, {}).get('target', minimum)))
        out.append((name, source, round(length * 25) / 25, 0.0 if fixed is not None else None))
    return out


def lengths():
    return [length for _, _, length, _ in parts()]
