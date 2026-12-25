/**
 * @file __tests__/track-list.test.ts
 * @description US-18: new-ayah tracks and audio repair.
 *              - Track order, names, and queue index <-> ayah
 *              - A new-ayah track shows the picture of the track that follows it
 *              - Places saved by older app versions move to the same recitation
 *              - The bundled files: length = recitation + silence for every
 *                track, so a missing or oversized silence is caught here
 * @project shortSurahs
 * @story US-18: New-ayah tracks and audio repair
 * @sprint Sprint 8
 * @created 2026-12-25
 */

import * as fs from 'fs';
import * as path from 'path';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { getSurahs } from '../data/dataUtils';
import { getArtwork } from '../data/artworkMap';
import { getTrackPart, getTrackParts, migrateLegacyTrackIndex } from '../data/trackList';
import { PLAYER_STORAGE_KEY, usePlayerStore } from '../store/playerStore';

const ROOT = path.resolve(__dirname, '..');

describe('US-18 — track order', () => {
  test('intro, ayah 1, then each ayah alone and together', () => {
    expect(getTrackParts(3).map((t) => [t.part, t.label])).toEqual([
      ['intro', 'Introduction'],
      ['1', 'Ayah 1'],
      ['2-new', 'Ayah 2'],
      ['2', 'Ayahs 1 to 2'],
      ['3-new', 'Ayah 3'],
      ['3', 'Ayahs 1 to 3'],
    ]);
  });

  test('matches totalTracks for every surah', () => {
    getSurahs().forEach((s) => expect(getTrackParts(s.ayahCount)).toHaveLength(s.totalTracks));
  });

  test('an out-of-range index falls back to the intro', () => {
    expect(getTrackPart(3, 99).kind).toBe('intro');
  });
});

describe('US-18 — artwork', () => {
  // Jest maps every image to one mock, so the lookup is checked by presence
  // here and by the shared image path in dataUtils.test.ts.
  test('every track of every surah has a picture', () => {
    getSurahs().forEach((s) =>
      getTrackParts(s.ayahCount).forEach(({ part }) =>
        expect(getArtwork(s.transliterationKey, part)).toBeDefined()
      )
    );
  });

  test('a new-ayah part beyond the surah has none', () => {
    expect(getArtwork('112-ikhlas', '5-new')).toBeUndefined();
  });
});

describe('US-18 — saved place from an older version', () => {
  test('ayahs 1..n stays ayahs 1..n', () => {
    expect(migrateLegacyTrackIndex(0)).toBe(0);
    for (let n = 1; n <= 11; n++) {
      expect(getTrackPart(11, migrateLegacyTrackIndex(n)).part).toBe(String(n));
    }
  });

  test.each([
    [0, 9],
    [1, 5],
  ])('store version %i with index 5 loads as index %i', async (version, expected) => {
    await AsyncStorage.setItem(
      PLAYER_STORAGE_KEY,
      JSON.stringify({ state: { currentSurahId: '1-fatiha', currentTrackIndex: 5 }, version })
    );
    await usePlayerStore.persist.rehydrate();
    expect(usePlayerStore.getState().currentTrackIndex).toBe(expected);
    expect(usePlayerStore.getState().currentSurahId).toBe('1-fatiha');
  });
});

describe('US-18 — bundled audio files', () => {
  const script = fs.readFileSync(path.join(ROOT, 'scripts', 'build-ayah-tracks.py'), 'utf8');
  const constant = (name: string) => Number(script.match(new RegExp(`^${name} = ([\\d.]+)`, 'm'))![1]);
  const base = constant('SILENCE_BASE');
  const rate = constant('SILENCE_RATE');
  const cuts: Record<string, { ayahs: { start: number; end: number }[] }> = JSON.parse(
    fs.readFileSync(path.join(ROOT, 'scripts', 'ayah-cuts.json'), 'utf8')
  ).surahs;
  // Constant 64 kbps, so 8000 bytes are one second.
  const seconds = (key: string) =>
    fs.statSync(path.join(ROOT, 'assets', 'audio', `${key}.mp3`)).size / 8000;

  test.each(getSurahs().map((s) => [s.id, s.ayahCount] as const))(
    '%s: every track is its recitation plus the right silence',
    (id, ayahCount) => {
      const { ayahs } = cuts[id];
      expect(ayahs).toHaveLength(ayahCount);
      ayahs.forEach(({ start, end }, i) => {
        const together = end - ayahs[0].start;
        expect(Math.abs(seconds(`${id}-${i + 1}`) - (end + base + rate * together))).toBeLessThan(0.15);
        if (i > 0) {
          const alone = end - start;
          expect(Math.abs(seconds(`${id}-${i + 1}-new`) - (alone + base + rate * alone))).toBeLessThan(0.15);
        }
      });
    }
  );
});
