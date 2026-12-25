/**
 * @file data/dataUtils.ts
 * @description Data loading utilities for the shortSurahs app.
 *              Provides getSurahs() and getTracksForSurah() for use by UI components.
 *              No hardcoded paths in callers — all asset paths generated here.
 *              V2: getTracksForSurah() returns one intro track (isIntro: true) followed
 *              by all ayah tracks (isIntro: false). Uses transliterationKey for asset URLs.
 * @project shortSurahs
 * @sprint Sprint 1 — US-1 AC-1.3; Sprint 5 — US-7 AC-7.1
 */

import type { Surah, Track } from '../types';
import { getTrackParts } from './trackList';

const surahsData: Surah[] = require('./surahs.json');

/**
 * Returns all surahs from surahs.json.
 */
export function getSurahs(): Surah[] {
  return surahsData;
}

/**
 * Returns an ordered list of Track objects for the given surahId.
 *
 * Track ordering: intro track first (isIntro: true), then the ayah tracks in
 * the order given by data/trackList.ts (isIntro: false). Total = totalTracks.
 *
 * Asset URL pattern:
 *   Intro audio:  assets/audio/{transliterationKey}-intro.mp3
 *   Ayah audio:   assets/audio/{transliterationKey}-{n}.mp3 (ayahs 1..n)
 *   New ayah:     assets/audio/{transliterationKey}-{n}-new.mp3 (ayah n alone)
 *   Intro image:  assets/images/{transliterationKey}-intro.jpg
 *   Ayah image:   assets/images/{transliterationKey}-{n}.jpg
 *
 * @param surahId - The surah id (e.g. "1-fatiha", "112-ikhlas")
 * @returns Ordered Track array (intro first, then ayahs), or empty array if not found.
 */
export function getTracksForSurah(surahId: string): Track[] {
  const surah = surahsData.find((s) => s.id === surahId);
  if (!surah) return [];

  const tracks: Track[] = [];

  // Intro track — plays once, does not loop (AC-7.4).
  tracks.push({
    id: `${surah.transliterationKey}-intro`,
    url: `assets/audio/${surah.transliterationKey}-intro.mp3`,
    title: 'Intro',
    artist: 'shortSurahs',
    artwork: `assets/images/${surah.transliterationKey}-intro.jpg`,
    isIntro: true,
  });

  // Ayah tracks — loop until user advances (AC-7.4). Each ayah after the first
  // comes alone before it is joined to the ones before it (US-18).
  for (const { part, ayah, label } of getTrackParts(surah.ayahCount).slice(1)) {
    tracks.push({
      id: `${surah.transliterationKey}-${part}`,
      url: `assets/audio/${surah.transliterationKey}-${part}.mp3`,
      title: label,
      artist: 'shortSurahs',
      artwork: `assets/images/${surah.transliterationKey}-${ayah}.jpg`,
      isIntro: false,
    });
  }

  return tracks;
}
