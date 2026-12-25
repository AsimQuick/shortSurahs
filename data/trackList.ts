/**
 * @file data/trackList.ts
 * @description The order of tracks in a surah, and what each one is called.
 *              Every surah plays as:
 *                intro, ayah 1, ayah 2 alone, ayahs 1-2, ayah 3 alone, ayahs 1-3, ...
 *              Each "new" track holds one ayah by itself so the listener can
 *              learn it before reciting it together with the ayahs before it.
 *              Asset file stems are `{transliterationKey}-{part}`:
 *              'intro', '1', '2-new', '2', '3-new', '3', ...
 *              The single source for queue index <-> ayah; nothing else should
 *              assume that the queue index is the ayah number.
 * @project shortSurahs
 * @story US-18: New-ayah tracks and audio repair
 * @sprint Sprint 8
 * @created 2026-12-25
 */

export interface TrackPart {
  /** Asset suffix: 'intro', '3-new' or '3'. */
  part: string;
  kind: 'intro' | 'new' | 'cumulative';
  /** The ayah this track teaches; 0 for the intro. */
  ayah: number;
  /** "Introduction", "Ayah 3" or "Ayahs 1 to 3". */
  label: string;
}

/** Suffix of the tracks that hold one ayah alone. */
export const NEW_AYAH_SUFFIX = '-new';

/** Ordered tracks for a surah with the given number of ayahs. */
export function getTrackParts(ayahCount: number): TrackPart[] {
  const parts: TrackPart[] = [{ part: 'intro', kind: 'intro', ayah: 0, label: 'Introduction' }];
  for (let ayah = 1; ayah <= ayahCount; ayah++) {
    if (ayah > 1) {
      parts.push({ part: `${ayah}${NEW_AYAH_SUFFIX}`, kind: 'new', ayah, label: `Ayah ${ayah}` });
    }
    parts.push({
      part: String(ayah),
      kind: 'cumulative',
      ayah,
      label: ayah === 1 ? 'Ayah 1' : `Ayahs 1 to ${ayah}`,
    });
  }
  return parts;
}

/** The track at a queue index. Out-of-range indexes fall back to the intro. */
export function getTrackPart(ayahCount: number, index: number): TrackPart {
  const parts = getTrackParts(ayahCount);
  return parts[index] ?? parts[0];
}

/**
 * Converts a queue index saved before the "new ayah" tracks existed (when index
 * N was ayahs 1..N) to the index of the same recitation today.
 */
export function migrateLegacyTrackIndex(index: number): number {
  return index <= 1 ? index : index * 2 - 1;
}
