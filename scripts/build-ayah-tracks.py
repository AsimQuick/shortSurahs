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

             Sound: the originals stop at about 5 kHz (11 kHz sample rate; the
             48 kHz files of surahs 112-114 are upsampled copies of the same).
             The recitation is only cut and levelled, never processed. Adding
             estimated treble was tried and rejected: a Quran speech model then
             misheard s letters it had read correctly in the originals.

             Cut points are in scripts/ayah-cuts.json (seconds in the master).

             Usage: python3 scripts/build-ayah-tracks.py [--out DIR] [surahKey ...]
             Needs: ffmpeg, git, numpy.
@project shortSurahs
@story US-18: New-ayah tracks and audio repair
@sprint Sprint 8
@created 2026-12-25
"""

import argparse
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

FS = 22050
BITRATE = '48k'
TARGET_LUFS = -18.0
PEAK_DB = -1.5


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


def build_surah(key, spec, out):
    ayahs = spec['ayahs']
    x = original(f'{key}-{len(ayahs)}')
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
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(build_surah, k, cuts[k], args.out) for k in (args.surahs or cuts)]
        for job in jobs:
            print('%s built, level %+.1f dB' % job.result())


if __name__ == '__main__':
    main()
