"""
@file scripts/build-ayah-tracks.py
@description Builds every ayah audio track in assets/audio from the original
             recordings (intros are not touched).

             For each surah the longest original track is the master: every
             shorter original is a sample-exact prefix of it. From the master
             this script writes
               {key}-{n}.mp3      ayahs 1..n, then silence to recite them
               {key}-{n}-new.mp3  ayah n alone, then silence (n >= 2)
             so a fault in one original file (missing silence, stray audio)
             cannot carry over, and every track of a surah sounds the same.

             Silence: SILENCE_BASE + SILENCE_RATE x recitation, in seconds.
             The base is time to get started; the rate is below 1 because the
             reciter stretches words more than most people do. Change the two
             constants and re-run to make every pause longer or shorter.

             Treble: the originals stop at about 5 kHz (11 kHz sample rate; the
             48 kHz files of surahs 112-114 are upsampled copies of the same).
             A small regression model learns, from the full-bandwidth narration
             in the intro files, how loud the treble is for a given lower
             spectrum. Treble is rebuilt from the recitation's own 2-4.7 kHz
             content at that loudness. Everything below CROSSOVER_HZ is the
             original recording, so the recitation itself is not altered.

             Cut points are in scripts/ayah-cuts.json (seconds in the master).

             Usage: python3 scripts/build-ayah-tracks.py [--out DIR] [surahKey ...]
             Needs: ffmpeg, git, numpy, scikit-learn.
@project shortSurahs
@story US-18: New-ayah tracks and audio repair
@sprint Sprint 8
@created 2026-12-25
"""

import argparse
import glob
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIO = os.path.join(ROOT, 'assets', 'audio')
# Last commit that holds the original ayah recordings.
SOURCE_COMMIT = 'ce988d8'

SILENCE_BASE = 1.2
SILENCE_RATE = 0.58

FS = 44100
BITRATE = '64k'
TARGET_LUFS = -18.0
PEAK_DB = -1.5

CROSSOVER_HZ = 4700
TREBLE_TRIM_DB = -2.0  # stay a little darker than predicted rather than hissy
N, H = 1024, 256
WIN = np.hanning(N + 1)[:-1]
FREQ = np.fft.rfftfreq(N, 1 / FS)
LOW_EDGES = np.concatenate([np.linspace(100, 1000, 8), np.geomspace(1200, 4650, 13)])
HIGH_EDGES = np.array([4700, 5300, 6000, 7000, 8200, 9600, 11200, 13000, 15000])
FLOOR_DB = -75


def ffmpeg(args, data=None):
    return subprocess.run(['ffmpeg', '-v', 'error', '-y', *args], input=data,
                          capture_output=True, check=True)


def decode(path):
    raw = ffmpeg(['-i', path, '-map', '0:a', '-ac', '1', '-ar', str(FS), '-f', 'f32le', '-']).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64)


def original(key):
    """Decodes an original recording from git history (left channel level)."""
    blob = subprocess.run(['git', '-C', ROOT, 'show', f'{SOURCE_COMMIT}:assets/audio/{key}.mp3'],
                          capture_output=True, check=True).stdout
    with tempfile.NamedTemporaryFile(suffix='.mp3') as f:
        f.write(blob)
        f.flush()
        return decode(f.name)


# --- Treble restoration ------------------------------------------------------

def stft(x):
    x = np.pad(x, (N, N))
    frames = np.lib.stride_tricks.sliding_window_view(x, N)[::H]
    return np.fft.rfft(frames * WIN, axis=1)


def istft(X, length):
    y = np.fft.irfft(X, N, axis=1) * WIN
    out = np.zeros(H * (len(y) - 1) + N)
    norm = np.zeros_like(out)
    for i, frame in enumerate(y):
        out[i * H:i * H + N] += frame
        norm[i * H:i * H + N] += WIN ** 2
    return (out / np.maximum(norm, 1e-3))[N:N + length]


def band_db(P, edges):
    return np.stack([10 * np.log10(P[:, (FREQ >= a) & (FREQ < b)].mean(1) + 1e-9)
                     for a, b in zip(edges, edges[1:])], 1)


def features(X):
    P = np.abs(X) ** 2
    level = 10 * np.log10(P[:, FREQ < CROSSOVER_HZ].mean(1) + 1e-9)
    ref = np.percentile(level, 95)
    low = np.maximum(band_db(P, LOW_EDGES) - ref, -70)
    return np.hstack([np.roll(low, s, 0) for s in (-4, -2, 0, 2, 4)]), ref, level > ref - 45


def training_pair(path):
    """Narration as recorded, and the same narration squeezed like the originals."""
    full = decode(path)
    with tempfile.TemporaryDirectory() as d:
        squeezed = os.path.join(d, 'a.mp3')
        ffmpeg(['-i', path, '-map', '0:a', '-ac', '1', '-ar', '11025', '-c:a', 'libmp3lame', '-b:a', '16k', squeezed])
        low = decode(squeezed)
    n = min(len(full), len(low))
    F, ref, active = features(stft(low[:n]))
    T = np.maximum(band_db(np.abs(stft(full[:n])) ** 2, HIGH_EDGES) - ref, FLOOR_DB)
    # The bismillah that ends each intro has no treble either: leave it out.
    has_treble = np.convolve(T[:, 3] > -70, np.ones(170) / 170, 'same') > .25
    keep = active & has_treble
    return F[keep], T[keep]


def train_treble_model():
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    intros = sorted(glob.glob(os.path.join(AUDIO, '*-intro.mp3')))
    with ThreadPoolExecutor(4) as pool:
        pairs = list(pool.map(training_pair, intros))
    F = np.vstack([p[0] for p in pairs])
    T = np.vstack([p[1] for p in pairs])
    pick = np.random.default_rng(0).permutation(len(F))[:80000]
    net = MLPRegressor(hidden_layer_sizes=(96, 64), alpha=3, early_stopping=True,
                       max_iter=25, batch_size=512, random_state=0)
    return make_pipeline(StandardScaler(), net).fit(F[pick], T[pick])


def restore_treble(x, model):
    X = stft(x)
    P = np.abs(X) ** 2
    F, ref, active = features(X)
    want = model.predict(F) + ref + TREBLE_TRIM_DB
    k = np.ones(3) / 3
    want = np.stack([np.convolve(want[:, i], k, 'same') for i in range(want.shape[1])], 1)
    level = 10 * np.log10(P[:, FREQ < CROSSOVER_HZ].mean(1) + 1e-9)
    want = np.minimum(want, level[:, None] - 3)  # treble never louder than the voice
    want[~active] = -90

    binhz = FS / N
    lo, hi = int(np.ceil(CROSSOVER_HZ / binhz)), int(HIGH_EDGES[-1] / binhz)
    src_lo, src_hi = int(2000 / binhz), int(4600 / binhz)
    width = src_hi - src_lo
    bins = np.arange(lo, hi)
    shift = ((bins - lo) // width + 1) * width + (lo - src_hi)
    # Flatten the source spectrum so only its fine structure is copied up.
    src = X[:, src_lo - 8:src_hi + 8]
    env = np.sqrt(np.apply_along_axis(lambda r: np.convolve(r, np.ones(9) / 9, 'same'), 1, np.abs(src) ** 2)) + 1e-6
    flat = (src / env)[:, 8:-8]
    frames = np.arange(len(X))[:, None]
    carrier = flat[:, (bins - shift) - src_lo] * np.exp(2j * np.pi * shift[None, :] * H * frames / N)
    # Real treble gets breathier with frequency: blend in noise.
    rng = np.random.default_rng(1)
    noise = (rng.normal(size=carrier.shape) + 1j * rng.normal(size=carrier.shape)) / np.sqrt(2)
    mix = np.clip((FREQ[bins] - 5000) / 5000, .15, .85)
    carrier = carrier * np.sqrt(1 - mix) + noise * np.sqrt(mix)

    centres = np.sqrt(HIGH_EDGES[:-1] * HIGH_EDGES[1:])
    gain_db = np.stack([np.interp(FREQ[bins], centres, row) for row in want])
    fade = np.clip((HIGH_EDGES[-1] - FREQ[bins]) / 2500, 0, 1)
    Y = np.zeros_like(X)
    Y[:, bins] = carrier * 10 ** (gain_db / 20) * fade
    # Originals keep a little content up to 5 kHz; ease in over it.
    Y[:, bins] *= np.clip((FREQ[bins] - CROSSOVER_HZ) / 300, 0, 1)
    return x + istft(Y, len(x))


# --- Cutting and writing -----------------------------------------------------

def silence_for(seconds):
    return SILENCE_BASE + SILENCE_RATE * seconds


def cut(x, start, end, fade_in, fade_out):
    y = x[int(start * FS):int(end * FS)].copy()
    a, b = int(fade_in * FS), int(fade_out * FS)
    if a:
        y[:a] *= .5 - .5 * np.cos(np.pi * np.arange(a) / a)
    y[-b:] *= .5 + .5 * np.cos(np.pi * np.arange(b) / b)
    return y


def loudness(x):
    log = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-f', 'f32le', '-ar', str(FS), '-ac', '1',
                          '-i', '-', '-af', 'ebur128', '-f', 'null', '-'],
                         input=x.astype(np.float32).tobytes(), capture_output=True).stderr.decode()
    return float(log.rsplit('I:', 1)[1].split('LUFS')[0])


def write_mp3(path, speech, silence):
    x = np.concatenate([speech, np.zeros(int(silence * FS))]).astype(np.float32)
    ffmpeg(['-f', 'f32le', '-ar', str(FS), '-ac', '1', '-i', '-', '-c:a', 'libmp3lame',
            '-b:a', BITRATE, '-map_metadata', '-1', path], x.tobytes())


def build_surah(key, spec, model, out):
    ayahs = spec['ayahs']
    x = restore_treble(original(f'{key}-{len(ayahs)}'), model)
    speech = x[:int(ayahs[-1]['end'] * FS)]
    gain = min(TARGET_LUFS - loudness(speech), PEAK_DB - 20 * np.log10(np.abs(speech).max()))
    x *= 10 ** (gain / 20)
    for n, a in enumerate(ayahs, 1):
        fade_out = .02 if a.get('joinedToNext') else .08
        upto = cut(x, 0, a['end'], 0, fade_out)
        write_mp3(os.path.join(out, f'{key}-{n}.mp3'), upto, silence_for(a['end'] - ayahs[0]['start']))
        if n > 1:
            alone = cut(x, a['start'], a['end'], .012, fade_out)
            write_mp3(os.path.join(out, f'{key}-{n}-new.mp3'), alone, silence_for(a['end'] - a['start']))
    return key, gain


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', default=AUDIO)
    p.add_argument('surahs', nargs='*')
    args = p.parse_args()
    with open(os.path.join(ROOT, 'scripts', 'ayah-cuts.json'), encoding='utf-8') as f:
        cuts = json.load(f)['surahs']
    os.makedirs(args.out, exist_ok=True)
    model = train_treble_model()
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(build_surah, k, cuts[k], model, args.out) for k in (args.surahs or cuts)]
        for job in jobs:
            print('%s built, level %+.1f dB' % job.result())


if __name__ == '__main__':
    main()
