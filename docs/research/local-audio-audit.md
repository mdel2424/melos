# Local audio inventory

October 15, 2026. The user supplied
`/home/mdel2424/dev/soundcloud-dl/Music Files` for inspection. Source files were
read without modification. The final inventory is in the ignored local directory
`data/audio/20261015T230542924262Z/`.

| Observation | Result |
| --- | ---: |
| MP3 files | 44 |
| Metadata readable | 44/44 |
| Full first-audio-stream decode completed | 44/44 |
| Total decoded audio | 2 hours, 17 minutes, 6 seconds |
| Source file bytes | 163,683,941 |
| Sample rate | 44,100 Hz for all files |
| Channels | Stereo for all files |
| Reported bitrate | 128 kb/s for all files |
| Original SoundCloud page references in tags | 44/44 |
| Byte-identical duplicates | 0 |
| Source hashes unchanged | 44/44 |

`Pre 22` contains 26 files, approximately 67.4 minutes; `Spook` contains 18
files, approximately 69.7 minutes. The shortest file decodes to approximately
94 seconds and the longest to approximately 613 seconds. Decoding every frame
checks readability, not perceptual quality, unique-recording identity, or
preference value. Hash deduplication detects identical files, not different
encodings, edits, or performances of the same music.

## Identity and provenance

The files contain titles and artist tags, but many artist fields name uploaders
or archive channels. For example, a Summrs feature is credited in a title while
the artist field identifies an archive uploader. The uploader can be useful
provenance without being the performer.

All 44 files retain a SoundCloud page reference in their `TXXX:purl` ID3 frame.
The inventory saves those references separately from performer candidates,
without copying URL credentials, query parameters, or fragments. No source URL
was fetched as part of the local file inventory.

Four files have an artist tag directly matching the pilot label Corbin. Six
additional files use `corbin smidzik`, and three use `spooky black`. MusicBrainz
documents the relationship between
[Corbin](https://musicbrainz.org/artist/ed90e969-f95f-40cc-8751-db2c467bf529)
and the [Spooky Black persona](https://musicbrainz.org/artist/e953bd12-54f8-437f-986f-4b17bb1e7499).
These thirteen files form an artist-family review group; their individual
recording identities and versions remain unresolved. The distinct persona IDs
are preserved as related entities.

A further ID check found that the supplied Last.fm Corbin artist MBID resolves
to a [Norwegian band](https://musicbrainz.org/artist/321093e4-3759-4c87-b0f8-1db9e5bcfec7).
That proposed join is recorded as unsuitable for the intended catalog, rather
than used to connect these files to unrelated context.

Two files mention Summrs and one mentions Izaya Tiji in a title or filename.
They are review leads, not automatic performer assignments. No clear coverage
of the guitar pilot interest was established from the inspected metadata.

Six titles contain version or mix markers: an OG version, a mix, a chopped
version, a remaster, a live recording, and a demo. Those titles remain intact.
The version-review artifact flags them without treating them as interchangeable
with an official studio recording. Other files may also require version review.

## What this collection supports

Use it as the first engineering fixture set for metadata ingestion, uploader
versus performer handling, source provenance, decoding, model-specific resampling,
multi-segment audio encoding, and nearest-neighbor inspection. It offers a useful
Corbin-centered subset and additional rap material beyond the fixed pilot sample.

The agreed two-interest discovery evaluation still needs broader recording
coverage, verified recording/context joins, and actual listening judgments.
Keep that evaluation separate from whether an encoder runs successfully on
these 44 files. No audio model was downloaded, no embeddings were computed,
and no preference or recommendation-quality claim follows from this inventory.

## Reproduction

The inventory uses Mutagen 1.48.1 for metadata and PyAV 19.0.1 for decoding.
Dependencies are pinned in `requirements-audio.txt` and installed only in the
project's ignored `.venv`. All generated reports remain under ignored `data/`.
The tool rejects an output directory inside the source library and verifies
source hashes before and after inspection. Tests cover separation of uploader
credits and name mentions, URL parameter removal, source-directory protection,
and failed versus completed decoding counts.
