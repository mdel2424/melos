# Melos

Personal music-discovery research combining musical and contextual representations.

The [implementation plan](docs/implementation-plan.md) records the build order,
deliverables, current progress, and remaining experimental choices.

The [approved implementation decisions](docs/research/implementation-decisions.md)
describe the design; the [implementation status](docs/implementation-status.md)
records what actually runs and what still needs listener input. The current build
has a source catalog, original music CLAP and MuQ-MuLan encoders, a typed graph and
trained context baseline, exact joint retrieval, scoped feedback learning, and a
local listening/review interface. Recommendation quality is not validated yet.

## Run the discovery lab

Python 3.12 and `uv` are used for the tested CPU runtime. The separate `.venv`
inspection environment can remain in place. To reproduce `.venv-ml`:

```bash
sh scripts/setup-engine.sh
.venv-ml/bin/melos serve
```

Open <http://127.0.0.1:8000>. The server binds to loopback. Local playback uses
cataloged asset IDs. The three views support retrieval, identity review, and
correctable feedback. Start with **Context map** or **Sound map**; joint results
need recordings with reviewed performer/context joins. Unresolved uploader tags
are preserved and never silently turned into performer identities.

OpenRouter's base URL is automatic. Set these in the ignored `.env`, then restart
the server to enable natural-language planning, scoped preference-memory use,
and feedback interpretation:

```dotenv
OPENROUTER_API_KEY=your_key
OPENROUTER_MODEL=your_chosen_provider/model
```

Choose a model supporting JSON-schema structured outputs. Structured searches
and feedback work without a provider. The adapter validates returned IDs and
relation types and retains raw feedback separately from its interpretation. A
live provider/model comparison has not run; no OpenRouter model is selected by
default. Keep credentials out of committed files.

## Rebuild the local catalog and representations

The existing artifacts can be imported repeatedly without refetching them or
undoing identity reviews:

```bash
.venv-ml/bin/melos import pilot data/pilot/coverage-v1
.venv-ml/bin/melos import audio data/audio/20261015T230542924262Z
.venv-ml/bin/melos import history data/lastfm/supremerk/20261015T222806663550Z
.venv-ml/bin/melos status
.venv-ml/bin/melos reviews
.venv-ml/bin/melos export data/engine/catalog-export.json
```

Those dated directories are local, ignored artifacts. A fresh checkout first
needs the source snapshot/inventory commands below and the separate reviewed
AOTY/NTS observation files. Raw observations remain attributed and versioned.
Cross-source identity candidates require review; verification and rejection are
reversible. No human performer judgments have been invented for the supplied
files.

```bash
.venv-ml/bin/melos encode-audio --backend clap
.venv-ml/bin/melos encode-audio --backend muq-mulan
.venv-ml/bin/melos train-context --epochs 100
.venv-ml/bin/melos benchmark-audio
.venv-ml/bin/melos outcomes
```

Encoding downloads checkpoint weights on first use. Original CLAP uses LAION's
`music_audioset_epoch_15_esc_90.14.pt` with its official HTSAT-base implementation;
MuQ-MuLan uses `OpenMuQ/MuQ-MuLan-large`. Both retain three deterministic ten-second
segments and a pooled vector. Hashes, checkpoint/dependency revisions, numerical
library versions, and preprocessing determine the cache. A complete healthy
feature set activates atomically. Failed/missing features remain visible.

The tested Hugging Face `laion/larger_clap_music` conversion produced nearly
identical music/noise/silence vectors and was quarantined. The original CLAP
checkpoint passes that sanity check. This is an observed implementation result,
not a general claim that one audio model is better for this listener.

Cached, bounded catalog expansion is available through:

```bash
.venv-ml/bin/melos extend-lastfm --per-interest 20
```

It stores its plan and at most two requests per selected source label, reuses
successful responses, and spaces requests by one second. AOTY/NTS imports use
the reviewed local observations; this command does not perform bulk scraping.

Search and ablation requests are JSON files matching `Request` in
[`melos/retrieval.py`](melos/retrieval.py). Obtain source/recording IDs through
the interface's `/api/seeds` endpoint or the catalog export:

```bash
.venv-ml/bin/melos search data/engine/my-request.json
.venv-ml/bin/melos ablation data/engine/my-request.json
```

The database defaults to SQLite because this host has no PostgreSQL service.
SQLAlchemy also supports a `MELOS_DATABASE_URL` using PostgreSQL after installing
`.[postgres]`; that integration has not been exercised here. Retrieval is an exact
scan at pilot scale. An approximate pgvector index is deferred until recall and
latency measurements justify it.

Model/code licenses and input recordings remain separate. MuQ's released weights
have noncommercial qualifications; see the [official model repository](https://github.com/tencent-ailab/MuQ).
The [LAION checkpoint instructions](https://github.com/LAION-AI/CLAP#pretrained-models)
identify the original music model. The current pilot is a local research build.

## Source-audit tooling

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

Run the full checks with:

```bash
.venv-ml/bin/python -m pytest -q
node --check melos/static/app.js
```

The original audit tests are included in this suite. Engine tests use pytest
and isolated synthetic fixtures; they never insert imagined preferences into
the real listener catalog.
