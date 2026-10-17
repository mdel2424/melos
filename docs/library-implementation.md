# Local library implementation — October 17, 2026

The app runs at <http://127.0.0.1:8000>. Open **Discover**, search for a song,
choose it, and select **Find connections**. **Library** supports searching the
whole collection, playback, preparing a specific song, and artist-credit checks.
**Activity** shows feedback with undo/restore. Advanced retrieval controls and
source evidence remain available without filling the main listening flow.

## Imported collection

The read-only scan of `/home/mdel2424/Music/sc/Music Files` found 34,693 audio
files. It imported 34,689 readable files as 34,676 unique content-hashed assets;
13 additional copies were byte-identical. Four incomplete MP3 downloads could
not be read. The app lists those under **See files needing attention**. No source
audio was moved, rewritten, or uploaded. Embedded WAV artwork exposed a container
handling bug; it is fixed and covered by a real-file regression test.

The original pilot database, private snapshots, and model environments were not
present in this checkout. They were not silently reconstructed from the prior
status document. A fresh catalog and pinned CPU environment were built here.

## Sound map and indexing

Original music CLAP produces real three-excerpt embeddings. Its full-library
index is running in the app, publishing each completed artifact. More than 900
tracks were indexed during verification; this count continues to grow. MuQ-MuLan
was independently run on 24 recordings: all succeeded, and its music/noise/silence
health check passed. These checks establish functioning representations, not a
winning model or validated recommendation quality.

This computer has no usable CUDA driver. The complete CLAP build takes several
hours on its CPU. **Library** shows progress and an estimated remaining time.
Pause/resume reuses content/version-keyed artifacts. Preparing a specific song
moves it ahead of ordinary work. Closing the browser leaves the server working;
stopping the server interrupts the task, which can be resumed after restart.

Scanning is incremental and resumable. Cached scans do not reread unchanged
recordings. Exact-file copies deduplicate; moved copies can replace missing
paths. Edited/missing recordings cannot keep serving audio under an old content
hash or enter retrieval as available. Features activate incrementally after
health and numerical checks, so one bad file does not hide successful work.
A process lock prevents overlapping indexers for the same catalog. Local date
tags are preserved as unverified source years; era filters require actual known
release dates rather than assuming an upload date is a release date.

Audio-only retrieval uses exact scoring over available embeddings. SQL
projections, snapshot-based identity resolution, and incremental matrix caches
avoid loading all tag blobs or reopening every feature file per request. Audio
benchmarks use a bounded query budget and a shared candidate catalog, preventing
a full-library N × N allocation or misleading cross-backend coverage comparisons. Verified
artist diversity is preserved; unresolved results also avoid repeating the same
literal source credit. That credit is never treated as a verified performer.

## Context and local mode

The user requested local mode after OpenRouter returned HTTP 402. The API key
and model ID remain intact in `.env`; `MELOS_LANGUAGE_ENABLED=false` disables
language calls. Musical descriptions still use the local sound model. Structured
ratings, comparisons, scoped preference updates, and correction replay work
locally. Re-enabling the provider later requires setting that flag to `true` and
using **Reload connections**; funding/key limits must also permit requests.

A Last.fm API key is not configured in this checkout. Source enrichment is
implemented and cache-tested, but no live Last.fm fetch is claimed. Add the key
and use **Add context connections** for a bounded artist-similarity/entry-track
batch. Existing reviewed AOTY/NTS artifact importers remain supported. No AOTY/NTS
corpus or trained context model was present in this checkout.

Local source credits can be uploader accounts. **Check artist** records an
explicit, reversible performer assignment; it never fabricates a like. New
Last.fm label matches remain proposed until reviewed. Joint retrieval requires
actual audio/context coverage and identity joins; the interface explains missing
coverage rather than inventing a cultural map. A learned context model must be
trained against the resulting graph revision. Listening judgments are still
needed to validate unfamiliar-artist discovery and emotion matching.

## Validation

- Python regression suite: 57 tests, including actual WAV/ID3 files, changed and
  restored copies, range playback, cache replay, explicit artist assignment,
  indexing failures, cancellation, context-cache semantics, and local-mode bypass.
- Four DOM tests: initial selection, safe source-text rendering, listening gates,
  presentation-scoped feedback, credit failure recovery, and artist checks.
- Real-catalog integration against a temporary SQLite backup: ten audio results,
  MP3/M4A range responses, numerical feedback affecting the next search, and undo
  restoring the original score. The real catalog retains zero invented listener
  feedback events.
- Static JavaScript and Python syntax checks pass. Desktop and mobile layout
  rules are implemented, but no browser surface was available to the computer-use
  tool. Visual browser QA remains unverified; DOM tests are not a substitute.

Private execution details are saved in
`data/engine/evaluation/library-implementation.json` and the per-backend
`latest-run.json` artifacts. The earlier October 15 status is historical and
refers to a different local pilot corpus.
