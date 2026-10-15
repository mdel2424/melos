# Approved implementation direction

Updated October 15, 2026 after the architecture discussion. These decisions
supersede conflicting proposals in the earlier handoff and research documents.
They describe the intended build; recommendation quality remains unvalidated.

1. **Learn a context map from typed relationships.** Start with a small
   relation-aware graph encoder and compare it with direct graph traversal.
   Last.fm similar artists/tracks, AOTY similar artists/albums, and NTS track
   adjacency and episode membership are distinct relation types. Keep artists,
   releases, recordings, episodes, shows, and curators as distinct entities.
   Retain source URLs, ranks/scores where available, dates, and positions in the
   underlying graph; learned vectors do not replace the source records.

2. **Build a separate sound map.** Compare a music-specific CLAP checkpoint
   with MuQ-MuLan using real listening judgments. Encode several segments per
   recording. Initially freeze the backbone and train compact personal
   projections. A checkpoint winner and segment aggregation method have not
   been selected. MuQ checkpoint licensing constrains deployment choices.

3. **Search using learned fusion.** Calibrate the two branches and learn
   request- and interest-dependent weights, while preserving the meaning of
   explicit user controls. Use the combined objective during candidate
   retrieval. For additive inner-product scores, concatenated item vectors and
   query-side weights permit joint maximum-inner-product search. A union of
   separate neighbor lists is a baseline that can miss the best combined match.
   Compare nonlinear or multi-vector interactions when a measured failure
   justifies the additional complexity.

4. **Separate relationship learning from personal preference learning.**
   Source relations supervise relatedness; actual listening judgments supervise
   personal discovery value. A missing graph edge is not a verified negative
   relation. An unheard artist is not disliked. Published similarity lists do
   not expose the underlying audience histories. Co-curation and similarity
   are not automatic evidence of originality or influence.

5. **Adapt on several timescales.** Update session targets, retrieval queries,
   preference memory, and eligible small user parameters immediately. Keep
   temporary mood separate from durable preferences. Periodically consolidate
   reliable feedback into projection, query, and context models, using held-out
   evaluation and preserving correctable feedback provenance.

6. **Use an LLM inside the search loop.** Interpret requests and feedback,
   retrieve relevant preference lessons, and produce a structured target for
   the learned query encoder. Initial candidate retrieval and scoring are
   learned numerical operations. LLM reranking or fine-tuning is a later
   controlled experiment if it adds measurable value.

7. **Audit a small real-interest pilot first.** Begin with 50–100 artists
   across two contrasting interests from the listener's actual history.
   Inspect identity resolution, context relations, available audio, suitable
   entry recordings, and expansion effort. Research datasets support model
   development; actual listener judgments evaluate personal discovery.

The user approved underground rap and emo/indie guitar music as the pilot
interests. `config/pilot-artists.json` fixes an initial coverage sample of 25
artist labels in each area, all supported by the listening snapshot. The sample
includes artist projects and solo projects as separate provisional identities.
It is a coverage sample, not a set of unfamiliar-artist recommendations.

The read-only `scripts/lastfm_snapshot.py` captures bounded listening summaries;
`scripts/audit_pilot.py` audits source similarity links and track candidates for
the fixed sample. Neither imports the full scrobble history, resolves recording
identities, infers confirmed likes, or implements the recommender.

See the [multi-view retrieval research](multiview-retrieval-research.md) for
the literature, scoring derivation, and evaluation hypotheses. The broader
[requirements](discovery-requirements.md) remain applicable, including
unfamiliar-artist discovery and a soft exploration allocation for artists with
thin documentation. Source access and audio coverage are still empirical
dependencies of the pilot.
