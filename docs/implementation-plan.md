> **October 17:** local-library ingestion, resumable background indexing, a
> simplified interface, and expanded verification are implemented. See the
> [current library report](library-implementation.md). Full-library embeddings
> continue building; live context inputs and listener quality judgments remain
> distinct from application completion.

# Implementation plan

Updated October 15, 2026. This turns the
[approved architecture](research/implementation-decisions.md) into an execution
sequence. The algorithm and its evaluation take priority over the application.

## Current state

Completed: repeatable Last.fm snapshot collection, a 50-artist coverage audit,
2,500 source similarity observations, focused AOTY/NTS evidence checks, and
metadata/full decoding checks on 44 local audio files. Forty-four regression tests pass.
The local files provide an engineering sample; broader recording coverage is
still needed for the approved underground-rap and emo/indie-guitar trial.

The catalog, both real audio backends, a trained context baseline, exact joint
retriever, scoped preference updates, OpenRouter adapter, and local listening
interface are now implemented. See [implementation status](implementation-status.md)
for actual execution results and current data limits. A real listening trial,
backend selection, and adaptive-discovery quality evaluation remain outstanding.

## Implementation structure

Build a Python package with catalog, audio, context, retrieval, feedback, and
evaluation modules. Keep the existing scripts as reproducible command-line entry
points and move reusable behavior into the package as each component develops.

Use typed catalog/relationship tables and versioned feature artifacts. The
recommended persistent store remains PostgreSQL with pgvector; start retrieval
comparisons with exhaustive scoring on the small catalog. Add approximate indexing
when measured catalog size or latency warrants it, checking recall against the
same exhaustive score. A dedicated graph database is not a prerequisite.

## 1. Establish the shared catalog and identity joins

Import the existing raw artifacts without fetching them again. Represent source
entities separately from verified catalog entities: artists/personas, releases,
recordings/versions, local audio assets, episodes, shows, and curators. Preserve
uploader credits and source URLs. Store aliases and cross-source matches as
attributed, reviewable relationships rather than destructive name replacements.

Attach local assets by content hash. Keep proposed artist/recording matches,
verified matches, unresolved cases, and rejected joins distinct. Correct the
documented same-name ID mistakes before using those joins to associate audio
with context. Listening exposure, confirmed familiarity, and preference remain
separate user state.

**Deliverable:** an inspectable catalog export and a review queue. Every proposed
audio/context join has provenance and a resolution state; changing a join can
invalidate dependent artifacts without rewriting the original source records.

## 2. Build and compare the sound retrievers

Define a common audio-backend interface for music-specific CLAP and MuQ-MuLan.
Decode, convert channels, and resample according to each backend. Select multiple
segments deterministically, retain segment vectors, and cache outputs using the
source hash, checkpoint revision, preprocessing, and segment configuration.
Initially keep both audio backbones frozen.

Use the 44 files to exercise encoding, version handling, and exact neighbor
search. Compare a pooled representation with segment matching. Get real
listening judgments before selecting the backend or aggregation method. Add
verified recordings across both interests for the quality comparison; successful
encoding of this small collection is an engineering result.

**Deliverable:** a reproducible command returning real neighboring recordings,
their audio scores, and matched segments, with failures and missing inputs visible.

## 3. Build the context graph and its learning baseline

Import Last.fm artist/track similarity, AOTY artist/album similarity where
verified, and NTS membership/adjacency as different relationship types. Preserve
source ranks, scores, dates, and evidence references. Episode nodes retain the
curated group context; broad mixes do not become unqualified pairwise similarity.
Extend collection through bounded, cached source adapters as access permits.

Implement direct typed graph traversal as the baseline. Train a small
relation-aware graph encoder on supported relation tasks once the graph and
identity checks are adequate. Keep artist/release/recording roles distinct and
support new entities through their available features and neighborhoods.
Source supervision teaches relatedness; personal judgments teach discovery value.

**Deliverable:** contextual neighbors and inspectable paths from either baseline
or learned embeddings. Held-out relation tests exclude answer-bearing edges from
inputs; missing edges and unheard artists are not treated as verified negatives.

## 4. Implement the shared query and joint retrieval score

Represent the request as seed recordings/artists, musical and contextual targets,
user controls, session state, and relevant preference memory. The LLM translates
natural language into this structured target; query encoders/projectors produce
vectors for the separate sound and context spaces.

Begin with a calibrated additive score:

```text
score(request, recording) =
    sound_weight(request) * sound_match(request, recording)
  + context_weight(request) * context_match(request, recording)
```

Use this objective during retrieval. Query-side weighting of concatenated branch
vectors gives the corresponding joint inner-product search for the pooled model.
Measure any richer multi-vector or nonlinear variant against its own exhaustive
score. Preserve explicit controls and report coverage/uncertainty separately from
value; sparse documentation must not automatically become a low-quality label.

**Deliverable:** one retriever with visible branch scores and reproducible query
state. It can retrieve the best combined matches even when they do not appear at
the top of either separate neighbor list. The user can change context while
preserving the requested musical target.

## 5. Add the adaptive listening loop

Add a minimal single-user review interface after the retrieval runner works.
Support listening links/local playback, comparisons, dimension-specific feedback,
familiarity corrections, and natural-language explanations of a judgment.

Record raw feedback and its scoped interpretation. Update session targets,
preference memory, and eligible small fusion/projection parameters before the
next retrieval. Keep temporary mood separate from lasting taste, and confirmed
familiarity separate from dislike. Train a regularized preference model from
actual comparisons; consolidate broader query/context training periodically.

**Deliverable:** a correction changes the next search, persists at the intended
scope, and can be reversed. Musical enjoyment and desire to explore an artist
are measured separately. LLM reranking is a later controlled comparison.

## 6. Run the discovery evaluation and expand the catalog

Expand beyond the already-exposed audit anchors to eligible unfamiliar artists,
including promising artists with thin documentation. Extend listening-history
coverage and obtain explicit familiarity corrections as needed. The current
ranking snapshot is not a complete familiarity or liked-track history.

Compare audio-only retrieval, graph traversal, learned context, static joint
retrieval, and feedback-adaptive joint retrieval with matched catalog access and
judgment budgets. Hold out artists, episodes, source origins, or time periods as
appropriate. Check musical fit with explanations hidden, contextual evidence
support, exploration interest, control fidelity, and later return.

**Deliverable:** evidence about which components improve this listener's
discoveries, together with coverage and uncertainty limits. Expand the application
and train larger models in response to measured bottlenecks.

## Decisions still made through measurement or missing inputs

- Audio checkpoint winner, segment aggregation, and projection sizes.
- Context-model capacity and sufficient graph coverage for its training tasks.
- Fusion calibration and whether richer interaction improves relevant-artist recall.
- Acceptable full-query latency at broader catalog sizes; both backbones now run on this CPU host.
- The additional recordings and judgments needed for the two-interest trial.
- OpenRouter model selection through a small task evaluation; provider integration is implemented, credentials/model are unset.

These choices do not require reopening the approved two-map architecture. The
next validation milestone is reviewing the audio/context joins, adding recording
coverage across both interests, configuring an OpenRouter model, and collecting
actual listening judgments through the implemented interface. These steps are
needed to choose representations and evaluate discovery quality.
