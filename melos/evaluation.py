"""Reproducible engineering benchmarks and real-judgment evaluation exports."""

from collections import defaultdict
import json
from pathlib import Path
import time

import numpy as np

from .audio import feature_matrix
from .catalog import entities, feedback, runs, now
from .retrieval import Request, Retriever


def audio_benchmark(cat, settings, k=10, max_queries=100):
    if not 1 <= max_queries <= 1000:
        raise ValueError("Benchmark 1–1,000 deterministic seed queries")
    nodes = {row["id"]: row for row in cat.rows(entities)}
    backends, rankings = {}, {}
    inputs = {backend:feature_matrix(cat,backend) for backend in ("clap","muq-mulan")}
    shared = sorted(set(r["entity_id"] for r in inputs["clap"][0]) & set(r["entity_id"] for r in inputs["muq-mulan"][0]))
    matched_candidates = len(shared) >= 2
    for backend in ("clap", "muq-mulan"):
        rows, matrix, segments = inputs[backend]
        full_coverage = len(rows)
        if matched_candidates:
            lookup = {row["entity_id"]:i for i,row in enumerate(rows)}
            selected = [lookup[key] for key in shared]
            rows, matrix, segments = [rows[i] for i in selected],matrix[selected],[segments[i] for i in selected]
        if len(rows) < 2:
            backends[backend] = {"coverage": len(rows), "status": "insufficient encoded recordings"}
            continue
        started = time.perf_counter()
        query_ids = sorted(np.random.default_rng(31).choice(len(rows),size=min(max_queries,len(rows)),replace=False).tolist())
        # Bound memory at large library sizes; never allocate an N by N matrix.
        cosine = matrix[query_ids] @ matrix.T
        cosine[np.arange(len(query_ids)),query_ids] = -np.inf
        ranks = np.argsort(-cosine, axis=1)[:, :min(k, len(rows)-1)]
        elapsed = time.perf_counter() - started
        results = []
        for query_index,i in enumerate(query_ids):
            row = rows[i]
            pooled = ranks[query_index].tolist()
            richer = np.array([float((segments[i] @ vectors.T).max(axis=1).mean()) if j != i else -np.inf
                               for j, vectors in enumerate(segments)])
            segment_ranks = np.argsort(-richer)[:min(k, len(rows)-1)].tolist()
            rankings[(backend, row["entity_id"])] = [rows[j]["entity_id"] for j in pooled]
            results.append({"seed": row["entity_id"], "name": nodes[row["entity_id"]]["name"],
                            "pooled_neighbors": [{"id": rows[j]["entity_id"], "name": nodes[rows[j]["entity_id"]]["name"], "cosine": float(cosine[query_index,j])} for j in pooled],
                            "segment_neighbors": [rows[j]["entity_id"] for j in segment_ranks],
                            "pooled_segment_overlap": len(set(pooled) & set(segment_ranks)) / len(pooled)})
        backends[backend] = {"coverage": full_coverage, "evaluated_candidates":len(rows), "query_count":len(query_ids), "checkpoint_revision": rows[0]["revision"],
                             "feature_ids": [row["id"] for row in rows], "pooled_query_ms": elapsed * 1000,
                             "mean_pooled_segment_overlap": float(np.mean([r["pooled_segment_overlap"] for r in results])), "queries": results}
    common = sorted({entity for backend, entity in rankings if ("clap", entity) in rankings and ("muq-mulan", entity) in rankings}) if matched_candidates else []
    overlap = [len(set(rankings[("clap", seed)]) & set(rankings[("muq-mulan", seed)])) / min(k, len(rankings[("clap", seed)])) for seed in common]
    report = {"created_at": now(), "k": k, "query_budget":max_queries,
              "candidate_policy":"shared encoded catalog" if matched_candidates else "single-backend coverage; no cross-backend comparison",
              "backends": backends, "shared_seeds": len(common),
              "mean_backend_neighbor_overlap": float(np.mean(overlap)) if overlap else None,
              "quality_winner": None, "listening_judgments": 0,
              "limitations": "Coverage, latency and neighbor disagreement are engineering measurements. A useful backend/aggregation winner requires actual blinded listening judgments and both pilot interests."}
    path = settings.artifacts / "evaluation" / "audio-benchmark.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    return report


def ablation(cat, settings, request):
    request = Request.model_validate(request)
    retriever = Retriever(cat, settings)
    results = []
    variants = [("audio", "graph", False), ("context", "graph", False), ("context", "learned", False),
                ("joint", "learned", False), ("joint", "learned", True)]
    for mode, backend, adaptive in variants:
        variant = request.model_copy(update={"mode": mode, "context_backend": backend})
        started = time.perf_counter()
        try:
            result = retriever.search(variant, persist=False, adaptive=adaptive)
            results.append({"mode": mode, "context_backend": backend, "adaptive": adaptive, "items": result["items"],
                            "versions": result["versions"], "warnings": result["warnings"], "milliseconds": (time.perf_counter()-started)*1000})
        except ValueError as exc:
            results.append({"mode": mode, "context_backend": backend, "adaptive": adaptive, "error": str(exc)})
    report = {"created_at": now(), "request": request.model_dump(), "variants": results,
              "comparability": "Only compare quality when variants have the same eligible recording/artist access and real judgment budgets. Missing branches are reported, not scored as failure."}
    path = settings.artifacts / "evaluation" / "ablation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    return report


def outcome_report(cat):
    """Use actual events and presentation-time familiarity; no unheard negatives."""
    presentations = {run["id"]: run for run in cat.rows(runs)}
    events = [row for row in cat.rows(feedback, active=True) if row["kind"] in {"rating", "like", "pairwise"}]
    ratings = defaultdict(list)
    discoveries = set()
    for event in events:
        p = event["payload"]
        if event["kind"] == "rating":
            ratings[p["dimension"]].append(p["value"])
        if event["kind"] == "like":
            presentation = p["presentation"]
            if not presentation["familiar_at_presentation"]:
                discoveries.update(presentation["artist_ids"])
    return {"created_at": now(), "presentations": len(presentations), "actual_judgment_events": len(events),
            "confirmed_liked_artists_not_confirmed_familiar_at_presentation": len(discoveries),
            "dimensions": {dimension: {"judgments": len(values), "positive": sum(value > 0 for value in values),
                                       "neutral": values.count(0), "negative": sum(value < 0 for value in values)} for dimension, values in ratings.items()},
            "quality_conclusion": None, "limitations": "No assumption that unfamiliarity was known from an incomplete history. This is a descriptive single-user event report; retention and controlled discovery evaluation require follow-up judgments."}


def grouped_holdout(records, field, fraction=.2, seed=29):
    """Whole artists, episodes, source origins, or sessions stay on one side."""
    if not 0 < fraction < 1 or any(field not in row for row in records):
        raise ValueError("A group field on every record and a valid fraction are required")
    groups = sorted({str(row[field]) for row in records})
    shuffled = np.random.default_rng(seed).permutation(groups)
    heldout = set(shuffled[:max(1, round(len(groups)*fraction))])
    return ([row for row in records if str(row[field]) not in heldout],
            [row for row in records if str(row[field]) in heldout])
