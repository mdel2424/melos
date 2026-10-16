"""Event-based, scoped preference learning from actual listener judgments."""

import json
import math
import uuid

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, softmax

from .catalog import entities, feedback, runs, now

KINDS = {"pairwise", "rating", "familiar", "like", "lesson", "affect", "promotion"}
SCOPES = {"session", "interest", "global"}


def applicable(cat, interest, session_id):
    return sorted([row for row in cat.rows(feedback, active=True)
                   if row["scope"] == "global" or
                   (row["scope"] == "interest" and row["interest"] == interest) or
                   (row["scope"] == "session" and row["session_id"] == session_id)], key=lambda row: (row["created_at"], row["id"]))


def slate_item(cat, run_id, entity_id):
    run = cat.get(runs, run_id) if run_id else None
    if not run:
        raise ValueError("Feedback requires an existing presentation")
    matches = [item for item in run["slate"] if item["id"] == entity_id]
    if not matches:
        raise ValueError("The item was not in this presentation")
    return matches[0]


def record_feedback(cat, kind, payload, run_id=None, scope="session", interest="all", session_id="default"):
    if kind not in KINDS or scope not in SCOPES:
        raise ValueError("Invalid feedback kind or scope")
    if scope == "interest" and interest == "all":
        raise ValueError("Choose an interest before saving interest-scoped feedback")
    if not isinstance(payload, dict):
        raise ValueError("Feedback payload must be an object")
    payload = dict(payload)
    if run_id is not None and not cat.get(runs,run_id):
        raise ValueError("Unknown presentation")
    if kind in {"pairwise", "rating", "like", "affect"} and payload.get("listened") is not True:
        raise ValueError("A listening judgment must be explicitly marked as listened")
    if kind == "pairwise":
        winner = slate_item(cat, run_id, payload.get("winner"))
        loser = slate_item(cat, run_id, payload.get("loser"))
        if winner["id"] == loser["id"]:
            raise ValueError("A comparison needs two different items")
        # Freeze the scores actually presented. Corrections never rewrite them.
        payload["delta"] = [(winner["scores"].get(k) or 0) - (loser["scores"].get(k) or 0)
                            for k in ("sound", "context")]
        payload["coverage"] = [winner["scores"].get(k) is not None and loser["scores"].get(k) is not None
                               for k in ("sound", "context")]
    if kind in {"rating", "like", "promotion"}:
        item = slate_item(cat, run_id, payload.get("entity_id"))
        payload["presentation"] = item
    if kind == "rating":
        if payload.get("dimension") not in {"sound", "context", "overall", "explore"} or type(payload.get("value")) is not int or payload["value"] not in {-1, 0, 1}:
            raise ValueError("Rate sound, context, overall or explore with -1, 0 or 1")
    if kind in {"familiar", "like"}:
        if kind == "like":
            item = payload["presentation"]
            artist_ids = item.get("artist_ids", [])
            if not artist_ids:
                raise ValueError("Review the recording's performer before marking the artist familiar")
            payload["artist_ids"] = artist_ids
            payload["familiar"] = True
        else:
            artist_ids = payload.get("artist_ids", [])
            if not artist_ids or type(payload.get("familiar")) is not bool:
                raise ValueError("Familiarity requires artists and an explicit true/false correction")
        for artist_id in artist_ids:
            artist = cat.get(entities, artist_id)
            if not artist or artist["kind"] != "artist":
                raise ValueError("Unknown artist")
    if kind == "lesson" and (not isinstance(payload.get("text"), str) or not payload["text"].strip() or len(payload["text"]) > 4000):
        raise ValueError("A lesson requires text, up to 4,000 characters")
    if kind == "affect":
        item = cat.get(entities, payload.get("entity_id"))
        if not item or item["kind"] != "recording" or any(type(payload.get(k)) not in (int,float) or not math.isfinite(payload[k]) or not -1 <= payload[k] <= 1 for k in ("valence", "energy")):
            raise ValueError("Affect labels need a recording and valence/energy in [-1, 1]")
    if kind == "promotion":
        if payload.get("status") not in {"reported_paid", "verified_paid", "reported_organic", "unknown"}:
            raise ValueError("Unknown promotion status")
        if payload["status"] == "verified_paid" and not payload.get("evidence_ids"):
            raise ValueError("Verified provenance needs evidence")
        from .catalog import evidence
        if any(not cat.get(evidence, ev) for ev in payload.get("evidence_ids", [])):
            raise ValueError("Unknown provenance evidence")
    event_id = uuid.uuid4().hex
    with cat.transaction():
        cat.add(feedback, {"id": event_id, "run_id": run_id, "kind": kind, "scope": scope, "interest": interest,
                           "session_id": session_id, "payload": payload, "active": True, "created_at": now()})
    return event_id


def correct_feedback(cat, event_id, active):
    if type(active) is not bool:
        raise ValueError("Correction must specify active true or false")
    with cat.transaction():
        row = cat.get(feedback, event_id)
        if not row or row["kind"] == "correction":
            raise ValueError("Unknown or non-correctable feedback")
        cat.execute(feedback.update().where(feedback.c.id == event_id).values(active=active))
        correction_id = uuid.uuid4().hex
        cat.add(feedback, {"id": correction_id, "run_id": row["run_id"], "kind": "correction", "scope": row["scope"],
                           "interest": row["interest"], "session_id": row["session_id"], "payload": {"target_id": event_id, "active": active},
                           "active": True, "created_at": now()})
    return correction_id


def familiar_artists(cat):
    # Familiarity is factual library state across sessions; correcting it is not
    # a change of taste. Preserve the original presentation-time state in runs.
    state = {}
    rows = sorted(cat.rows(feedback, active=True), key=lambda row: (row["created_at"], row["id"]))
    for row in rows:
        if row["kind"] in {"familiar", "like"}:
            for artist in row["payload"]["artist_ids"]:
                state[cat.resolve(artist)] = row["payload"]["familiar"]
    from .catalog import evidence
    for observation in cat.rows(evidence, source="listening_history"):
        if observation["payload"]["signal"] == "confirmed_love":
            state.setdefault(cat.resolve(observation["payload"]["artist_id"]), True)
    return {artist for artist, familiar in state.items() if familiar}


def learned_weights(events, prior=(0.65, 0.35)):
    # Single-branch comparisons can update that query, but cannot identify the
    # sound/context tradeoff without both presentation-time branch scores.
    deltas = [np.asarray(row["payload"]["delta"])
              for row in events if row["kind"] == "pairwise" and all(row["payload"]["coverage"])]
    if not deltas:
        return np.array(prior), {"comparisons": 0, "uncertainty": "unfitted"}
    x = np.array(deltas)
    initial = np.log(prior)
    def objective(offset):
        weights = softmax(initial + offset)
        return np.logaddexp(0, -(x @ weights) * 4).sum() + 0.75 * (offset @ offset)
    fit = minimize(objective, np.zeros(2), method="BFGS")
    return softmax(initial + fit.x), {"comparisons": len(x), "uncertainty": "few personal observations" if len(x) < 30 else "requires held-out evaluation"}


def path_weights(events):
    counts = {}
    for row in events:
        p = row["payload"]
        if row["kind"] != "rating" or p["dimension"] not in {"explore", "context"} or p["value"] == 0:
            continue
        # Attribution is shared over overlapping routes, not full credit each.
        kinds = {step["kind"] for path in p["presentation"].get("paths", []) for step in path}
        kinds.update(f'node:{step[side]}' for path in p["presentation"].get("paths", []) for step in path
                     for side in ("from", "to") if step.get(side + "_kind") in {"show", "curator"})
        for kind in kinds:
            positive, total = counts.get(kind, (4., 8.))
            weight = 1 / max(len(kinds), 1)
            counts[kind] = (positive + weight * (p["value"] > 0), total + weight)
    return {kind: 2 * positive / total for kind, (positive, total) in counts.items()}


def memory(events, limit=20):
    result = []
    for event in events:
        p = event["payload"]
        if event["kind"] == "lesson":
            result.append({"id": event["id"], "text": p["text"], "scope": event["scope"], "attribution": "listener preference"})
        elif p.get("raw_text"):
            result.append({"id": event["id"], "text": p["raw_text"], "scope": event["scope"], "attribution": "listener feedback"})
    return result[-limit:]
