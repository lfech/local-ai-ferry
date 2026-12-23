"""Synthesize the original soundtrack (numpy only): a calm ambient bed that follows a five-phase dramatic arc.

The phases follow Freytag's pyramid over the scenes of timeline.py and blend over about three seconds around the
crossfade of the scene cut where they change:

1. Exposition (intro, logo, terminal, Overview): sparse dark pad on the tonic, long chords, a slow bass note.
2. Rising action (project, data, plan): the harmony moves, the pad opens, a soft arpeggio and a light pulse enter.
3. Climax (PT and SFT training): the fullest texture, a rhythmic pulse, a second arpeggio voice and a wider stereo
   image, building up to the best checkpoint at the end of SFT.
4. Falling action (evaluate, release): the layers thin out and the harmony resolves towards the tonic.
5. Resolution (chat, outro, final logo): back on the tonic, warm and wide, a final chime on the logo hold.

Scene cuts get a soft kalimba-like pluck in the current chord plus a short pure-tone pad swell (no noise sweep),
varied per phase. The mix is normalized to about -16 LUFS integrated (ITU-R BS.1770 K-weighting and gating).
"""
import math, sys, wave
import numpy as np
from pathlib import Path

import timeline

HERE = Path(__file__).resolve().parent
OUT = HERE / 'build' / 'soundtrack.wav'
OUT.parent.mkdir(parents=True, exist_ok=True)
PREVIEW = HERE.parents[1] / 'data' / 'showcase' / 'soundtrack-preview.wav'

SR = 48000
TARGET_LUFS = -16.0
PARTS = timeline.parts()
TARGETS = [length for _, _, length, _ in PARTS]
XFADE = timeline.XFADE
T = sum(TARGETS) - (len(TARGETS) - 1) * XFADE
N = int(SR * (T + 0.4))
TT = np.arange(N) / SR
BEAT = 60.0 / 96  # 96 bpm


def clip_start(k):
    return sum(TARGETS[:k]) - k * XFADE


# The middle of the crossfade into clip k.
def cut(k):
    return clip_start(k) + XFADE / 2


PHASE_OF = {
    '01-intro': 1, '01b-stinger-in': 1, '02-terminal': 1, '02b-overview': 1,
    '03-project': 2, '04-data': 2, '05-plan': 2,
    '06-pt': 3, '07-sft': 3,
    '08-evaluate': 4, '09-release': 4,
    '10-chat': 5, '11-outro': 5, '12-stinger-out': 5,
}
CLIP_PHASE = [PHASE_OF[name] for name, _, _, _ in PARTS]
# Phase k spans [PHASE_AT[k], PHASE_AT[k + 1]).
PHASE_AT = {1: 0.0}
for k in range(1, len(PARTS)):
    if CLIP_PHASE[k] != CLIP_PHASE[k - 1]:
        PHASE_AT[CLIP_PHASE[k]] = cut(k)
PHASE_AT[6] = T
BLEND = 3.0  # seconds over which the layers of two phases blend


def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


# ---------- phase parameters, blended into curves over time ----------
# pad, bright (pad overtones), bass, arp, arp2, pulse, bell, width (stereo side gain)
PARAMS = {
    1: dict(pad=0.95, bright=0.10, bass=0.45, arp=0.00, arp2=0.0, pulse=0.00, bell=0.55, width=0.55),
    2: dict(pad=0.85, bright=0.35, bass=0.65, arp=0.60, arp2=0.0, pulse=0.22, bell=0.55, width=0.75),
    3: dict(pad=0.90, bright=0.55, bass=0.85, arp=0.85, arp2=0.35, pulse=0.60, bell=0.45, width=0.95),
    4: dict(pad=0.85, bright=0.30, bass=0.55, arp=0.40, arp2=0.0, pulse=0.08, bell=0.60, width=0.75),
    5: dict(pad=1.00, bright=0.18, bass=0.45, arp=0.12, arp2=0.0, pulse=0.00, bell=0.70, width=0.90),
}
# Within the climax the build grows towards the best checkpoint (end of SFT).
BUILD = dict(bright=0.25, arp=0.15, arp2=0.40, pulse=0.35, width=0.20)


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def curve(key):
    out = np.full(N, PARAMS[1][key], dtype=np.float64)
    for p in range(2, 6):
        w = smoothstep((TT - (PHASE_AT[p] - BLEND / 2)) / BLEND)
        out = out * (1 - w) + PARAMS[p][key] * w
    if key in BUILD:
        a, b = PHASE_AT[3], PHASE_AT[4]
        build = smoothstep((TT - a) / (b - a)) ** 1.4
        fall = 1 - smoothstep((TT - (b - BLEND / 2)) / BLEND)  # the build ends with the phase
        out += BUILD[key] * build * fall
    return out


C = {k: curve(k) for k in PARAMS[1]}
# The arpeggio leaves before the final logo hold.
C['arp'] *= 1 - smoothstep((TT - (clip_start(len(PARTS) - 1) - 1.0)) / 2.5)

# ---------- harmony ----------
CH = {
    'Cmaj9': ([48, 55, 59, 62, 64], 36), 'F/C': ([48, 53, 57, 64], 36), 'Cadd9': ([48, 55, 62, 64], 36),
    'Am7': ([45, 52, 55, 60, 64], 33), 'Fmaj7': ([41, 48, 57, 64], 29), 'G6': ([43, 50, 59, 64], 31),
    'C/E': ([40, 48, 55, 64], 40), 'Gsus': ([43, 50, 55, 62], 31), 'Em7': ([40, 47, 55, 62], 40),
    'Cmaj7': ([48, 55, 59, 64], 36),
}
PROGRESSION = {
    1: (['Cmaj9', 'F/C'], 8 * BEAT),
    2: (['Cadd9', 'Am7', 'Fmaj7', 'G6'], 4 * BEAT),
    3: (['Am7', 'Fmaj7', 'C/E', 'Gsus'], 4 * BEAT),
    4: (['Fmaj7', 'G6', 'Em7', 'Am7', 'Fmaj7', 'Gsus'], 4 * BEAT),
    5: (['Cmaj7', 'F/C'], 8 * BEAT),
}
CHORDS = []  # (start, length, name, phase)
for p in range(1, 6):
    names, length = PROGRESSION[p]
    t, i = PHASE_AT[p], 0
    while t < PHASE_AT[p + 1] - 0.3:
        name = names[i % len(names)]
        if p == 4 and PHASE_AT[5] - t < 2 * length and i >= 2:
            name = 'Gsus' if PHASE_AT[5] - t < length else 'Fmaj7'  # cadence into the tonic
        CHORDS.append((t, min(length, PHASE_AT[p + 1] - t), name, p))
        t += length
        i += 1
CHORDS[-1] = (CHORDS[-1][0], T + 0.4 - CHORDS[-1][0], 'Cmaj9', 5)  # the final logo holds on the tonic


def chord_at(t):
    for start, length, name, phase in reversed(CHORDS):
        if start <= t:
            return name, phase
    return CHORDS[0][2], 1


# ---------- layer buffers (stereo) ----------
def buf():
    return np.zeros((2, N))


LAYERS = {k: buf() for k in ('pad', 'bright', 'bass', 'arp', 'arp2', 'pulse', 'bell', 'fx')}


def put(layer, start, sig, pan=0.0, gain=1.0):
    i0 = int(round(start * SR))
    if i0 >= N or i0 + len(sig) <= 0:
        return
    if i0 < 0:
        sig, i0 = sig[-i0:], 0
    sig = sig[:N - i0]
    gl = gain * math.cos((pan + 1) * math.pi / 4) * math.sqrt(2)
    gr = gain * math.sin((pan + 1) * math.pi / 4) * math.sqrt(2)
    LAYERS[layer][0, i0:i0 + len(sig)] += sig * gl
    LAYERS[layer][1, i0:i0 + len(sig)] += sig * gr


def t_(seconds):
    return np.arange(int(seconds * SR)) / SR


# pad: pure tones (dark) and an overtone layer (bright), long attack and release so phases blend
for ci, (start, length, name, phase) in enumerate(CHORDS):
    notes, _ = CH[name]
    att, rel = min(1.4, length * 0.5), 2.2
    tt = t_(length + rel)
    env = np.where(tt < att, 0.5 - 0.5 * np.cos(np.pi * tt / att), 1.0)
    env *= np.where(tt > length, np.exp(-(tt - length) / 0.7), 1.0)
    env *= 1.0 + 0.06 * np.sin(2 * np.pi * 0.13 * tt + ci)
    for k, n in enumerate(notes):
        f = midi(n)
        det = 1.0 + 0.0011 * math.sin(k * 1.7 + ci * 0.4)
        ph = k * 1.3 + ci * 0.25
        pan = (-0.6 + 1.2 * k / max(1, len(notes) - 1)) * (1 if ci % 2 == 0 else -1)
        put('pad', start - att * 0.5, np.sin(2 * np.pi * f * det * tt + ph) * env, pan, 0.026)
        over = (0.5 * np.sin(2 * np.pi * 2 * f * tt + ph * 1.7) + 0.22 * np.sin(2 * np.pi * 3 * f * det * tt + ph)
                + 0.1 * np.sin(2 * np.pi * 4 * f * tt))
        put('bright', start - att * 0.5, over * env, pan, 0.026)

# bass: one long note per chord in the calm phases, two per chord otherwise
for start, length, name, phase in CHORDS:
    f = midi(CH[name][1])
    hits = [0.0] if phase in (1, 5) else [0.0, length / 2]
    for h in hits:
        dur = (length if len(hits) == 1 else length / 2) + 0.8
        tt = t_(dur)
        decay = 1.6 if len(hits) == 1 else 0.55
        env = (1 - np.exp(-tt / (0.08 if phase in (1, 5) else 0.015))) * np.exp(-tt / decay)
        put('bass', start + h, (np.sin(2 * np.pi * f * tt) + 0.18 * np.sin(2 * np.pi * 2 * f * tt)) * env, 0.0, 0.11)


def pluck(f, dur=0.6, decay=0.17, bright=0.5):
    tt = t_(dur)
    env = (1 - np.exp(-tt / 0.004)) * np.exp(-tt / decay)
    fm = bright * np.sin(2 * np.pi * 2 * f * tt) * np.exp(-tt / 0.05)
    return (np.sin(2 * np.pi * f * tt + fm) + 0.2 * np.sin(2 * np.pi * 2 * f * tt) * np.exp(-tt / 0.06)) * env


# arpeggio in eighths; the climax adds a second, higher voice on the off-sixteenths
PATTERN = [0, 2, 1, 3, 2, 1, 3, 2]
VELS = [1.0, 0.64, 0.82, 0.58, 0.9, 0.62, 0.78, 0.55]
t, k = 0.0, 0
while t < T:
    name, phase = chord_at(t)
    notes = CH[name][0]
    n = notes[PATTERN[k % 8] % len(notes)] + (24 if phase == 3 else 12 if phase == 1 else 24)
    put('arp', t, pluck(midi(n)), 0.4 if k % 2 == 0 else -0.4, 0.06 * VELS[k % 8])
    up = notes[(PATTERN[(k + 3) % 8]) % len(notes)] + 36
    put('arp2', t + BEAT / 4, pluck(midi(up), 0.4, 0.09, 0.3), -0.65 if k % 2 == 0 else 0.65, 0.032 * VELS[(k + 2) % 8])
    t += BEAT / 2
    k += 1

# pulse: a soft low thump on the beat and a muted pluck on the off-beat (no noise)
t, k = 0.0, 0
tp = t_(0.32)
thump = np.sin(2 * np.pi * np.cumsum(46 + 40 * np.exp(-tp / 0.05)) / SR) * np.exp(-tp / 0.11) * (1 - np.exp(-tp / 0.004))
while t < T:
    name, _ = chord_at(t)
    put('pulse', t, thump, 0.0, 0.16 if k % 4 == 0 else 0.11)
    put('pulse', t + BEAT / 2, pluck(midi(CH[name][1] + 36), 0.25, 0.045, 0.2), 0.25 if k % 2 else -0.25, 0.05)
    t += BEAT
    k += 1


def bell(f, dur=2.6, decay=0.9):
    tt = t_(dur)
    env = (1 - np.exp(-tt / 0.01)) * np.exp(-tt / decay)
    return (np.sin(2 * np.pi * f * tt) + 0.22 * np.sin(2 * np.pi * 2.76 * f * tt) * np.exp(-tt / 0.25)) * env


for ci, (start, length, name, phase) in enumerate(CHORDS):
    notes = CH[name][0]
    put('bell', start + 0.05, bell(midi(notes[-1] + 24)), -0.45 if ci % 2 else 0.45, 0.024)


# ---------- scene-cut accents: kalimba-like plucks and a short pure-tone swell ----------
def kalimba(f, dur=1.6):
    tt = t_(dur)
    env = (1 - np.exp(-tt / 0.003)) * np.exp(-tt / 0.42)
    return (np.sin(2 * np.pi * f * tt) + 0.16 * np.sin(2 * np.pi * 5.4 * f * tt) * np.exp(-tt / 0.07)
            + 0.08 * np.sin(2 * np.pi * 2.0 * f * tt) * np.exp(-tt / 0.2)) * env


CUT_SHAPE = {1: [0], 2: [0, 2], 3: [0, 2, 3], 4: [3, 1], 5: [0]}  # chord-tone indices, rising into the climax
for k in range(1, len(PARTS)):
    if PARTS[k][1] == 'stinger':
        continue  # the stinger brings its own chimes
    b = cut(k)
    name, _ = chord_at(b + 0.05)
    notes = CH[name][0]
    phase = CLIP_PHASE[k]
    for j, idx in enumerate(CUT_SHAPE[phase]):
        n = notes[idx % len(notes)] + (24 if phase != 5 else 12)
        put('fx', b - 0.05 + j * 0.09, kalimba(midi(n)), (-0.3 + 0.3 * j) if j else 0.0, 0.05)
    tt = t_(1.8)
    env = np.exp(-((tt - 0.6) / 0.38) ** 2)
    swell = sum(np.sin(2 * np.pi * midi(n) * tt + i) for i, n in enumerate(notes[:3]))
    put('fx', b - 0.6, swell * env, 0.0, 0.012)

# ---------- stinger chimes (logo elements assembling) and the final chime on the logo hold ----------
CHIME_NOTES = [(0.42, 79), (0.78, 84), (1.04, 86), (1.30, 91), (1.56, 88), (1.82, 91), (2.08, 96), (2.34, 91)]
for st_i in timeline.STINGERS:
    st_start = clip_start(st_i)
    for j, (local_t, note) in enumerate(CHIME_NOTES):
        f = midi(note)
        tt = t_(0.9)
        env = (1 - np.exp(-tt / 0.006)) * np.exp(-tt / 0.24)
        sig = (np.sin(2 * np.pi * f * tt) + 0.25 * np.sin(2 * np.pi * 2.01 * f * tt)) * env
        put('fx', st_start + local_t, sig, -0.38 if j % 2 == 0 else 0.38, 0.021)
    for note in (60, 64, 67, 72):  # warm settle chord once the logo and wordmark are complete
        tt = t_(1.8)
        env = (1 - np.exp(-tt / 0.12)) * np.exp(-tt / 0.72)
        put('fx', st_start + 2.8, np.sin(2 * np.pi * midi(note) * tt) * env, 0.0, 0.016)
    if st_i == len(PARTS) - 1:
        for j, note in enumerate((72, 79, 84)):  # final chime on the logo hold
            put('fx', st_start + 3.6 + j * 0.12, bell(midi(note), 4.5, 1.6), (-0.3, 0.0, 0.3)[j], 0.03)

# ---------- mix ----------
mix = np.zeros((2, N))
for key, layer in LAYERS.items():
    mix += layer if key == 'fx' else layer * C[key]
# stereo width: scale the side signal by the phase curve
mid, side = (mix[0] + mix[1]) / 2, (mix[0] - mix[1]) / 2
side *= C['width']
mix = np.stack([mid + side, mid - side])

master = np.ones(N)
fade_in, fade_out = 0.9, 0.4
master *= np.where(TT < fade_in, 0.5 - 0.5 * np.cos(np.pi * np.clip(TT / fade_in, 0, 1)), 1.0)
master *= np.where(TT > T - fade_out, np.clip((T - TT) / fade_out, 0, 1) ** 1.2, 1.0)
mix *= master
mix -= mix[:, :int(T * SR)].mean(axis=1, keepdims=True)


def lufs(x):
    """Integrated loudness after ITU-R BS.1770-4: K-weighting (applied in the frequency domain), 400 ms blocks,
    absolute and relative gates."""
    w = 2 * np.pi * np.fft.rfftfreq(x.shape[1], 1 / SR) / SR
    z = np.exp(-1j * w)
    def H(b, a):
        return (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
    k = (H([1.53512485958697, -2.69169618940638, 1.19839281085285], [1, -1.69065929318241, 0.73248077421585])
         * H([1.0, -2.0, 1.0], [1, -1.99004745483398, 0.99007225036621]))
    y = np.fft.irfft(np.fft.rfft(x, axis=1) * k, n=x.shape[1], axis=1)
    size, hop = int(0.4 * SR), int(0.1 * SR)
    sq = np.cumsum(np.concatenate([np.zeros((2, 1)), y ** 2], axis=1), axis=1)
    starts = np.arange(0, y.shape[1] - size, hop)
    z_ = ((sq[:, starts + size] - sq[:, starts]) / size).sum(axis=0)
    l = -0.691 + 10 * np.log10(np.maximum(z_, 1e-12))
    z_ = z_[l > -70]
    rel = -0.691 + 10 * np.log10(z_.mean()) - 10
    z_ = z_[(-0.691 + 10 * np.log10(z_)) > rel]
    return -0.691 + 10 * np.log10(z_.mean())


body = mix[:, :int(T * SR)]
before = lufs(body)
mix *= 10 ** ((TARGET_LUFS - before) / 20)
mix = np.tanh(mix * 1.05) / 1.05  # soft safety limiter; the bed peaks well below it
after = lufs(mix[:, :int(T * SR)])
peak = np.max(np.abs(mix))
print(f'loudness {before:.1f} -> {after:.1f} LUFS, peak {20 * math.log10(peak):.1f} dBFS, duration {T:.2f}s')
print('phases start at', {p: round(PHASE_AT[p], 2) for p in range(1, 6)})


def write(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.int16(np.clip(x.T, -1, 1) * 32767)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print('wrote', path, path.stat().st_size // 1024, 'KB')


write(OUT, mix)
if '--preview' in sys.argv:
    # 30 s around the change from rising action to climax, with short fades
    a = int(max(0.0, PHASE_AT[3] - 15) * SR)
    part = mix[:, a:a + 30 * SR].copy()
    ramp = np.linspace(0, 1, int(0.5 * SR))
    part[:, :len(ramp)] *= ramp
    part[:, -len(ramp):] *= ramp[::-1]
    write(PREVIEW, part)
