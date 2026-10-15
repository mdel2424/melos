**Adaptive music discovery: the proposed learning algorithm**

Research and design as of October 15, 2026. This is an algorithm specification and experiment plan; nothing here has been trained or validated for this user. It incorporates the [confirmed preferences](/home/mdel2424/dev/spotify/docs/research/discovery-requirements.md) and builds on the broader [research memo](/home/mdel2424/dev/spotify/docs/research/music-discovery-research.md), which documents audio representations, cultural evidence, source access, and platform constraints.

The proposed system learns from each interaction at two connected points: which artists and curators to search next, and which retrieved artists and entry tracks to select. An LLM interprets nuanced feedback, retrieves relevant past preference lessons, plans searches, and evaluates evidence-supported candidate tradeoffs. A lightweight statistical model maintains learned preferences and uncertainty. Immediate adaptation uses memory and small model updates; larger model training consolidates lessons when sufficient reliable examples exist.

Promotion is a weighted signal. One confirmed liked song is sufficient to mark an artist familiar. Discovery defaults to unfamiliar artists, including a provisional 30% allocation for promising newcomers with limited documentation. Emotional similarity starts with valence and arousal/energy. Artist-level significance is sufficient, provided a suitable entry track exists.

**The persistent state should contain several distinct objects.**

| State | What it represents | What changes it |
| --- | --- | --- |
| Interest clusters | Multiple enduring musical interests, their representative tracks, and recent activity. | Permitted listening history, explicit preferences, and subsequent outcomes. |
| Session target | Current seed, emotional target, discovery direction, and slider settings. | Current request and feedback scoped to this session. |
| Familiarity map | Confirmed familiar, probable exposure, explicitly unfamiliar, and uncertain artists. | Confirmed likes, direct corrections, and weaker history-based evidence. |
| Preference memory | Specific past examples and reusable, qualified lessons with supporting event IDs. | User feedback, later corrections, and outcomes that support or contradict a lesson. |
| Preference model | Context-conditioned utilities for sound, emotion, distinctiveness, significance, and promotion provenance. | Direct comparisons and dimension-specific feedback, with regularization and uncertainty. |
| Retrieval-path utility | How useful a particular curator, episode neighborhood, or relationship type is for this user in a particular context. | Observed discovery outcomes, with cautious attribution when paths overlap. |

Private preference state must remain distinct from shared catalog evidence. “This sounded derivative to me” is a useful user judgment; it does not become a public factual claim that the artist copied someone. A liked track changes familiarity without proving affection for every release by that artist. A temporary mood change should not rewrite enduring preferences.

**Last.fm can provide the initial history, including changes over time.** Its recent-tracks method exposes dated scrobbles with pagination and timestamp ranges, allowing historical backfill and subsequent incremental updates. A currently playing entry should not be counted as an additional completed historical event. The top-artists method provides overall and shorter-period summaries; the event history is more useful for custom temporal analysis. These are documented technical capabilities, subject to the source conditions described in the research memo. [Recent-tracks API](https://www.last.fm/api/show/user.getRecentTracks), [top-artists API](https://www.last.fm/api/show/user.getTopArtists).

Construct separate long-term and recent interest representations instead of reducing several years of listening to one top-artists list. Look for repeated returns, bursts of interest, and sustained listening across different periods. Use diminishing returns for repeated plays so one heavily repeated track does not dominate the whole profile. Cluster musical interests using catalog representations where available; chronological adjacency alone does not establish a coherent session or a discovery relationship. Preserve gaps and uncertain artist matches rather than silently inventing continuity.

Scrobbles do not provide the alternatives the listener saw, why playback began, or a reliable record of rejected recommendations. Treat them as positive exposure evidence with uncertain preference strength. Do not infer a dislike from an unplayed artist. Last.fm loved tracks are separately available and must not be equated with Spotify liked tracks. A confirmed like obtained through an appropriate source can establish familiarity; otherwise leave that inference qualified. [Loved-tracks API](https://www.last.fm/api/show/user.getLovedTracks).

The first profile should expose a few representative interests for correction. History can initialize which music the user knows and tends to revisit; it cannot independently reveal why they consider one artist substantive and another shallow. Those distinctions require the user's comparisons and contextual evidence. The origin and permitted use of imported records still matter; routing information through Last.fm does not itself settle every upstream restriction.

**NTS should supply discovery paths, rather than a single prestige feature.** Public artist pages list episodes featuring the artist, as illustrated by [NTS's FFT page](https://www.nts.live/artists/57209-fft). The useful retrieval structure is:

```text
seed artist → episodes containing their tracks → other artists in those episodes
                                       ↘ recurring show / host → further episodes
```

Represent each episode as a group selection with track and artist membership, date, show, host where established, and available thematic context. Expand first through relevant episodes; broad show histories provide additional candidates with lower initial specificity. Preserve tracklist position when available, but adjacent listed tracks need not imply a special relationship. A very eclectic episode should not make all its artists acoustically interchangeable.

Normalize for episode size, prolific hosts, repeated selections, and overlapping discovery paths. An artist occurring across distinct relevant curators can be a stronger lead than repeated plays by one host, without becoming automatically more important. Keep a play, a guest appearance, and a documented collaboration as different facts.

Learn curator usefulness conditional on the musical interest and current goal. A host can be excellent for one kind of discovery and unhelpful for another. A successful track gives limited evidence about its route; one disliked track should not condemn an entire show. If several sources retrieved the same artist, record that overlap rather than assigning each source full credit. Bounded randomized exploration can later improve attribution. This is the proposed retrieval design; systematic NTS ingestion remains dependent on an appropriate access and reuse basis.

**Each interaction should drive the following loop.**

1. **Interpret the request against relevant memory.** Retrieve prior examples and qualified preference lessons matching the active interest, emotional target, and discovery intent. Let the LLM produce a structured search plan, including which dimensions to preserve and which to vary. Explicit slider settings remain authoritative.
2. **Search complementary neighborhoods.** Execute audio/emotion retrieval where audio use is permitted, cultural graph searches, NTS episode expansion, and suitable artist relationships. Use learned route utilities to allocate search effort while preserving some coverage of alternative routes. Suppress confirmed familiar artists in discovery mode before spending most of the shortlist budget on them.
3. **Compare artist-and-track proposals.** Each proposal needs an unfamiliar artist, a musically appropriate entry track, relevant cultural evidence, and uncertainty indicators. Combine a context-conditioned numerical ranker with an experimental LLM reranker or utility refiner on a bounded shortlist. Give the LLM measured musical features and claim IDs, and validate its outputs. Missing evidence should remain missing rather than becoming an invented originality judgment.
4. **Select a controlled slate.** Balance fit, contextual value, redundancy, and exploration. The roughly 30% evidence-poor allocation is a soft target, conditioned on having plausible candidates. Known promotion can reduce a proposal's value but cannot make it automatically ineligible. Unknown promotion provenance should not receive a fabricated organic endorsement.
5. **Interpret actual feedback into scoped events.** Store the raw observation and an LLM-produced structured interpretation: target artist/track, affected dimensions, positive/negative/neutral judgment, session or persistent scope, and supporting text. Apply clear corrections immediately. Ask a targeted question only when an ambiguity would materially change the update. An LLM's confidence number alone is not calibrated certainty.
6. **Update and search again.** Change familiarity, session target, applicable preference estimates, memory, and cautiously attributed route utility. Rerun retrieval when the requested direction changes; reranking a stale pool cannot find artists absent from it. Preserve event provenance so a correction can undo an erroneous update. Later revisit outcomes can revise the earlier judgment.

For explicit comparisons, a small model can estimate the probability that artist-and-track proposal A is preferred to B:

```text
P(A preferred to B | user, request) = sigmoid(
    utility(user, request, A) - utility(user, request, B)
)
```

Start with regularized context-dependent weights and update them from actual comparisons. Retain uncertainty through a Bayesian approximation or a small model ensemble if useful for exploration. Richer learned fusion can follow measured failures of this baseline. A single-item reason such as “wrong energy” supplies a dimension-specific observation; it does not create a fabricated comparison with an unheard alternative. Keep musical enjoyment and desire to explore the artist as separate outcomes. This statistical design is an engineering proposal, not a claimed result from the LLM papers.

Use the user's participation strategically. When two plausible recommendations differ mainly on a tradeoff the model does not understand, select a comparison expected to resolve that uncertainty. The LLM can turn the competing explanations into a concise question, while the numerical model estimates whether the answer could materially change future rankings. Include closely matched sound with different contextual support, and similarly supported artists with different emotional fit. Avoid repeatedly asking about an already settled preference. Compare this active elicitation policy with ordinary optional feedback under the same interaction budget; its benefit is an untested proposal. Actual listening and the user's answer supply the label.

**Feedback needs distinct consequences.**

| Feedback | Immediate consequence | Persistent consequence |
| --- | --- | --- |
| “The mood works, but this feels like borrowed aesthetics.” | Preserve the affect target; search alternative artist/scene routes and reassess the contextual shortlist. | Store the example and a qualified distinctiveness preference. Generalization to other artists remains uncertain. |
| “Good artist, wrong energy today.” | Change the session's energy target. | Preserve the positive artist signal; avoid interpreting the temporary rejection as a stable dislike. |
| “I already have a song liked.” | Mark the artist familiar and replace the discovery slot. | Update familiarity without adding a negative taste label. |
| “Apparently this was promoted.” | If supported, update promotion provenance and its contribution to the score. | Learn the user's response to that cue; retain eligibility. The allegation and verified evidence remain separate. |
| “This is exactly the sort of artist I wanted.” | Expand nearby promising paths while maintaining slate variety. | Strengthen the relevant preference lesson and cautiously update the route's contextual usefulness. |

When a newly recommended artist becomes familiar because the recommendation succeeded, record familiarity at presentation and afterward separately. Familiarity suppression should prevent unnecessary future discoveries of that artist, while the successful discovery remains positive training evidence.

**The recent LLM work supplies concrete mechanisms to test.**

| Research | Mechanism worth adapting | Experiment and limitation |
| --- | --- | --- |
| [CRAVE, EMNLP Findings 2025](https://aclanthology.org/2025.findings-emnlp.119/) | Reflect on historical recommendations and feedback to construct retrievable preference lessons. | Compare personal lesson memory with raw-history retrieval and fixed profile summaries. The paper studies movie conversations; its learned collaborative retrieval needs substantially more data than one user's initial feedback. |
| [MemInsight, 2025](https://arxiv.org/html/2503.21760v1) | Structure memories with task-relevant semantic attributes. | Test whether attributes improve retrieval of applicable feedback. Its movie experiments include persuasion-based evaluation; persuasiveness is not our discovery objective. |
| [LISTEN, IJCAI 2026](https://www.ijcai.org/proceedings/2026/403) | Refine a utility function or compare candidates in small tournaments using language-model judgments. | Ground comparisons in measured fit, retrieved evidence, and actual user preferences. Transfer from the paper's general selection tasks to music is unvalidated. |
| [RAR, April 2026 preprint](https://arxiv.org/html/2604.04457v2) | Train retrieval using the quality of downstream LLM-ranked results. | Test whether feedback improves candidate recall, beyond reranking a fixed pool. Its movie experiments use ranking rewards against benchmark targets; they do not establish online learning of cultural value. |
| [JAM, RecSys 2025](https://arxiv.org/html/2507.15826v1) | Combine enduring user taste, current query, and multimodal item representations. | Add affect and cultural-evidence branches; compare with fixed fusion. Those added branches are our proposed extension. |
| [SPDD, KDD 2026](https://research.atspotify.com/publications/stochastic-primal-dual-decoding-for-multiobjective-generative-recommender-systems) | Adjust objective pressure during generative list construction. | Test user controls and exploration targets against conventional constrained selection. This is inference-time control, distinct from learning user preferences across interactions. |

Our proposed research contribution is the coupling of these ideas for culturally contextual music discovery: user-grounded preference lessons guide graph and multimodal retrieval, real feedback improves route allocation and ranking, and the selected list obeys explicit user controls. A more specific hypothesis is that a rejection of an acoustically close suggestion can teach a reusable, context-sensitive distinction about artistic identity without suppressing the sonic or emotional features the user liked. A second is that learning which episode and curator paths work for the user improves unfamiliar-artist discovery more than treating NTS play counts as a generic authority score. Neither hypothesis is established by assembling the components.

**Learning operates on three timescales.** Before the next recommendations, update session state, familiarity, memory, and eligible lightweight preference parameters. Across sessions, consolidate supported lessons, retain contradictory examples, and distinguish stable preferences from recent interests. Periodically, once representative feedback and held-out evaluation justify it, tune a retrieval adapter, reranker, or LLM planning adapter. Timing should follow data quality and measured improvement, rather than an arbitrary nightly retraining schedule.

LLM fine-tuning remains a serious option. Suitable targets are interpreting subtle feedback, choosing productive search paths, and making faithful candidate tradeoffs. Supervised adaptation can teach reviewed state changes and tool plans; preference optimization can compare executable plans or ranked slates with reliable outcome labels. Do not treat an unexecuted alternative as having a known user reward. Repeated real feedback should anchor any reward model used to expand training pairs. [Spotify's preference-optimization research](https://research.atspotify.com/2025/9/personalizing-agentic-ai-to-users-musical-tastes-with-scalable-preference-optimization).

User simulation can test dialogue flows or generate training variations, but cannot supply the final evidence that recommendations satisfy this listener. The 2026 SMTPO preprint explicitly addresses drift between simulated feedback and actual preferences, reinforcing the need to validate against real interactions. [SMTPO](https://arxiv.org/abs/2604.03671).

**Evaluation must demonstrate adaptation, including its failures.** Run a temporal comparison between the same system with frozen personalization, numerical updates alone, added preference memory, and added retrieval adaptation. Give variants comparable candidate access and feedback budgets. Score the next unseen recommendations before using their feedback to update that variant. Hold out artists and freeze cultural evidence to its evaluation date where appropriate. Preserve the distinction between an artist unknown at recommendation time and familiar afterward.

Measure successful unfamiliar-artist discoveries, musical/emotional fit, willingness to explore further, later retention, response to corrections, and unintended preference drift. Track how many informative interactions each method needs. Add tests where a session-only mood change should disappear, an “already known” correction should persist, promotion should change a score without triggering exclusion, and a poorly documented newcomer should remain discoverable. Compare source-dependent performance and run with prestige labels hidden to inspect whether the LLM is reasoning about fit or merely favoring familiar names.

A single user's sequential trial can establish personal usefulness, with uncertainty and exposure effects reported honestly. It cannot establish the universally best recommender. The first algorithm milestone is an inspectable feedback-driven research runner that can show why its next search and recommendations changed, followed by measured improvement in the user's discoveries.
