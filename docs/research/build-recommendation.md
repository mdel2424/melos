**Build recommendation: a personal, adaptive music discovery engine**

Decision proposed October 15, 2026. Build a single-user research prototype with a small listening-and-feedback interface. Its purpose is to discover unfamiliar artists with musical fit and worthwhile contextual connections, and to improve subsequent discoveries through feedback. The algorithm is the main deliverable. This document selects a first implementation from the broader [research memo](/home/mdel2424/dev/spotify/docs/research/music-discovery-research.md) and [adaptive design](/home/mdel2424/dev/spotify/docs/research/adaptive-recommender-design.md); implementation has not started.

**The first usable experience.** The user selects a musical interest or seed, optionally describes the direction, and adjusts sound similarity, emotional similarity, cultural significance, and exploration. Return ten unfamiliar artists with one entry track each. Each result has a listening link, a short grounded reason, and an inspectable discovery route. Approximately three slots should support promising artists with limited documentation when suitable candidates exist. The other slots also favor unfamiliar artists; the split concerns evidence availability.

Feedback supports a simple positive/negative response, an already-known correction, a comparison between recommendations, and optional natural language. The next set must reflect the feedback. Confirmed likes establish artist familiarity; promotion is a weighted signal. Track enjoyment, artist discovery value, and later interest remain separate observations.

**Choose this engine architecture.**

| Component | First implementation decision |
| --- | --- |
| Taste initialization | Import permitted dated Last.fm history; maintain multiple interests, recent activity, and familiarity evidence. Add confirmed likes and direct corrections separately. |
| Musical representation | Start with frozen music-specific CLAP embeddings over rights-cleared audio, using multiple segments. Evaluate valence/arousal separately, with listener calibration; do not equate embedding similarity or loudness with emotional fit. |
| Cultural representation | Store dated, attributed claims and typed relationships between artists, releases, collaborators, episodes, shows, curators, and sources. Keep evidence confidence and documentation gaps explicit. |
| Candidate retrieval | Merge audio neighbors, NTS episode/show neighborhoods, artist/scene relationships, and semantic evidence search. Retain source ranks and paths. |
| Preference learning | Use a regularized context-dependent pairwise ranker and dimension-specific observations. Update immediately from eligible real feedback. |
| LLM policy | Interpret intent and feedback, retrieve applicable preference lessons, plan searches, and compare a bounded shortlist using measured fit and cited evidence. |
| List selection | Choose ten varied artist-and-track proposals with familiarity suppression, user controls, and the soft exploration target. |
| Learning record | Preserve raw feedback, inferred updates, presentation-time familiarity, retrieval provenance, and subsequent outcomes. Support corrections and replay. |

CLAP is a practical starting baseline, not a declared winner. Its maintainers publish a music-specific checkpoint. Compare another audio backbone such as MuQ on the same listening judgments if the initial model misses relevant similarities, using an appropriate license. Recent audio recommendation research finds that performance depends on the backend and downstream task. [CLAP release](https://github.com/LAION-AI/CLAP), [Tamm and Aljanaki, 2026](https://arxiv.org/html/2604.23077v1).

For an initial implementation, budget candidate retrieval in the hundreds and expensive LLM comparison in the tens. Start with a shortlist near thirty proposals and measure whether the ranker loses relevant candidates before it. These are adjustable engineering budgets, not research-derived optimal values.

**The LLM has three algorithmic responsibilities.** Adapt tool-planned retrieval from [TalkPlay-Tools](https://arxiv.org/html/2510.01698v4), preference-oriented lesson memory from [CRAVE](https://aclanthology.org/2025.findings-emnlp.119/), and bounded candidate comparison from [LISTEN](https://www.ijcai.org/proceedings/2026/403). These methods inform the implementation; their benchmarks do not establish our cultural objective. Choose the base LLM through a small reviewed evaluation of feedback interpretation, tool correctness, and grounded comparisons. Keep the provider swappable.

The important learning example is a rejected sonic neighbor: preserve the musical dimensions the user liked, record the specific contextual objection, change the search plan, retrieve different artist/curator neighborhoods, and evaluate whether the replacements work. The proposed contribution is learning this distinction and applying it to future discoveries while retaining explicit user control. There is no automatic universal originality classifier.

**Use a deliberately narrow initial corpus.** Aim for roughly 500 artists and 1,500–2,000 entry-track candidates across two contrasting interests selected from the user's actual profile. Use reviewed NTS episode neighborhoods, MusicBrainz identity/credit information, and a manageable set of usable critical and scene sources. Add a meaningful sample of poorly documented newcomers from the beginning. Track actual audio and evidence coverage; catalog size alone does not establish a useful experiment. Rights-cleared audio access and source feasibility are first-milestone deliverables. A metadata-only intermediate prototype cannot claim measured sonic matching.

Do not make launch depend on comprehensive RYM, AOTY, Reddit, or SoundCloud ingestion. Add individual sources as their access basis and marginal discovery value become clear. Their absence should be visible as a coverage limitation. Use Spotify listening links initially; direct Spotify-to-model personalization remains dependent on resolving the current developer-policy restrictions identified in the research memo. [Spotify policy](https://developer.spotify.com/policy).

**Keep the implementation compact.** Use a Python backend for ingestion, representations, ranking, and evaluation; PostgreSQL with pgvector for records and vector retrieval; and a minimal web review screen. Typed relationship tables and bounded traversal are sufficient for the initial graph. Run expensive enrichment in background jobs. Save evidence versions and model/prompt versions with each recommendation so its behavior can be inspected. [pgvector](https://github.com/pgvector/pgvector).

**Deliver in three milestones.**

1. Build the catalog and comparison runner: permitted history import, identity resolution, evidence records, usable audio sample, and audio/curator/hybrid baselines.
2. Build the adaptive loop: LLM feedback interpretation and preference memory, immediate ranker updates, changed retrieval, and the small review interface. Test session-only changes, familiarity corrections, uncertain newcomers, and promotion weighting.
3. Run a personal discovery trial with matched recommendation and feedback budgets. Compare a frozen hybrid with the adaptive engine; separately inspect the value of cultural selection, explanations, preference memory, and retrieval changes. Measure unfamiliar-artist discoveries, emotional/musical fit, desire to explore, and later retention.

The first release is ready for this trial when it reliably returns real, unfamiliar artist-and-track proposals, supports its contextual claims, respects the controls, and changes the next search appropriately after feedback. Recommendation quality remains an empirical question. Expand the catalog and app only after the trial identifies useful behavior and remaining failures.

Fine-tuning follows the measured bottleneck. Train the small preference ranker first; adapt retrieval if candidate recall is weak; consider supervised or preference-based LLM adaptation when recurring interpretation, planning, or selection errors have reliable examples. Full-model music pretraining, a large multi-agent architecture, and an end-to-end generative music model remain later research options. The first build already uses LLMs inside retrieval and selection and learns continuously through memory and lightweight model updates.
