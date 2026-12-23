import math, wave
import numpy as np
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / 'build' / 'soundtrack.wav'
OUT.parent.mkdir(parents=True, exist_ok=True)

SR = 48000
TARGETS = [5.2, 4.0, 6.4, 8.4, 11.0, 11.6, 8.6, 9.2, 6.4, 9.6, 9.8, 6.8, 8.16]
XFADE = 0.55
T = sum(TARGETS) - (len(TARGETS) - 1) * XFADE
N = int(SR * (T + 0.4))
rng = np.random.default_rng(20261223)
L = np.zeros(N, dtype=np.float64)
R = np.zeros(N, dtype=np.float64)

def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)

def add_l(start, sig, gain=1.0):
    i0 = int(round(start * SR))
    if i0 >= N: return
    sig = sig[:max(0, N - i0)]
    L[i0:i0 + len(sig)] += sig * gain

def add_r(start, sig, gain=1.0):
    i0 = int(round(start * SR))
    if i0 >= N: return
    sig = sig[:max(0, N - i0)]
    R[i0:i0 + len(sig)] += sig * gain

def add_pan(start, sig, pan=0.0, gain=1.0):
    # pan -1..1; center keeps full gain on both channels
    gl = gain * (1.0 - max(0.0, pan) * 0.65)
    gr = gain * (1.0 - max(0.0, -pan) * 0.65)
    add_l(start, sig, gl)
    add_r(start, sig, gr)

CHORDS = [
    ([48, 55, 64, 71], 36),  # Cmaj7
    ([45, 52, 60, 67], 33),  # Am7
    ([41, 48, 57, 64], 41),  # Fmaj7
    ([43, 50, 59, 64], 43),  # G6/9
]
CHORD_LEN = 2.5
BEAT = CHORD_LEN / 4
n_chords = int(math.ceil((T + CHORD_LEN) / CHORD_LEN))

# ---------- pad ----------
for ci in range(n_chords):
    start = ci * CHORD_LEN
    notes, bass = CHORDS[ci % len(CHORDS)]
    dur = CHORD_LEN
    tail = 1.35
    tt = np.arange(int((dur + tail) * SR)) / SR
    env = np.ones_like(tt)
    att = 0.85
    env = np.where(tt < att, 0.5 - 0.5 * np.cos(np.pi * tt / att), env)
    rel = np.where(tt > dur, np.exp(-(tt - dur) / 0.42), 1.0)
    env *= rel
    lfo = 1.0 + 0.07 * np.sin(2 * np.pi * 0.11 * tt + ci * 0.7)
    env *= lfo
    for k, n in enumerate(notes):
        f = midi(n)
        det = 1.0 + 0.0012 * math.sin(k * 1.7 + ci * 0.4)
        ph = k * 1.3 + ci * 0.25
        tone = (np.sin(2 * np.pi * f * det * tt + ph)
                + 0.22 * np.sin(2 * np.pi * 2 * f * det * tt + ph * 1.7)
                + 0.07 * np.sin(2 * np.pi * 3 * f * tt + ph * 0.5))
        pan = (-0.35 + 0.23 * k) * (1 if ci % 2 == 0 else -1)
        add_pan(start, 0.029 * tone * env, pan * 0.55)

# ---------- bass ----------
for ci in range(n_chords):
    start = ci * CHORD_LEN
    notes, bass = CHORDS[ci % len(CHORDS)]
    f = midi(bass)
    for half in range(2):
        t0 = start + half * (CHORD_LEN / 2)
        tt = np.arange(int(0.95 * SR)) / SR
        env = (1 - np.exp(-tt / 0.012)) * np.exp(-tt / 0.42)
        sig = (np.sin(2 * np.pi * f * tt) + 0.16 * np.sin(2 * np.pi * 2 * f * tt)) * env
        add_pan(t0, 0.095 * sig, 0.0)

# ---------- pluck arpeggio ----------
arp_start, arp_end = 3.9, T - 1.2
step = BEAT / 2
pattern = [0, 2, 1, 3, 2, 1, 3, 2]
vels = [1.0, 0.64, 0.82, 0.58, 0.9, 0.62, 0.78, 0.55]
k = 0
tcur = arp_start
while tcur < arp_end:
    ci = int(tcur / CHORD_LEN)
    notes, _ = CHORDS[ci % len(CHORDS)]
    n = notes[pattern[k % len(pattern)]] + 24
    f = midi(n)
    tt = np.arange(int(0.55 * SR)) / SR
    vel = vels[k % len(vels)]
    # gentle fade-in and fade-out for the arp layer
    layer = min(1.0, max(0.0, (tcur - arp_start) / 1.0)) * min(1.0, max(0.0, (arp_end - tcur) / 1.6))
    env = (1 - np.exp(-tt / 0.004)) * np.exp(-tt / 0.16)
    fm = 0.5 * np.sin(2 * np.pi * 2 * f * tt) * np.exp(-tt / 0.05)
    sig = np.sin(2 * np.pi * f * tt + fm) * env
    sig += 0.25 * np.sin(2 * np.pi * 2 * f * tt) * env * np.exp(-tt / 0.06)
    pan = 0.4 if k % 2 == 0 else -0.4
    add_pan(tcur, 0.064 * vel * layer * sig, pan)
    tcur += step
    k += 1

# ---------- high shimmer ----------
for ci in range(n_chords):
    start = ci * CHORD_LEN
    notes, _ = CHORDS[ci % len(CHORDS)]
    f = midi(notes[-1] + 24)
    tt = np.arange(int(2.6 * SR)) / SR
    env = (1 - np.exp(-tt / 0.35)) * np.exp(-tt / 0.85)
    add_l(start + 0.1, 0.038 * np.sin(2 * np.pi * f * tt) * env)
    add_r(start + 0.1, 0.038 * np.sin(2 * np.pi * f * 1.004 * tt) * env)

# ---------- transition swells at section boundaries ----------
bounds = np.array([sum(TARGETS[:k + 1]) for k in range(len(TARGETS) - 1)]) - np.arange(1, len(TARGETS)) * XFADE + XFADE / 2
for bi, b in enumerate(bounds):
    dur = 0.95
    start = b - 0.32
    tt = np.arange(int(dur * SR)) / SR
    x = (tt - 0.32) / 0.63
    env = np.where(x < 0, np.exp(-(x * 4.2) ** 2), np.exp(-(x * 3.0) ** 2))
    ker = np.ones(90) / 90
    wl = rng.standard_normal(len(tt)); wr = rng.standard_normal(len(tt))
    nl = (wl - np.convolve(wl, ker, mode='same')) * 2.0
    nr = (wr - np.convolve(wr, ker, mode='same')) * 2.0
    add_l(start, 0.024 * env * nl)
    add_r(start, 0.024 * env * nr)
    # soft low pulse
    tp = np.arange(int(0.35 * SR)) / SR
    fe = 74 * np.exp(-tp / 0.16) + 48
    ph = 2 * np.pi * np.cumsum(fe) / SR
    pulse = np.sin(ph) * np.exp(-tp / 0.11) * (1 - np.exp(-tp / 0.006))
    add_pan(b - 0.04, 0.075 * pulse, 0)

# intro riser + soft downbeat
tt = np.arange(int(0.85 * SR)) / SR
env = np.where(tt < 0.7, (tt / 0.7) ** 2, np.exp(-(tt - 0.7) / 0.06))
nl = np.convolve(rng.standard_normal(len(tt)), np.ones(24) / 24, mode='same') * 2.8
nr = np.convolve(rng.standard_normal(len(tt)), np.ones(24) / 24, mode='same') * 2.8
add_l(0.0, 0.032 * env * nl)
add_r(0.0, 0.032 * env * nr)
tt2 = np.arange(int(0.9 * SR)) / SR
p = np.sin(2 * np.pi * 52 * tt2) * np.exp(-tt2 / 0.25) * (1 - np.exp(-tt2 / 0.01))
add_pan(0.45, 0.1 * p, 0)

# ---------- bright bell accents ----------
for ci in range(n_chords):
    start = ci * CHORD_LEN
    notes, _ = CHORDS[ci % len(CHORDS)]
    for j, (off, amp) in enumerate([(1, 0.03), (3, 0.019)]):
        n = notes[off % len(notes)] + 36
        f = midi(n)
        tt = np.arange(int(2.2 * SR)) / SR
        env = (1 - np.exp(-tt / 0.025)) * np.exp(-tt / 0.55)
        sig = (np.sin(2 * np.pi * f * tt) + 0.28 * np.sin(2 * np.pi * 2.01 * f * tt)) * env
        add_pan(start + 0.04 + j * 0.08, amp * sig, -0.45 if j == 0 else 0.45)

# ---------- airy high-frequency bed ----------
airn = rng.standard_normal(N)
ker2 = np.ones(64) / 64
air = airn - np.convolve(airn, ker2, mode='same')
air_env = 0.5 + 0.5 * np.sin(2 * np.pi * 0.07 * np.arange(N) / SR)
L += 0.0032 * air * air_env
R += 0.0032 * np.roll(air, 37) * air_env

# ---------- stinger chimes (logo elements assembling) ----------
def clip_start(k):
    return sum(TARGETS[:k]) - k * XFADE

CHIME_NOTES = [(0.42, 79), (0.78, 84), (1.04, 86), (1.30, 91), (1.56, 88), (1.82, 91), (2.08, 96), (2.34, 91)]
for st_i, st_start in ((1, clip_start(1)), (len(TARGETS) - 1, clip_start(len(TARGETS) - 1))):
    for j, (local_t, note) in enumerate(CHIME_NOTES):
        f = midi(note)
        tt = np.arange(int(0.9 * SR)) / SR
        env = (1 - np.exp(-tt / 0.006)) * np.exp(-tt / 0.24)
        sig = (np.sin(2 * np.pi * f * tt) + 0.25 * np.sin(2 * np.pi * 2.01 * f * tt)) * env
        add_pan(st_start + local_t, 0.021 * sig, -0.38 if j % 2 == 0 else 0.38)
    # warm settle chord once the logo and wordmark are complete
    for note in (60, 64, 67, 72):
        f = midi(note)
        tt = np.arange(int(1.8 * SR)) / SR
        env = (1 - np.exp(-tt / 0.12)) * np.exp(-tt / 0.72)
        sig = np.sin(2 * np.pi * f * tt) * env
        add_pan(st_start + 2.8, 0.016 * sig, 0.0)

# ---------- master envelope ----------
tt = np.arange(N) / SR
master = np.ones(N)
fade_in = 0.7
master *= np.where(tt < fade_in, 0.5 - 0.5 * np.cos(np.pi * tt / fade_in), 1.0)
fade_out = 0.4
master *= np.where(tt > T - fade_out, np.clip((T - tt) / fade_out, 0, 1) ** 1.2, 1.0)
master *= np.where(tt > T, 0.0, 1.0)
L *= master
R *= master
# gently roll off subsonic energy by removing DC
L -= np.mean(L[:int(T * SR)])
R -= np.mean(R[:int(T * SR)])
peak = max(np.max(np.abs(L)), np.max(np.abs(R)))
rms = math.sqrt((np.mean(L[:int(T * SR)] ** 2) + np.mean(R[:int(T * SR)] ** 2)) / 2)
print('raw peak', round(peak, 3), 'rms', round(rms, 4))
# normalize for a healthy background bed
target_peak = 0.86
gain = target_peak / peak
L *= gain
R *= gain
peak = max(np.max(np.abs(L)), np.max(np.abs(R)))
rms = math.sqrt((np.mean(L[:int(T * SR)] ** 2) + np.mean(R[:int(T * SR)] ** 2)) / 2)
print('final peak', round(peak, 3), 'rms', round(rms, 4), 'duration', T)
# soft limiter just in case
L = np.tanh(L * 1.02) / 1.02
R = np.tanh(R * 1.02) / 1.02

out = OUT
stereo = np.stack([L, R], axis=1)
pcm = np.int16(np.clip(stereo, -1, 1) * 32767)
with wave.open(str(out), 'wb') as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes(pcm.tobytes())
print('wrote', out, out.stat().st_size // 1024, 'KB')
