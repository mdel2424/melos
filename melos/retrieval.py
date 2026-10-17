"""Exhaustive joint retrieval with inspectable coverage and controlled selection."""

from collections import defaultdict
import uuid
import sqlalchemy as sa

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .audio import feature_matrix, load_backend, unit
from .catalog import assets, entities, evidence, relations, runs, now, stable_id
from .context import Graph, load_context
from .preferences import applicable, familiar_artists, learned_weights, memory, path_weights


class AffectTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    valence: float = Field(ge=-1, le=1)
    energy: float = Field(ge=-1, le=1)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    seed_recording_ids: list[str] = Field(default_factory=list, max_length=20)
    seed_artist_ids: list[str] = Field(default_factory=list, max_length=20)
    sound_description: str = Field(default="", max_length=2000)
    interest: str = Field(default="all", max_length=100)
    session_id: str = Field(default="default", min_length=1, max_length=100)
    mode: str = Field(default="joint", pattern="^(joint|audio|context)$")
    context_backend: str = Field(default="graph", pattern="^(graph|learned)$")
    audio_backend: str = Field(default="clap", pattern="^(clap|muq-mulan)$")
    aggregation: str = Field(default="pooled", pattern="^(pooled|segment)$")
    sound_weight: float | None = Field(default=None, ge=0, le=1)
    context_weight: float | None = Field(default=None, ge=0, le=1)
    discovery: float = Field(default=0.5, ge=0, le=1)
    exploration: float = Field(default=0.3, ge=0, le=1)
    suppress_familiar: bool = True
    coverage: str = Field(default="complete", pattern="^(complete|available)$")
    limit: int = Field(default=10, ge=1, le=50)
    era_min: int | None = Field(default=None, ge=1900, le=2200)
    era_max: int | None = Field(default=None, ge=1900, le=2200)
    relation_weights: dict[str, float] = Field(default_factory=dict)
    affect_target: AffectTarget | None = None
    affect_weight: float = Field(default=0, ge=0, le=1)
    promotion_weight: float = Field(default=.05, ge=0, le=1)
    require_entry_track: bool = True


def calibration(matrix):
    """Unsupervised affine branch scaling, preserving inner-product retrieval."""
    if len(matrix) < 3:
        return {"center": 0., "scale": 1., "method": "identity-insufficient-background"}
    rng = np.random.default_rng(17)
    a = rng.integers(len(matrix), size=4096)
    b = rng.integers(len(matrix), size=4096)
    values = (matrix[a[a != b]] * matrix[b[a != b]]).sum(axis=1)
    return {"center": float(values.mean()), "scale": 1 / max(float(values.std()), .05), "method": "background-affine-v1"}


def joint_inner_product(audio_matrix, context_matrix, audio_query, context_query, weights, calibrations):
    """Exact weighted concatenation plus the affine calibration intercept."""
    matrices, queries, intercept = [], [], 0.
    for matrix, query, weight, cal in zip((audio_matrix, context_matrix), (audio_query, context_query), weights, calibrations):
        matrices.append(matrix)
        queries.append(query * weight * cal["scale"])
        intercept -= weight * cal["center"] * cal["scale"]
    return np.concatenate(matrices, axis=1) @ np.concatenate(queries) + intercept


def query_adjustment(query, events, vectors, branch):
    if query is None:
        return None
    adjustments = []
    for event in events:
        p = event["payload"]
        if event["kind"] == "rating" and p["dimension"] in ({"sound", "overall"} if branch == "sound" else {"context", "explore", "overall"}):
            entity = p.get("entity_id")
            if branch=="sound" and entity not in vectors:
                entity=p.get("presentation",{}).get("recording_id")
            if entity in vectors:
                adjustments.append(vectors[entity] * p["value"])
        elif event["kind"] == "pairwise":
            if p["winner"] in vectors and p["loser"] in vectors:
                adjustments.append(vectors[p["winner"]] - vectors[p["loser"]])
        elif event["kind"] == "like":
            entity=p.get("entity_id")
            if branch=="sound" and entity not in vectors:
                entity=p.get("presentation",{}).get("recording_id")
            if entity in vectors:
                adjustments.append(vectors[entity])
    if adjustments:
        query = unit(query + .2 * np.mean(adjustments, axis=0))
    return query


class Retriever:
    def __init__(self, cat, settings):
        self.cat, self.settings = cat, settings
        self._backends = {}
        self._text_cache = {}

    def text_vector(self, backend, text, revision):
        key = (backend, revision, text)
        if key not in self._text_cache:
            backend_key = (backend, revision)
            if backend_key not in self._backends:
                self._backends[backend_key] = load_backend(backend, self.settings.model_cache, revision=revision)
            self._text_cache[key] = self._backends[backend_key].text(text)
        return self._text_cache[key]

    def search(self, request, persist=True, adaptive=True):
        request = Request.model_validate(request)
        cat = self.cat
        # Retrieval needs a small item projection, not every file's tag blob.
        projected = cat.execute(sa.select(entities.c.id,entities.c.kind,entities.c.namespace,entities.c.name,
                    entities.c.data["url"].as_string().label("url"),entities.c.data["release_year"].as_integer().label("year")))
        nodes = {row["id"]:{**row,"data":{"url":row["url"],"release_year":row["year"]}} for row in projected}
        projected_assets = cat.execute(sa.select(assets.c.id,assets.c.recording_id,
            assets.c.data["tags"]["artist"].label("credits"),assets.c.data["source_links"].label("sources"),
            assets.c.data["availability"].as_string().label("availability")))
        asset_rows = [{"id":row["id"],"recording_id":row["recording_id"],"data":{
            "tags":{"artist":row["credits"] or []},"source_links":row["sources"] or [],"availability":row["availability"]}} for row in projected_assets]
        resolve, verified_performers = cat.identity_snapshot()
        if any(seed not in nodes or nodes[seed]["kind"] != "recording" for seed in request.seed_recording_ids):
            raise ValueError("Unknown seed recording")
        if any(seed not in nodes or nodes[seed]["kind"] != "artist" for seed in request.seed_artist_ids):
            raise ValueError("Unknown seed artist")
        if request.era_min and request.era_max and request.era_min > request.era_max:
            raise ValueError("Era minimum is after maximum")
        events = applicable(cat, request.interest, request.session_id) if adaptive else []
        familiar = familiar_artists(cat)
        learned, preference_state = learned_weights(events)
        weights = learned.copy()
        if request.sound_weight is not None or request.context_weight is not None:
            sound = request.sound_weight if request.sound_weight is not None else 1 - request.context_weight
            context = request.context_weight if request.context_weight is not None else 1 - sound
            if sound + context == 0:
                raise ValueError("At least one branch weight must be positive")
            weights = np.array([sound, context]) / (sound + context)
        if request.mode == "audio":
            weights = np.array([1., 0.])
        elif request.mode == "context":
            weights = np.array([0., 1.])

        source_artists = defaultdict(set)
        entries = defaultdict(list)
        for relation in cat.execute(sa.select(relations.c.head,relations.c.tail,relations.c.rank).where(relations.c.kind=="artist_has_recording")):
            artist = resolve(relation["head"])
            source_artists[relation["tail"]].add(artist)
            entries[artist].append((relation["rank"] or 100, relation["tail"]))
        for asset in asset_rows:
            recording_id = asset["recording_id"]
            matched_recording = resolve(recording_id)
            source_artists[recording_id] = set(verified_performers.get(recording_id, set())) | set(verified_performers.get(matched_recording, set())) | (
                source_artists[matched_recording] if matched_recording != recording_id else set())
            for artist in source_artists[recording_id]:
                entries[artist].append((0,recording_id))
        seed_artists = {resolve(seed) for seed in request.seed_artist_ids}
        for recording in request.seed_recording_ids:
            seed_artists.update(source_artists[recording])

        graph = Graph(cat,nodes=nodes,include_edges=bool(weights[1]>0))
        from .catalog import RELATION_TYPES
        if any(key not in {*RELATION_TYPES, "verified_performer"} or not np.isfinite(value) or not 0 <= value <= 2
               for key, value in request.relation_weights.items()):
            raise ValueError("Relation weights must use supported types and values in [0, 2]")
        route_weights = {**path_weights(events), **request.relation_weights}
        graph_scores, paths = graph.traverse(sorted(seed_artists) + request.seed_recording_ids, route_weights)
        curated_scores, curated_paths = graph.traverse(sorted(seed_artists) + request.seed_recording_ids,
            route_weights, depth=6, allowed_kinds={"artist_has_recording", "verified_performer", "credited_to",
                                                 "episode_contains_track", "listed_track_adjacency", "episode_of_show", "curated_by"})
        for node_id, score in curated_scores.items():
            if score > graph_scores.get(node_id, -1):
                graph_scores[node_id], paths[node_id] = score, curated_paths[node_id]
        context_vectors, context_feature = load_context(cat) if weights[1]>0 and request.context_backend == "learned" else ({}, None)
        if weights[1]>0 and request.context_backend == "learned" and not context_feature:
            raise ValueError("No context model matches the current graph/identity revision; train context or use graph traversal")
        audio_rows, audio_matrix, segment_vectors = feature_matrix(cat, request.audio_backend) if weights[0] > 0 else ([], np.empty((0, 0)), [])
        audio_vectors = {row["entity_id"]: audio_matrix[i] for i, row in enumerate(audio_rows)}
        audio_metadata = {row["entity_id"]:row["data"] for row in audio_rows}
        from .affect import affect_model
        affect_predict, affect_report = affect_model(events, audio_vectors) if request.affect_weight else (None, {"ready":False,"requested":False})
        if request.affect_weight and (not request.affect_target or not affect_predict):
            raise ValueError("Affect matching requires a target and at least eight listener-labeled recordings, with predictions beating a held-out mean baseline on both dimensions")
        audio_segments = {row["entity_id"]: segment_vectors[i] for i, row in enumerate(audio_rows)}
        sound_seeds = [audio_vectors[seed] for seed in request.seed_recording_ids if seed in audio_vectors]
        if weights[0]>0 and request.sound_description:
            if not audio_rows:
                raise ValueError("Encode audio before using a musical text target")
            sound_seeds.append(self.text_vector(request.audio_backend, request.sound_description, audio_rows[0]["revision"]))
        audio_query = unit(np.mean(sound_seeds, axis=0)) if sound_seeds else None
        audio_query = query_adjustment(audio_query, events, audio_vectors, "sound")
        context_seeds = [context_vectors[seed] for seed in sorted(seed_artists) if seed in context_vectors]
        context_query = unit(np.mean(context_seeds, axis=0)) if context_seeds else None
        if context_query is not None:
            # Encode the requested/adapted route mix into the learned query,
            # rather than applying route preferences only to explanations.
            neighborhood = [(context_vectors[node],score) for node,score in graph_scores.items()
                            if score > 0 and node in context_vectors and nodes[node]["kind"] == "artist"]
            if neighborhood:
                vectors, strengths = zip(*neighborhood)
                route_target = unit(np.average(np.array(vectors), axis=0, weights=strengths))
                context_query = unit(.85 * context_query + .15 * route_target)
        # Recordings with unresolved performers never receive an invented context vector.
        recording_context = {}
        for recording, artists in source_artists.items():
            found = [context_vectors[a] for a in artists if a in context_vectors]
            if found:
                recording_context[recording] = unit(np.mean(found, axis=0))
        feedback_context = {**context_vectors, **recording_context}
        context_query = query_adjustment(context_query, events, feedback_context, "context")
        if weights[0] > 0 and audio_query is None:
            raise ValueError("The sound branch needs an encoded seed recording or a musical description")
        if weights[1] > 0 and not seed_artists:
            raise ValueError("The context branch needs a seed artist or a reviewed performer on the seed recording")

        audio_cal = calibration(audio_matrix)
        eligible_context = [v for k, v in context_vectors.items() if graph.adjacency[k]]
        context_cal = calibration(np.array(eligible_context)) if eligible_context else {"center": 0., "scale": 1., "method": "bounded-path-score"}
        exposure = defaultdict(int)
        for observation in cat.rows(evidence, source="listening_history"):
            p = observation["payload"]
            # Period snapshots overlap; use max, never sum all periods together.
            exposure[resolve(p["artist_id"])] = max(exposure[resolve(p["artist_id"])], int(p["entry"].get("playcount", 1)))
        local_assets = {row["recording_id"]: row for row in asset_rows}
        unavailable = {key for key,row in local_assets.items() if row["data"].get("availability") == "unavailable"}
        if unavailable & set(request.seed_recording_ids):
            raise ValueError("A starting file moved or changed. Scan your music folder and choose a current recording.")
        promotion = {event["payload"]["entity_id"]: event["payload"] for event in events if event["kind"] == "promotion"}
        candidates = set(audio_vectors) if weights[0] > 0 else set()
        if weights[1] > 0:
            candidates.update(node for node in graph.adjacency if nodes[node]["kind"] == "artist")
        scored = []
        for candidate_id in sorted(candidates):
            if candidate_id in unavailable:
                continue
            node = nodes[candidate_id]
            is_artist = node["kind"] == "artist"
            artist_ids = [resolve(candidate_id)] if is_artist else sorted(source_artists[candidate_id])
            if is_artist and request.require_entry_track and not entries[resolve(candidate_id)]:
                continue
            if candidate_id in request.seed_recording_ids or (is_artist and candidate_id in seed_artists):
                continue
            known = any(artist in familiar for artist in artist_ids)
            if known and request.suppress_familiar:
                continue
            if request.suppress_familiar and set(artist_ids)&seed_artists:
                continue
            year = node["data"].get("release_year")
            if (request.era_min is not None or request.era_max is not None) and (
                    year is None or year < (request.era_min or 0) or year > (request.era_max or 9999)):
                continue
            sound_raw, segment_match = None, None
            if candidate_id in audio_vectors and audio_query is not None:
                if request.aggregation == "segment" and request.seed_recording_ids:
                    query_segments = [audio_segments[s] for s in request.seed_recording_ids if s in audio_segments]
                    if query_segments:
                        # Max match for each query segment, then mean; exact scan.
                        query_segments = np.vstack(query_segments)
                        # Apply the same feedback/text target shift as the
                        # pooled query, preserving multi-segment matching.
                        original = unit(np.mean([audio_vectors[s] for s in request.seed_recording_ids if s in audio_vectors], axis=0))
                        query_segments = unit(query_segments + (audio_query - original))
                        matches = query_segments @ audio_segments[candidate_id].T
                        sound_raw = float(matches.max(axis=1).mean())
                        location = np.unravel_index(matches.argmax(), matches.shape)
                        segment_match = {"query_segment": int(location[0]), "candidate_segment": int(location[1]), "cosine": float(matches[location])}
                        origins = [(seed,start) for seed in request.seed_recording_ids if seed in audio_segments
                                   for start in audio_metadata[seed].get("starts",[None]*len(audio_segments[seed]))]
                        if int(location[0]) < len(origins):
                            segment_match["query_recording_id"],segment_match["query_start_seconds"] = origins[int(location[0])]
                        starts=audio_metadata[candidate_id].get("starts",[])
                        segment_match["candidate_start_seconds"] = starts[int(location[1])] if int(location[1])<len(starts) else None
                if sound_raw is None:
                    sound_raw = float(audio_vectors[candidate_id] @ audio_query)
            context_raw, candidate_paths = None, []
            related_ids = artist_ids + ([] if is_artist else [candidate_id])
            for related in related_ids:
                if related in paths:
                    candidate_paths.append(paths[related])
            if weights[1] > 0:
                if request.context_backend == "learned":
                    vector = context_vectors.get(candidate_id) if is_artist else recording_context.get(candidate_id)
                    if vector is not None and context_query is not None:
                        context_raw = float(vector @ context_query)
                else:
                    found = [graph_scores[related] for related in related_ids if related in graph_scores]
                    if any(artist in seed_artists for artist in artist_ids):
                        found.append(1.)
                    context_raw = max(found) if found else None
            sound_score = (sound_raw - audio_cal["center"]) * audio_cal["scale"] if sound_raw is not None else None
            context_score = (context_raw - context_cal["center"]) * context_cal["scale"] if context_raw is not None else None
            covered = [sound_score is not None, context_score is not None]
            if request.coverage == "complete" and any(weight > 0 and not has for weight, has in zip(weights, covered)):
                continue
            if not any(has and weight > 0 for weight, has in zip(weights, covered)):
                continue
            score = float(weights @ np.array([sound_score or 0., context_score or 0.]))
            artist_exposure = max((exposure[a] for a in artist_ids), default=0)
            novelty = 1 / (1 + np.log1p(artist_exposure))
            artist_entries = sorted({entry for artist in artist_ids for entry in entries[artist]})
            entry_id = artist_entries[0][1] if artist_entries else None
            asset = local_assets.get(entry_id if is_artist else candidate_id)
            thin = bool(artist_ids) and max((len(graph.adjacency[a]) for a in artist_ids), default=0) <= 3
            affect_coordinates, affect_match = None, None
            if affect_predict and candidate_id in audio_vectors:
                affect_coordinates = affect_predict(audio_vectors[candidate_id]).tolist()
                target = np.array([request.affect_target.valence, request.affect_target.energy])
                affect_match = 1 - float(np.linalg.norm(affect_coordinates - target)) / np.sqrt(8)
            provenance = [promotion[key] for key in [candidate_id,*artist_ids] if key in promotion]
            promotion_signal = max(({"reported_paid":.25,"verified_paid":1.,"reported_organic":0.,"unknown":0.}[p["status"]] for p in provenance),default=0.)
            item = {"id": candidate_id, "kind": node["kind"], "name": node["name"], "artist_ids": artist_ids,
                    "artists": [nodes[a]["name"] for a in artist_ids], "recording_id": entry_id if is_artist else candidate_id,
                    "source_credits": asset["data"].get("tags",{}).get("artist",[]) if asset else [],
                    "entry_track": nodes[entry_id]["name"] if entry_id else None,
                    "entry_url": nodes[entry_id]["data"].get("url") if entry_id else None,
                    "url": node["data"].get("url"), "asset_id": asset["id"] if asset else None,
                    "source_urls": [ref["url_without_parameters"] for ref in asset["data"].get("source_links",[])] if asset else [],
                    "scores": {"sound": sound_score, "context": context_score},
                    "raw_scores": {"sound_cosine": sound_raw, "context": context_raw}, "joint_score": score,
                    "selection_score": score + request.discovery * .25 * novelty + request.affect_weight * (affect_match or 0) - request.promotion_weight * promotion_signal,
                    "promotion": {"status":"unknown" if not provenance else provenance[-1]["status"],"signal":promotion_signal,"attribution":"listener-supplied provenance; see feedback evidence" if provenance else "no provenance observation"},
                    "affect": {"coordinates": affect_coordinates, "match": affect_match, "status": "listener-calibrated estimate" if affect_coordinates else "unavailable"},
                    "coverage": {"audio": covered[0], "context": covered[1], "performer": bool(artist_ids)},
                    "branches_used":{"audio":bool(weights[0]>0),"context":bool(weights[1]>0)},
                    "familiar_at_presentation": known, "exposure_count_lower_bound": int(artist_exposure),
                    "discovery_status": "confirmed_familiar" if known else "not_confirmed_familiar" if artist_ids else "performer_unresolved",
                    "thin_documentation": thin, "paths": candidate_paths, "matched_segments": segment_match,
                    "source_namespace": node["namespace"]}
            scored.append(item)
        scored.sort(key=lambda item: (-item["selection_score"], item["id"]))
        # Exploration is a soft tie preference within 0.5 calibrated score units.
        slate, selected_artists, selected_credits = [], set(), set()
        while scored and len(slate) < request.limit:
            candidates_now = [item for item in scored if not (set(item["artist_ids"]) & selected_artists)
                              and not (not item["artist_ids"] and set(item["source_credits"]) & selected_credits)]
            if not candidates_now:
                break
            best = candidates_now[0]
            target = round(request.exploration * (len(slate) + 1))
            if sum(item["thin_documentation"] for item in slate) < target:
                alternatives = [item for item in candidates_now if item["thin_documentation"] and item["selection_score"] >= best["selection_score"] - .5]
                if alternatives:
                    best = alternatives[0]
            slate.append(best)
            selected_artists.update(best["artist_ids"])
            selected_credits.update(best["source_credits"])
            scored.remove(best)
        versions = {"catalog_revision": graph.revision, "audio_feature_ids": [row["id"] for row in audio_rows],
                    "context_feature_id": context_feature["id"] if context_feature else None, "retriever": "exact-joint-v1",
                    "weights": weights.tolist(), "calibration": {"sound": audio_cal, "context": context_cal},
                    "active_feedback_ids": [row["id"] for row in events], "preference_state": preference_state,
                    "coverage_policy": request.coverage, "missing_branch_score": "neutral calibrated zero; coverage remains missing",
                    "source_weights": path_weights(events), "memory": memory(events)}
        versions["affect_calibration"] = affect_report
        if cat.revision() != graph.revision:
            raise ValueError("The catalog changed during retrieval; search again against the updated identities and evidence")
        run_id = uuid.uuid4().hex
        if persist:
            cat.add(runs, {"id": run_id, "request": request.model_dump(), "slate": slate, "versions": versions, "created_at": now()})
        return {"run_id": run_id if persist else None, "items": slate, "versions": versions,
                "warnings": (["These local audio results include unresolved performers; they are an encoder study, not verified unfamiliar-artist discoveries."]
                             if any(not item["artist_ids"] for item in slate) else []) +
                            (["No matches have a known release year within this range. Local upload/date tags are not treated as verified release dates."]
                             if not slate and (request.era_min is not None or request.era_max is not None) else
                             ["No candidates meet the requested branch coverage. Review performer links, encode more recordings, or choose a single branch."] if not slate else [])}
