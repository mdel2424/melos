> **October 17 update:** the current checkout now uses the 34,693-file local library.
> See [current library implementation](library-implementation.md) for actual
> imports, running indexing, verification, local mode, and missing source inputs.
> The October 15 pilot results below are historical; its private data was absent
> from this checkout.

# Implementation status

October 15, 2026 (Toronto). This records implementation and engineering checks,
not a successful discovery experiment. [Run instructions](../README.md) and the
[approved plan](implementation-plan.md) describe the interfaces and next trial.

## What runs

| Component | Implemented behavior |
| --- | --- |
| Catalog | SQLite locally, portable SQLAlchemy schema; source-local artist/recording identities, exact-file assets, immutable attributed evidence, typed relationships, and reversible reviews. |
| Sound | Original music CLAP and MuQ-MuLan; three deterministic segments, retained segment vectors and pooled vectors, checkpoint/dependency/version-aware caches, and atomic feature-set activation. |
| Context | Bounded typed traversal including artist → episode → other artists and recurring shows/curators; a small two-layer relation-aware graph encoder trained on source relatedness. |
| Joint retrieval | Exhaustive calibrated additive scoring over the eligible catalog. Explicit sound/context weights override learned defaults. Segment matching has its own exhaustive score and timestamps. Missing coverage remains visible. |
| Adaptation | Scoped query-vector updates, a regularized pairwise fusion model, conditional source/curator utility, personal lesson memory, familiarity corrections, and reversible event replay. |
| Language | OpenRouter structured search planning and feedback interpretation; bounded local entity menus, validated IDs/relation types, raw/parsed feedback provenance, and model/prompt version logging. |
| Interface | Local playback, entry-track/source links, comparisons, separate enjoyment/exploration feedback, mood observations, identity reviews, and feedback undo/restore. |
| Evaluation | Audio-neighbor/aggregation comparison, retrieval ablations, grouped holdout helper, presentation-time familiarity, and actual-outcome reports. No fabricated preferences enter the listener catalog. |

The code is in [`melos/`](../melos/). The tested CPU environment is pinned in
[`requirements-engine.lock`](../requirements-engine.lock). PostgreSQL is
configurable, but no PostgreSQL server or integration test was available on this
host. Exact retrieval is intentional at this catalog size; approximate indexing
and its recall checks remain future scale work.

## Actual corpus and execution

The imported catalog contains 2,735 source entities, 3,663 evidence records,
5,221 relationship observations, and 44 audio assets. The history importer stores
800 partial-snapshot observations, including album exposure, without treating
scrobbles as likes. The source expansion queried 40 labels, using 80 cached,
bounded Last.fm requests. Exposure is reviewed separately from familiarity;
an absent label in this incomplete snapshot does not establish unfamiliarity.

Last.fm similarities, AOTY relatedness, NTS episode membership, listed adjacency,
show membership, curator credits, raw uploader credits, verified performer
assignments, and identity links have different semantics. Repeated observations
of the same source relationship retain their evidence but share one graph edge;
they do not multiply endorsements. NTS captures remain partial tracklist
observations, rather than complete mixes or invented pairwise cliques.

Both active audio feature sets cover all 44 files with 512-dimensional vectors
and three segments per file. Cache replays reported **44 hits and zero new
encodings** for each backend. All 44 source hashes still match the read-only
inventory. No source audio was modified or uploaded.

The first tested converted `laion/larger_clap_music` checkpoint failed a sanity
check: music, noise, and silence had cosines above 0.99. Those artifacts are
quarantined. The replacement is the original
`music_audioset_epoch_15_esc_90.14.pt` checkpoint, loaded through LAION's official
HTSAT-base implementation. Its tested music/noise and music/silence cosines were
approximately 0.10 and -0.08. MuQ-MuLan also passes the gross-collapse check.
This establishes that these paths produce differentiated representations; it
does not establish useful recommendations.

The original CLAP and MuQ-MuLan top-ten neighbor sets overlap by about **59%** on
this sample. Pooled-versus-segment neighbor overlap is approximately 81% for
CLAP and 83% for MuQ-MuLan. These are engineering comparisons, not accuracy
scores or a reason to declare a winner. No actual listening judgments exist yet.

The context baseline has trained on the current graph. Evaluation bundles
reversed and alternate attribution edges for the same entity pair; held-out
answer edges are absent from message passing and degree features. Sampled
unobserved source alternatives are not personal dislikes. The current diagnostic
is within-graph link prediction, not artist-held-out discovery validation.

## Feedback and control contracts

- A comparison changes default fusion only when both presentation-time branch
  scores were available. Single-branch judgments can update that query without
  inventing a cross-branch tradeoff.
- A confirmed liked track establishes familiarity afterward. Its original
  presentation state remains unchanged, and knowing an artist is not a dislike.
- Session feedback stays in its session; interest feedback follows that interest.
  Relevant global preferences and factual familiarity persist across sessions.
- Sliders retain their explicit meaning. Corrections deactivate prior updates
  and replay the remaining events, rather than approximating an inverse update.
- Paid-promotion reports and verified evidence remain distinguishable weighted
  signals. Eligibility is retained; unknown provenance is not a negative fact.
- Valence/energy matching requires actual listener labels and a calibration gate.
  Loudness and generic audio similarity are not presented as emotion estimates.
  The initial small leave-one-out gate is exploratory, not independent validation.

## Validation and remaining inputs

The 44 passing regression tests exercise wrong/cyclic identity joins, rollback, missing
coverage, exact compromise retrieval, immutable presentation features, immediate
scoped updates, corrections, familiar-artist suppression, source-cache replay,
non-independent source observations, source/curator paths, provider schemas, and
credential-safe errors. Synthetic fixtures are isolated from the real catalog.

HTTP smoke checks against a temporary copy of the real catalog returned ten
audio results, ten context results with entry tracks, and an explicit empty joint
slate when required joins were missing. Range playback returned 206 with the
requested bytes. Static JavaScript passes syntax checking. No browser surface
was exposed to the computer-use tools, so visual browser QA remains unverified.

The implemented joint retriever has **no eligible real joint discoveries yet**:
local performer assignments are still proposed. There are 151 review links:
one documented wrong-artist match is rejected, and the remaining proposals await
review. The supplied recordings also lack broad coverage of the two pilot
interests. The interface prioritizes audio performer proposals in its review
queue. Review the joins, add suitable recordings from more artists, and retrain
the context model after graph/identity changes.

OpenRouter's base URL and configuration fields are ready. A key and model ID
have not been supplied, so the live language path and model comparison have not
run. Structured controls and numerical feedback work locally. LLM reranking,
broader projection training, and larger-model fine-tuning remain experiments to
justify with real judgments, rather than silent additions to this baseline.

The controlled frozen-versus-adaptive trial, real emotion calibration, backend
selection, unfamiliar-artist discovery quality, and later retention still require
the listener. Local reports under `data/engine/evaluation/` record the actual
benchmarks and checks; those private artifacts are ignored by Git.
