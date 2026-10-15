# Pilot feasibility: first coverage pass

October 15, 2026. The user approved underground rap and emo/indie guitar music
as the two pilot interests. The fixed [sample](../../config/pilot-artists.json)
contains 25 artist/project labels from each interest, supported by the listening
snapshot. These are catalog-audit anchors, not unfamiliar-artist recommendations.
The sample was selected manually and does not estimate coverage across all music.

## Measured Last.fm coverage

The complete pass saved 100 API responses: a similar-artist list capped at 50
and five top-track candidates for each artist. Results and provenance are in
the ignored local directory `data/pilot/coverage-v1/`.

| Observation | Underground rap | Emo/indie guitar |
| --- | ---: | ---: |
| Artist/project labels checked | 25 | 25 |
| Returned nonempty similar-artist lists | 25 | 25 |
| Returned similarity observations | 1,250 | 1,250 |
| Returned entry-track candidates | 125 | 125 |
| Artists with at least one supplied artist MBID | 20 | 25 |
| Track candidates with a supplied track MBID | 54/125 | 118/125 |
| Cases with multiple supplied artist MBIDs | 1 | 2 |

The 2,500 similarity observations contain 1,385 distinct neighbor labels. Every
list reached the requested cap; this measures availability of up to 50 neighbors,
not the complete neighborhood. Source names, scores, ranks, request parameters,
and fetch times are preserved. A supplied track MBID is a source field, not proof
of a verified recording identity or available audio.

The [similar-artist endpoint](https://www.last.fm/api/show/artist.getSimilar)
provides relatedness scores, and [top tracks](https://www.last.fm/api/show/artist.getTopTracks)
provides track candidates. Neither supplies this listener's rejected alternatives
or a judgment of artistic substance. These relationships can supervise context
learning; actual listening feedback must supervise personal discovery value.

## Identity checks found concrete mismatches

All three multiple-ID cases were inspected through MusicBrainz's public artist
lookup. Five of the six ID lookups succeeded; one failed and remains unresolved.

- **Yung Lean:** the artist ID in the top-track response points to a
  [MusicBrainz entry described as a parody artist](https://musicbrainz.org/artist/44923a7d-f59e-46f2-8bc7-9f49b7ed0a00),
  while the history summary supplies the
  [Swedish rapper's ID](https://musicbrainz.org/artist/757ed661-fbad-4e45-b1cd-a6b09f06f54a).
- **Elliott Smith:** the top-track response supplies the
  [US singer-songwriter's ID](https://musicbrainz.org/artist/03ad1736-b7c9-412a-b442-82536d63a5c4),
  while the history summary supplies an ID for a
  [different, New Zealand musician](https://musicbrainz.org/artist/27ad6f29-5f2c-499a-b823-8edd5e01d277).
- **Friendship:** one supplied ID resolves to a Norwegian band; the other lookup
  failed. The intended recording identities remain unresolved.

These observations do not establish an overall error rate. They show why no
single Last.fm endpoint or supplied MBID can be treated as a universal identity
authority. Keep source-local entities, raw artist credits, and proposed joins
separate. Verify cross-source joins against the artist/project and recording
catalog before using them to connect audio to context. Same-name artists,
uploader accounts, archives, and collaborations need explicit review states.

## Focused checks of the other context sources

Secondary-source checks focused on the twelve original listening anchors;
four additional pilot artists were observed in inspected NTS episodes. This
is a focused feasibility check, not a full 50-artist AOTY/NTS coverage estimate.
Every uninspected source/artist combination remains marked `not_checked`.

**AOTY:** nine anchor pages exposed similar-artist lists. Ten visible neighbors
from each were saved as 90 typed observations, with page URLs and observed order.
For example, [Lil Shine](https://www.albumoftheyear.org/artist/56677-lil-shine/similar/)
and [The Radio Dept.](https://www.albumoftheyear.org/artist/921-the-radio-dept/similar/)
have inspectable lists. KRBY and killjae have matching catalog pages, but their
similar-list availability was not established. Empire! Empire!'s release page
was accessible; the linked artist page returned HTTP 403. Failed retrieval is
not evidence that a list is absent. The similarity-generation mechanism remains
unverified, so no access to underlying audience histories is assumed.

A search also surfaced two distinct AOTY sewerperson pages, including a
near-empty page with a zero-width character in the name. The
[catalog-rich page](https://www.albumoftheyear.org/artist/87218-sewerperson/)
matches the user's releases. Name normalization alone would conceal this issue.

**NTS:** six episode pages were inspected, with selected memberships and ordered
tracklist snippets saved. Direct artist-play evidence was established for six
anchors and four additional pilot artists. Five anchors remain unresolved in
the focused searches. Krby appears in a featured-credit track title under Lint;
that is retained as a credit-resolution task rather than silently reassigned.

The [July 2026 Temporal Cove episode](https://www.nts.live/shows/temporal-cove/episodes/temporal-cove-16th-july-2026)
connects The Radio Dept. with a credit including fakemink. The
[February 2025 Surf Gang episode](https://www.nts.live/shows/surf-gang/episodes/surf-gang-4th-february-2025)
includes killjae, fakemink, OsamaSon, and Dragnutz. Store episode membership,
listed-track adjacency, and curator credit as separate facts. Repeated selections
by one show are correlated observations, and an eclectic show does not make its
artists sonically equivalent. Some artist biographies repeat Last.fm material;
they should not count as independent corroboration.

## Audio readiness

Public release pages were verified for four guitar anchors, including
[Pet Grief](https://theradiodept.bandcamp.com/album/pet-grief) and
[Dartland](https://worstpartyever.bandcamp.com/album/dartland). Artist-named
SoundCloud pages were found for sewerperson, killjae, and fakemink; a
producer-upload candidate was found for Krby. These are page-level observations.
No recording has been acquired, decoded, or embedded in this audit.

The user subsequently supplied a local library. The
[first audio inventory](local-audio-audit.md) found 44 decodable files, about
137 minutes of audio, and uploader/performer and version-resolution tasks.
It provides an engineering sample; the full two-interest recording set remains
to be assembled. Establish recording matches and measure artist coverage before
fixing that evaluation sample.
Keep public playability, downloadable files, input-use arrangements, and actual
encoder-ready recordings as distinct states. No complete audio-coverage estimate
is available yet.

## Consequence for the implementation

The context inputs are sufficient to build an inspectable development graph.
The immediate bottlenecks are reliable cross-source identity and actual audio
coverage, rather than finding a longer list of context sources. This does not
establish that the graph improves recommendations or that this sample is enough
to learn a general contextual representation.

Next, inventory the local audio, review ambiguous joins, and form a matched
recording/context evaluation set. Compare frozen sound embeddings, direct graph
traversal, learned context, and the agreed joint retrieval objective with the
same candidate access. Preserve held-out artists/episodes and obtain real
listening judgments. No model training or personal discovery trial has run.

The collector resumes cached requests and preserves failed requests as unknown
coverage. Tests check cache reuse, credential exclusion, source-ID disagreements,
empty versus failed results, and rate-limit stopping. See
[the current design](implementation-decisions.md) for the approved architecture.
