# Melos

Personal music-discovery research combining musical and contextual representations.

The [approved implementation decisions](docs/research/implementation-decisions.md)
describe the current design; the [research documents](docs/research/) provide
background. The recommender and model training have not started.

The [first pilot coverage report](docs/research/pilot-feasibility.md) records a
50-artist Last.fm pass and focused AOTY/NTS checks for the approved interests.
The [local audio inventory](docs/research/local-audio-audit.md) records the first
44-file engineering sample, decode results, and unresolved recording matches.

To capture a small, read-only Last.fm snapshot for the pilot, copy `.env.example`
to `.env`, set `LASTFM_API_KEY`, and run with Python 3:

```bash
python3 scripts/lastfm_snapshot.py --user supremerk
```

This uses ten sequential API requests, spaced by at least one second, with up to
two retries for transient failures. Authentication and rate-limit errors stop the run. It saves
rankings for three periods, six-month album rankings, and the first page of loved
and recent tracks, with request parameters and fetch dates. It does not import
the full scrobble history or infer confirmed likes from play counts. Raw responses
and the completion manifest are saved under `data/lastfm/`; `.env` and local data
are ignored by Git. The API key is excluded from saved request metadata and error
messages.

If the API is temporarily unavailable, the successful responses remain on disk.
Resume with the same user and limit to fetch only missing responses:

```bash
python3 scripts/lastfm_snapshot.py --user supremerk --resume data/lastfm/supremerk/SNAPSHOT_TIMESTAMP
```

Only a snapshot with `manifest.json` has completed all ten requests. When resumed,
each response retains its actual fetch date; rolling rankings can change between
requests. The recent-track cutoff remains the original run's start time.

Audit the fixed pilot sample against a completed snapshot:

```bash
python3 -m scripts.audit_pilot --snapshot data/lastfm/supremerk/SNAPSHOT_TIMESTAMP
```

The collector caches request parameters and responses under
`data/pilot/coverage-v1/`, preserves typed similarity observations, and reports
coverage separately for the two interests. Repeating the command reuses successful
responses and retries missing ones. The manually reviewed secondary-source
observations and identity checks are separate local artifacts; the collector does
not scrape AOTY/NTS or resolve identities automatically.

To inspect a local audio library, install the pinned inspection dependencies in
the project environment and run the read-only inventory:

```bash
python3 -m venv --without-pip .venv
python3 -m pip --python .venv/bin/python install -r requirements-audio.txt
.venv/bin/python -m scripts.inventory_audio "/path/to/music" --decode
```

This saves metadata, sanitized source links, hashes, decode results, and provisional
pilot matches under ignored `data/audio/`. It preserves uploader credits, artist
aliases, and version titles for review. Audio models and embeddings are not
included in this inspection command.

Run the checks with:

```bash
python3 -m unittest discover -s tests -v
```
