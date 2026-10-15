# Project handoff: adaptive music discovery

This is a self-contained handoff distilled from the project-planning conversation, exported at the user's request on October 15, 2026. It preserves the user's requirements, the research direction, the proposed build, and unresolved decisions. It is not a verbatim transcript. It should remain useful when copied alone into a new repository.

The project has no final name. Research documents have been written, but application implementation has not started. No account has been connected, user history inspected, recommendation model trained, or discovery experiment run. Treat proposed methods and expected benefits as hypotheses, not completed work or validated results.

## Objective and current scope

The user wants to build a music-discovery app that initially was envisioned connecting to Spotify, reading top tracks/artists and playlists, and recommending music interactively. They subsequently identified several years of Last.fm scrobbling as an important source of listening history.

The algorithm is the priority. The user's initial instruction was that actual app implementation should be an afterthought while researching how to achieve the recommendation quality. They explicitly requested deep research into recent papers, novel applications of LLM-based methods, and consideration of fine-tuning a strong base model. They then asked what to build, received the recommendation summarized below, explored names, and requested this handoff to start a new project.

Follow the next user instruction to determine whether to continue research or begin implementation. The handoff itself does not claim that the user selected every proposed technical component or authorized a specific deployment.

The intended outcome is discovery of unfamiliar artists whose music fits the listener and whose artistic identity or cultural context makes further exploration worthwhile. Predicting another play, maximizing listening time, or returning acoustically close tracks alone does not satisfy the goal.

## Confirmed user requirements

- Balance musical similarity, emotional similarity, and contextual/cultural significance. Sound similarity includes production, timbre, rhythm, vocal qualities, and other relevant attributes; it should not collapse to a genre match.
- Emotional matching means similar energy and emotional character using a four-quadrant framework. The user called the axes “variance and energy”; the conversation interpreted this as **valence and arousal/energy**, subject to correction. Do not silently treat within-track variance or elaborate emotional trajectories as a core requirement. Continuous coordinates can avoid artificial quadrant boundaries.
- Cultural significance can exist at the **artist** level. The recommended entry track can be a suitable deep cut; the track itself need not be historically canonical.
- Originality, meaningful scene connections, and artistic contribution matter. The user dislikes borrowed aesthetics with little substance, describing the failure mode as “tasteslop” or kitsch. These are personal recommendation values, not a universal authenticity classification.
- **Promotion is a signal, not a filter.** Evidence of payment/non-organic promotion can affect recommendation value but must not automatically exclude an artist or track. Unknown provenance is not evidence of either payment or independence.
- **Discovery preferably means an unfamiliar artist.** The user expects to explore a known artist's discography themselves.
- **One or two liked tracks are enough to know an artist.** A single confirmed liked track is sufficient to mark the artist familiar for default discovery suppression. Incidental scrobbles are weaker exposure evidence and should not be silently equated with likes.
- Approximately **30%** of a recommendation set can go to excellent, poorly documented newcomers. This is a provisional exploration preference, not a rigid quota. The remaining recommendations should also prioritize unfamiliar artists. It does not mean 70% old music or 70% known artists.
- Provide meaningful sliders for recommendation tradeoffs, including more discovery/exploration. Proposed controls include sonic similarity, emotional similarity, significance, discovery distance, and era. Explicit settings must retain their meaning as the model learns.
- **The system must be dynamic and build directly on user feedback.** Participation is welcome and important for tuning. Feedback must change subsequent retrieval, ranking, and exploration and persist appropriately across sessions.
- LLMs should contribute inside the algorithm: feedback interpretation, preference learning/memory, retrieval planning, and grounded candidate assessment. The user repeatedly emphasized novel implementations, not merely conversational presentation or explanations.

## User's current discovery workflow and examples

The user finds Spotify's weekly decade mixes more useful than many genre/artist playlists because the selections have stood the test of time. This motivates durability and era-aware retrieval; it does not establish that age makes music better or that those playlists lack promotion.

NTS is important because an artist's page lists shows/episodes featuring their music. Those shows often contain many useful leads. Implement the discovery path **artist → relevant episodes → other artists**, with further expansion through recurring shows and hosts. Co-curation is a candidate-generation relationship, not automatic proof of sonic similarity or historical influence.

For newer rap, the user uses SoundCloud features and reposts to find connected artists, with concern about paid reposts. Collaborations, ordinary reposts, curator selections, and documented paid placements should remain distinguishable relationship types.

Last.fm has been connected to the user's Spotify for several years. It could provide a rich temporal listening history, but no username, API credentials, or history export was supplied in this conversation. Do not invent a profile or imply that this data has already been analyzed.

The user's calibration example was fakemink as a seed, with Lex Armani and bronclair described as unsatisfying Spotify recommendations despite sonic similarity. The user attributes this to imitation and algorithm gaming. Preserve it as **user-reported preference feedback**, not an independently verified factual allegation. No specific tracks or successful contrasting artist were established. Future comparisons should identify what musical qualities to preserve and what distinguishes a successful discovery.

## Recommended first build — proposal, not a validated design

Build a **single-user adaptive discovery engine with a minimal listening-and-feedback web interface**. Give the user ten unfamiliar artists, one entry track per artist, a short grounded explanation, supporting sources, and an inspectable discovery route. Roughly three suitable slots can support artists with thin documentation. Provide listening links, feedback, comparisons, and meaningful controls.

Suggested starting scope: approximately 500 artists and 1,500–2,000 track candidates across two contrasting interests selected from the user's real listening profile. These are practical pilot estimates, not requirements or sufficient sample sizes for statistical claims. Include poorly documented newcomers from the beginning.

Recommended implementation direction:

1. **Taste and familiarity initialization.** Import appropriately usable Last.fm history, resolve entities, and maintain multiple interests rather than averaging all music into one vector. Separate enduring taste, recent phases, current session intent, and confirmed familiarity. Add confirmed likes and direct corrections separately.
2. **Musical representations.** Begin with frozen music-specific CLAP embeddings over appropriately usable audio, extracting multiple segments. Evaluate a separate valence/arousal representation with listener calibration. Neither generic embedding similarity nor loudness should masquerade as a validated emotion estimate. Compare alternative audio backends when useful.
3. **Cultural evidence and relationships.** Store artist/release/track identities, dated attributed claims, collaborators, scene relationships, NTS episodes, shows, hosts, sources, and provenance. Distinguish evidence quality and documentation coverage from artistic value. Artist evidence can inform track selection, but must not make every track by that artist appropriate.
4. **Complementary retrieval.** Merge audio/emotional neighbors, semantic evidence search, NTS neighborhoods, and artist/scene relationships. Retain source ranks, scores, and discovery paths. Retrieve cultural candidates directly; reranking only sonic clones cannot recover artists absent from that pool.
5. **LLM policy and preference memory.** Use a strong tool-calling LLM through a swappable interface to interpret requests, retrieve applicable past lessons, plan searches, and compare a bounded shortlist using measured musical fit and supporting claim IDs. Select the base model with a small reviewed evaluation; no provider/model was chosen.
6. **Online preference model.** Start with a regularized context-dependent pairwise model, plus dimension-specific feedback. Update eligible parameters immediately from real observations. Maintain uncertainty and distinguish enjoyment from interest in exploring the artist.
7. **Controlled selection.** Return varied artist-and-track proposals, suppress confirmed familiar artists by default, respect explicit controls, and support the soft exploration allocation. Promotion affects utility without determining eligibility.
8. **Inspectability and evaluation.** Record presentation-time familiarity, recommendations, retrieval paths, evidence versions, model/prompt versions, raw feedback, inferred updates, and subsequent outcomes. Make erroneous updates correctable.

Python for the research/backend code and PostgreSQL with pgvector were recommended. A small web interface and background enrichment jobs are sufficient. Typed relationship tables with bounded traversal are a reasonable initial graph implementation. No frontend framework, deployment, account system, budget, or hosting choice was selected.

An initial retrieval budget in the hundreds and LLM shortlist near thirty were suggested as adjustable engineering starting points, not optimal values established by research.

## Dynamic learning: essential behavior

Keep distinct state for multiple interests, session intent, familiarity, episodic examples and reusable preference lessons, numerical preference estimates, and context-specific retrieval-path usefulness.

The loop is:

```text
request + relevant preference memory
    → LLM search plan
    → complementary candidate retrieval
    → personalized ranking + grounded LLM comparison
    → varied unfamiliar-artist recommendations
    → actual feedback and subsequent outcomes
    → scoped memory/model/familiarity/path updates
    → revised retrieval and ranking
```

Concrete feedback consequences:

- “The energy and mood work, but this feels derivative”: preserve the affect target, record the specific example and objection, adjust the contextual search, and test alternatives. Do not turn the judgment into a public factual claim about copying.
- “Good artist, wrong energy today”: adjust this session's target while preserving the positive artist signal.
- “I already have a song liked”: mark familiar and replace the discovery slot; do not label the artist disliked.
- “This was promoted”: preserve the difference between a report and verified provenance, update the relevant weighted signal, and retain eligibility.
- A successful discovery that causes a like becomes familiar afterward. Keep its unfamiliar status at presentation so the success remains positive learning evidence.

Learn curator/path utility conditional on interest and request. One bad track should not discredit an entire show. Repeated plays by one host should not count as many independent endorsements. When sources retrieve the same artist, preserve overlap rather than assigning each full outcome credit.

Use three timescales: immediate session/memory/lightweight model updates; consolidation and correction across sessions; periodic targeted training when sufficient representative examples and evaluation justify it. Sliders and short-term mood changes do not require full-model retraining.

Active preference elicitation is a proposed experiment: occasionally choose an informative comparison that resolves an uncertain tradeoff. Compare it with ordinary feedback under the same interaction budget. Labels must come from actual listening/user responses, not imagined preferences for unheard candidates.

## Research mechanisms to carry forward

Research was checked through October 15, 2026, mainly against primary papers and official releases. Recheck current versions, availability, licenses, and policies when implementing. The combined culturally grounded system is a research hypothesis. The papers support components, not a claim that this exact system is novel or best.

- [TalkPlay-Tools, 2025 / revised 2026](https://arxiv.org/html/2510.01698v4): LLM orchestration of structured, lexical, embedding, and other retrieval tools. Useful for search planning; synthetic music conversations limit conclusions about real discovery.
- [CRAVE, EMNLP Findings 2025](https://aclanthology.org/2025.findings-emnlp.119/): preference-oriented lessons reflected from historical recommendation feedback and retrieved for later queries. Adapt personal lesson memory first; its movie benchmarks and collaborative retrieval do not establish single-user music performance.
- [JAM, RecSys 2025](https://arxiv.org/html/2507.15826v1): combines enduring user taste, query intent, and multimodal items. Adding affect and cultural-evidence branches is our proposed extension. Compare learned fusion with simpler baselines.
- [LISTEN, IJCAI 2026](https://www.ijcai.org/proceedings/2026/403): LLM-assisted utility refinement or small candidate tournaments. Ground inputs in actual musical measurements and cited evidence. Transfer from general selection tasks to music is unvalidated.
- [RAR, April 2026](https://arxiv.org/html/2604.04457v2): adapts retrieval using downstream LLM ranking rewards. Motivates learning better candidate generation. Movie benchmark rewards are not evidence of real-time cultural preference learning.
- [SPDD, KDD 2026](https://research.atspotify.com/publications/stochastic-primal-dual-decoding-for-multiobjective-generative-recommender-systems): adjusts objective pressure during generative list construction. Relevant to controllable list selection if a generative selector is used. This is inference-time control, distinct from persistent preference learning; compare against a conventional constrained selector.
- [Spotify preference optimization, 2025](https://research.atspotify.com/2025/9/personalizing-agentic-ai-to-users-musical-tastes-with-scalable-preference-optimization): reward-model-generated preferences and DPO for playlist orchestration. Useful later with reliable feedback and appropriate data; does not supply this user's values automatically.
- [Audio representation comparison, 2026](https://arxiv.org/html/2604.23077v1): audio backend quality depends on recommendation setting and downstream architecture. Benchmark actual available checkpoints rather than adopting a model solely from headline results.
- [GlobalMood, 2025](https://arxiv.org/html/2505.09539v1): useful context for valence/arousal and cultural variation in emotion descriptions. Do not assume subjective emotion labels are exact universal facts.
- [Music recommendation with LLMs: evaluation synthesis](https://arxiv.org/html/2511.16478v3): supports evaluating discovery, adherence, profile fidelity, coverage, and model-specific risks together.

Fine-tune the measured bottleneck. Train the small preference ranker first; consider a retrieval projection/adapter if candidate recall is poor; consider supervised or preference-based LLM adaptation if recurring feedback interpretation, planning, or selection errors have reliable examples. Keep changing catalog facts and niche cultural claims retrievable. Broad domain pretraining on unreviewed blogs was not recommended as the initial move. User simulators can exercise flows but cannot validate real user satisfaction.

## Data and feasibility constraints already identified

These are known dependencies, not reasons to repeat a broad warning instead of doing useful project work. Do not quietly design around unavailable access, invent permissions, or assume that user consent overrides provider terms. Obtain only the source access actually needed for the next milestone.

- **Spotify:** the [Developer Policy](https://developer.spotify.com/policy) restricts training and otherwise ingesting Spotify Content into ML/AI models and contains broad content-analysis restrictions. Spotify metadata, playlists, and user data are relevant under its definitions. OAuth, local inference, replacing names with IDs, account exports, or passage through another service are not established blanket exceptions. Desired direct Spotify personalization requires resolving the intended arrangement. Initial listening links were recommended.
- New-app Spotify recommendations, related-artists, audio-features, and audio-analysis endpoints were restricted in the [November 2024 changes](https://developer.spotify.com/blog/2024-11-27-changes-to-the-web-api). The [2026 migration guide](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide) also affects playlist access and response fields. Do not build from old tutorials or use Spotify audio as the assumed embedding corpus. Check applicable current mode and access.
- **Last.fm:** [recent tracks](https://www.last.fm/api/show/user.getRecentTracks) supports dated pagination and ranges; [top artists](https://www.last.fm/api/show/user.getTopArtists) has period summaries; [loved tracks](https://www.last.fm/api/show/user.getLovedTracks) is a separate signal. Scrobbles do not supply rejected alternatives, recommendation exposure, or Spotify likes. Preserve missing history and uncertain entity matches. The [API terms](https://www.last.fm/api/tos) require attention to research/commercial arrangements.
- **NTS:** public artist pages and episode tracklists establish useful examples, but a supported bulk API or general ingestion/reuse permission was not established. Start with an appropriate small source arrangement. NTS biographies can reproduce Last.fm material; deduplicate authorship and do not count those as independent witnesses. A play does not mean an artist appeared as a guest.
- **MusicBrainz:** core identity/credit data is CC0; supplementary material such as genre/tag relationships has different terms. Do not describe every field as CC0. [Data licensing](https://musicbrainz.org/doc/About/Data_License).
- **Other requested sources:** AOTY, RYM, blogs, Reddit, and SoundCloud are useful possibilities, not confirmed universal APIs or licensed training corpora. Add them incrementally as access and marginal value become clear. The first prototype need not depend on comprehensive ingestion of all of them.
- **Audio/models:** use an appropriate audio corpus. [CLAP's original releases](https://github.com/LAION-AI/CLAP) offer a practical music checkpoint; [MuQ](https://github.com/tencent-ailab/MuQ) and referenced MERT-v1 weights have noncommercial qualifications. Model licensing does not grant rights to input recordings. Recheck checkpoint and dependency licenses before deployment.

## Evaluation and milestones

1. Establish data feasibility and a small inspectable corpus: history input, entity resolution, evidence records, usable audio, and representation coverage.
2. Run audio-only, curator/graph, and conventional hybrid baselines. Measure candidate recall and evidence precision before adding complexity.
3. Add the adaptive loop: LLM interpretation and memory, numerical preference updates, changed retrieval, and the small feedback interface.
4. Compare frozen and adaptive personalization with comparable candidate access, recommendation counts, and feedback budgets. Isolate numerical updates, memory, and retrieval adaptation.
5. Measure unfamiliar-artist discoveries, sound/emotional enjoyment, desire to explore further, later retention, control fidelity, response to corrections, and sample efficiency.

Separate the effect of cultural **selection** from the effect of cultural **explanations**. Persuasive descriptions or more listening do not alone prove better discoveries. Where practical, use blinded listening judgments and separately randomized explanation conditions. Preserve uncertainty in small within-person trials; one user's results do not establish general market performance.

Hold out artists/sessions where appropriate, freeze evidence at its evaluation date, and avoid leakage from later historical retrospectives. Do not count unheard artists as negatives. Include thinly documented newcomers, already-known canonical artists, reissues, copied press coverage, eclectic shows, and same-name artist collisions.

## Naming discussion — no selection made

The user first asked for names and then specified a Latin/Greek connection. Latest shortlist:

- **Rhiza** — Greek for root; the assistant's leading recommendation, reflecting roots, scenes, and influences.
- **Ichnos** — Greek for track/trace/footprint; emphasizes following discovery trails.
- **Origo** — Latin for origin/source.
- **Melos** — Greek musical sense: song or musical phrase.
- **Vestigia** — Latin plural: footprints/traces.

Earlier English suggestions included Liner, Understory, Sidechannel, Lineage, Undertone, and Crate. Do not assume any name was accepted. Domain, package, and trademark availability have not been checked.

## How to continue

Preserve the resolved requirements instead of restarting the taste interview. Ask targeted questions when needed for the current task; concrete missing inputs include the Last.fm identifier/history, usable audio and source arrangements, compute/budget preferences, a final project name, and real positive/negative examples. They need not all block independent implementation or research work.

Make the distinction between user requirements, assistant recommendations, and untested research extensions clear. Retain the algorithmic role of LLMs and actual feedback-driven adaptation. Keep claims about artists attributed and supported. The user's preferences must not become unsupported accusations or an assumed universal canon.

Optional companion documents, if copied with this handoff:

- [Confirmed requirements](docs/research/discovery-requirements.md)
- [Research memo and wider bibliography](docs/research/music-discovery-research.md)
- [Adaptive algorithm design](docs/research/adaptive-recommender-design.md)
- [Concrete first-build recommendation](docs/research/build-recommendation.md)

The handoff above contains the essential context even if those files are absent. Companion documents currently include absolute links to the original workspace; rewrite those links if relocating them.
