**Research memo: learning musical and cultural representations for music discovery**

Research date: October 15, 2026. This is a literature review and proposed experiment specification, written before listening-history analysis or model training. No discovery benefit has been demonstrated. See the [approved implementation decisions](implementation-decisions.md) for the subsequent design choices.

**Recommendation**

Investigate a learned, query-conditioned retriever with separately supervised musical and contextual representations. Treat multiple embeddings as a representation architecture whose geometry, training tasks, and search behavior must be evaluated. The central contribution would be learning what to preserve and what to change after feedback, including in candidate generation.

Two primary branches are enough to specify the first experiment:

- A musical branch built on a pretrained music encoder, initially frozen.
- A contextual branch that combines attributed descriptions and typed relationships through representation learning.

Each branch can eventually retain multiple vectors. Separate modalities and multiple vectors within a modality are different design choices. A second vector containing an embedded biography is a useful baseline, but does not by itself establish a cultural representation.

The sources should produce training examples, item context, and evidence for inspection. A source name or mention count should not automatically supply a ranking bonus. A larger list of sources is not the research contribution.

**What the most relevant papers actually establish**

1. LARP: relational supervision can change music representations.

LARP, KDD 2024, trains with within-track audio/text contrast, cross-track contrast using playlist relationships, and track/playlist contrast. This is a direct precedent for training the representation instead of only combining frozen outputs. Its text captions are constructed from track, artist, and album names. It evaluates playlist continuation with disjoint tracks and playlists, rather than personal cultural discovery. Transfer the relational-training idea; do not call its learned space an established representation of artistic contribution. [Paper](https://arxiv.org/html/2406.14333)

2. Conditional similarity networks provide a concrete model of selective musical matching.

Lee and colleagues, ICASSP 2020, train subspaces for genre, mood, instrumentation, and tempo using conditional masks and triplet supervision. Their music-replacement task includes a human study. Hashizume and colleagues, 2024, investigate instrument-specific similarity from mixtures. These works motivate learning a request-dependent notion of musical closeness. They do not show that named dimensions emerge simply by allocating vector coordinates. [2020 paper](https://arxiv.org/html/2008.03720), [2024 paper](https://arxiv.org/html/2404.06682)

3. Text and graph supervision can train a contextual encoder together.

KEPLER, TACL 2021, encodes entity descriptions and jointly optimizes knowledge embedding and language modeling. SimKGC, ACL 2022, encodes an entity plus a relation as the query and a candidate entity description as the indexed item, trained contrastively. These offer an alternative to a generic biography embedding followed by fixed graph boosts. Their evidence concerns knowledge graph completion, not musical enjoyment or cultural merit. [KEPLER](https://aclanthology.org/2021.tacl-1.11/), [SimKGC](https://aclanthology.org/2022.acl-long.295/)

4. JAM supports query-conditioned fusion, with useful qualifications.

JAM, RecSys 2025, combines user, query, and multimodal item representations. In its reported comparison, cross-attention improves Recall@10 from 0.072 for averaging to 0.086. Collaborative signals dominate its attention analysis; the authors identify possible bias from jointly pretrained user/item CF vectors. Its principal comparison systems omit either user or query information, so our baseline must include both. Do not interpret the results as isolating the value of cultural information. [Paper](https://arxiv.org/html/2507.15826)

5. FIGMA makes fine-grained musical alignment a serious candidate.

FIGMA, June 2026, combines global audio/text training with frame/token alignment, using frozen MuQ and E5 backbones and approximately 22 million trainable projection parameters. Its approximately 380,000 training pairs use automatically extracted attributes and generated captions. This motivates investigating local correspondences and lightweight adaptation; it does not validate listener-specific mood or cultural understanding. The paper explicitly says its max-based objective does not guarantee exact attribute alignment. [Paper](https://arxiv.org/html/2606.06615)

6. Instruction-sensitive negatives are more relevant than random unrelated tracks.

Promptriever, ICLR 2025, trains with cases that satisfy a topical query but fail an added instruction. This is especially relevant to a musically plausible recommendation that fails the desired contextual direction. Its experiments concern text retrieval. Adapting this training design to music requires reviewed task-specific examples; generating a plausible preference is not equivalent to observing one. [Paper](https://arxiv.org/html/2409.11136)

7. Multi-vector matching has a mature retrieval precedent.

ColBERTv2 uses independently encoded query/item token vectors and aggregates their best matches. It also uses denoised supervision, hard negatives, and compression. The implication is that one pooled vector need not carry every distinction. The evidence is from document retrieval, so applying the mechanism to musical facets or evidence units is a research extension. [Paper](https://arxiv.org/html/2112.01488)

8. Multi-vector search does not require exhaustive deployment-time matching.

MUVERA constructs fixed-dimensional proxies for multi-vector similarity, retrieves through maximum-inner-product search, and reranks with the original score. Its latest checked manuscript is the June 2026 revision of a 2024 preprint. This addresses indexing and approximation, not representation quality or musical relevance. An implementation must measure index recall against its own exact scoring function. [Paper](https://arxiv.org/html/2405.19504v2)

9. Query refinement can be trained while keeping item embeddings fixed.

ARR, October 8, 2026, is a very recent preprint on text/image retrieval. It learns to refine query embeddings using retrieved item content; its policy-training stage uses a query-side adapter against a fixed index. Its “feedback” is retrieved content without user relevance labels, not actual listener responses. Adapting it to user corrections is promising but untested. [Paper](https://arxiv.org/html/2610.11666)

**The key distinction: cultural relatedness, factual relations, and discovery value**

A context embedding might represent several different things:

- Similar descriptions or artistic concerns.
- Shared scene participation or curatorial contexts.
- A specific directed relationship, such as a documented influence statement.
- Similar audiences or consumption contexts.
- What this listener wants to explore.

These are different targets. Training on co-occurrence primarily teaches the model to predict co-occurrence. It does not automatically teach historical influence or originality. Training on prose can learn similarities in language, coverage, and publicity. That is why supervision and evaluation matter more than simply naming a vector “culture.”

Represent discovery value as conditional on the listener and request. The shared contextual representation provides information from which a user model can learn relevance. It should not encode a universal authenticity score.

Ordinary cosine proximity is symmetric. A request for predecessors and a request for contemporaries should not necessarily produce the same ranking. Relation-conditioned query embeddings offer one way to represent this asymmetry without rebuilding the item index for each query.

For example:

    contextual_query = encoder(seed context, desired relation, request)
    contextual_item  = encoder(candidate evidence and relationships)
    contextual_score = inner_product(contextual_query, contextual_item)

This is a proposed retrieval interface. A predicted relation can justify investigation, but it is not a source-backed fact merely because the model assigns a high score.

**A coherent first model**

Offline item encoding:

    audio → pretrained music encoder → musical vectors A(track)
    descriptions + typed context → contextual encoder → context vectors C(track)

Online query encoding:

    request + seed representations + relevant preferences + actual feedback
        → query encoder
        → musical query vectors Q_A and contextual query vectors Q_C

Scoring:

    request-conditioned matching between Q_A and A(track)
        plus request-conditioned matching between Q_C and C(track)

The initial contextual encoder can use a pretrained language encoder with trainable projections and a relation prediction objective. Compare this with an encoder that also consumes a bounded typed neighborhood. A graph neural network is a candidate implementation, not a prerequisite.

Keep artist, release, and recording information distinguishable in contextual inputs. Artist-level evidence can support discovery, while the entry recording must still fit musically. Avoid representing an eclectic artist with one identical context vector copied onto every release.

Initially preserve the musical backbone rather than training it to reconstruct all contextual relations. The two branches can share some information and interact during scoring, but they should not be forced to coincide. Conversely, forcing them to be statistically independent would also be unjustified: musical style and scene participation can correlate.

Uncertainty and input coverage belong alongside representations. An artist with little documentation should have an uncertain contextual estimate, rather than an automatically low artistic-value score.

**Joint retrieval is a real improvement over merging neighbor lists**

Separate top-K lists are a baseline, not a complete solution to a blended objective. Consider these illustrative scores:

| Candidate | Musical fit | Contextual fit | Equal-weight mean |
| --- | ---: | ---: | ---: |
| A | 0.99 | 0.10 | 0.545 |
| B | 0.10 | 0.99 | 0.545 |
| C | 0.70 | 0.70 | 0.700 |

Taking the top one from each individual index retrieves A and B and omits the best combined candidate, C.

There is a simple exact construction for an additive, query-conditioned first-stage score:

    indexed_item(track) = concatenate(a_track, c_track)
    indexed_query      = concatenate(w_A * q_A, w_C * q_C)

    inner_product(indexed_query, indexed_item)
      = w_A * inner_product(q_A, a_track)
      + w_C * inner_product(q_C, c_track)

This is an algebraic observation, not a result from a music experiment. It permits a single joint maximum-inner-product search while preserving separate learned spaces. Use branch normalization or learned scaling deliberately; do not assume raw cosine scores have interchangeable meanings.

The construction requires item representations to be fixed for the query and weights to be query-side. Candidate-dependent attention, arbitrary nonlinear interactions, and missing-modality renormalization can break this factorization. Such models need an appropriate multi-vector index, a retrieval proxy with measured recall, or a second scoring stage.

Approximate nearest-neighbor search adds a separate approximation. Compare it with exhaustive scoring before attributing missed candidates to representation quality.

**When multiple vectors within each branch become useful**

A track can have different musical sections. Its artist can occupy several contextual roles. One mean vector can obscure both.

An experimental late-interaction score is:

    score(q, track) =
      sum over branches m of w_m(q)
        * sum over query facets i of alpha_mi(q)
          * max over item vectors j of dot(q_mi, v_track,mj)

Use comparisons only within aligned spaces. A musical query facet should match musical vectors; a contextual facet should match appropriate contextual vectors. The fact that two vectors have the same dimension does not align their semantics.

The vectors might initially represent multiple audio segments and multiple evidence units. Learned compact tokens are another option. There is no evidence yet for the ideal number for this project; benchmark a small set against pooled representations at matched memory and latency.

Max matching has limitations. One convenient passage might satisfy several facets superficially; tracks with many evidence units get more opportunities to match. Test explicit facet coverage, evidence deduplication, and representation-count controls. Multi-vector scoring also does not automatically enforce conjunction or negation.

Recent theory establishes worst-case expressivity separations between single-vector and multi-vector ranking. These results motivate testing richer interactions, but do not imply that a two-vector music system must outperform a well-trained single-vector model. [Retrieval Needs Multivectors, August 2026](https://arxiv.org/html/2608.21494)

**Training should be organized around retrieval tasks**

Start with one primary query-to-item contrastive objective, using different, explicitly typed training tasks. Do not add an objective for every source.

Examples of catalog-level tasks:

- Match a musical description to its audio.
- Predict a supported relation given an anchor and relation type.
- Recover a held-out track membership from a curated episode or collection.
- Retrieve a candidate satisfying an explicit, verifiable request.

Collection membership can be modeled through an episode/collection node or a hyperedge. This retains the event context and avoids turning a large eclectic episode into unqualified pairwise similarity labels. Use leave-one-out inputs so the answer is not present in its own context representation.

A separate preference objective uses actual pairwise judgments:

    loss = -log sigmoid(score(request, preferred)
                        - score(request, other))

A single-track complaint supplies a scoped observation, not a fabricated comparison with unheard music.

The informative batches separate musical relevance from contextual relevance:

- Similar sound with different supported contextual relations.
- Related contextual roles with different sound.
- Good fit on both.
- Weak fit on both.

For listener-specific notions such as perceived imitation, labels must come from listening judgments. For factual relation tasks, labels come from reviewed evidence. Keep these label types separate.

Random or in-batch alternatives are training contrasts, not assertions that the user dislikes those tracks. Missing edges are not verified negative facts. Mask known positives, inspect high-scoring uncertain alternatives, and evaluate multi-positive cases.

Use task sampling, source-origin grouping, and held-out tests to detect shortcut learning. A hundred observations from one curator should not silently become a hundred independent statements of value. The design goal is transferable relations and preferences, not memorization of publisher names.

**Feedback should change the query before the next search**

For “the mood works; change the contextual direction,” the immediate operation is to update the contextual target while preserving the applicable musical target. Re-encode and search the catalog again.

This does not require a gradient update after every sentence. Immediate adaptation can occur through query state and retrieved preference examples. Persistent small user parameters can learn from real observations. Broader query/context encoder training can consolidate representative feedback later.

A trainable query-side adapter is an attractive experiment because it can change retrieval without moving every indexed item after each update. Its training must include preservation tests: a contextual correction should not destroy a musical match unless the request actually requires that tradeoff.

The LLM can participate as the instruction/feedback encoder, as an evidence extraction assistant, and as a teacher for reviewed retrieval tasks. Teacher judgments can be useful distillation targets but are not substitutes for actual preference outcomes.

**Other ideas worth testing, without making them dependencies**

- Sparse concept steering: a 2026 music preprint studies sparse-autoencoder supports for changing an attribute while preserving other retrieval content. Its proxy metrics and representation limitations require listener validation. Treat it as a candidate control interface for musical attributes, not a detector of artistic substance. [Paper](https://arxiv.org/html/2608.08757)
- Prototypes: APRON represents user preferences using listenable audio examples and editable weights. It is useful for inspectable musical intent; its reported data filters favor sufficiently listened-to tracks, so it does not establish newcomer performance. [Paper](https://arxiv.org/html/2508.00194)
- Inductive graph reasoning: ULTRA demonstrates transfer across knowledge graphs using relation structure. It is an alternative to fixed per-entity graph embeddings, especially for new entities. It predicts links; it is not itself an artistic-value model. [Paper](https://arxiv.org/html/2310.04562)
- Adaptive vector counts: AdaptiveEmbed studies allocating representation capacity per item. Its one-positive full-gallery benchmarks differ from many-relevant-item discovery; capacity allocation might also track documentation volume. Compare with fixed budgets before adopting. [Paper](https://arxiv.org/html/2608.25412)
- Generative retrieval: TalkPlay models multimodal music tokens in conversation; FusID learns fused representations before quantization. These are credible alternative architectures. Evaluate their actual control, candidate coverage, update behavior, and data requirements against continuous retrieval rather than choosing them for apparent novelty. [TalkPlay](https://arxiv.org/html/2502.13713v5), [FusID](https://arxiv.org/html/2601.08764)

**Evidence that should not be overinterpreted**

A 2025 artist-network paper calls review mentions influence connections and explicitly treats even negative comparisons as edges. Its recommendation validation includes simulated users and a designed satisfaction function. It is useful evidence that a review network can be constructed, but insufficient evidence that this recovers causal influence or improves real listener discovery. [Paper](https://hdsr.mitpress.mit.edu/pub/t4txmd81/release/2)

ACARec exploits existing artist catalogs for new tracks. This is “semi-cold” item recommendation, which differs from an artist absent from the training catalog. Also distinguish an artist unknown to the listener from an artist unseen by the global model. Both should be evaluated separately. [Paper](https://arxiv.org/html/2604.07090)

Recent audio comparisons show that performance depends on both the encoder and the downstream recommendation architecture. The August 2026 comparison uses approximately 5,000-track subsets and next-item evaluation. Neither paper settles the best encoder for personal contextual discovery. [April comparison](https://arxiv.org/html/2604.23077), [August comparison](https://arxiv.org/html/2608.06928)

**The decisive experiments**

Use one consistent catalog and evidence snapshot. Keep artist familiarity handling, candidate eligibility, listening presentation, training examples, and feedback budget comparable.

Compare:

1. Frozen music embeddings.
2. Audio plus generic contextual text embeddings, with tuned calibrated fusion.
3. A strong trainable single-vector two-tower model that receives both the user context and request.
4. Separately supervised musical/contextual branches with joint retrieval.
5. The same model with multi-vector interaction.
6. The best static model with feedback-conditioned query updates.

This ladder isolates learned context, preservation of separate spaces, interaction capacity, and adaptation. Match parameter budgets where practical, and report actual memory, compute, and latency where they differ.

Evaluate both exhaustive scores and the deployed index. Measure relevant-artist recall before reranking, within-request preference ranking, and the fraction of relevant candidates lost to approximation.

Use artist-disjoint, temporal, and source-origin-held-out splits. Include newly released tracks by known catalog artists and entirely unseen artists. Freeze evidence at the evaluation date. Remove answer-bearing relations or text from query construction.

The task set should contain paired requests that change one requirement while preserving another. Score instruction compliance and preservation separately. Include a contextual preference reversal under otherwise identical musical intent, and a temporary energy correction that does not become permanent dislike.

Test sparse documentation and missing inputs directly. Degree-preserving graph rewiring and source-name masking can help diagnose dependence on graph structure versus prominence or publisher identity, but interpretation depends on the specific task.

Evaluate musical enjoyment with explanations hidden. Separately assess contextual relevance, evidence support, artist exploration interest, and delayed return. Membership prediction, link prediction, and synthetic query accuracy are development diagnostics; they cannot establish that the recommendations are worthwhile.

No literature result establishes a minimum sufficient corpus size for this integrated task. Begin with pretrained backbones and compact trainable modules. Catalog relations can supply substantial supervision without collecting a large population of users, while personal feedback learns the user's particular tradeoffs. A few hundred catalog items and a handful of judgments can support debugging, not a claim that a new general representation has been learned.

**What to build for the research milestone**

Build a reproducible training and retrieval runner with one dataset schema, two primary representation branches, joint retrieval, and controlled evaluation. Its output should include the retrieved artists/tracks, branch scores, matched facets or evidence units, and the consequences of each feedback update.

Initially compare a pooled joint retriever with a multi-vector variant. Add graph-neighborhood encoders, sparse steering, or autoregressive retrieval only when the comparison identifies the limitation they are meant to address.

The testable research hypothesis is: separately supervised musical and contextual representations, searched under a feedback-conditioned query, improve unfamiliar-artist retrieval while preserving the musical qualities the listener requested.

Existing components are established or emerging precedents. This combined personal-discovery hypothesis remains unvalidated, and the presence of several recent methods is not itself a novelty claim.

**Availability checked**

The LARP repository provides inference/training code and checkpoint links, while stating that it cannot distribute its audio corpus. The FIGMA release provides inference code, a model repository, and a benchmark; its checkpoint is noncommercial. SimKGC and JAM have public repositories. These checks establish starting points for reproduction, not that they were run successfully in this session. [LARP release](https://github.com/Rsalganik1123/LARP), [FIGMA release](https://github.com/nishitanand/FIGMA), [SimKGC release](https://github.com/intfloat/SimKGC), [JAM release](https://github.com/hcai-mms/jam)
