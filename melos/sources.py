"""Bounded, resumable expansion through published Last.fm relationships."""

from collections import defaultdict
import json
from pathlib import Path
import time

from scripts.lastfm_snapshot import SnapshotError, fetch, load_api_key

from .catalog import entities, evidence, relations, now, stable_id
from .config import ROOT


def expansion_plan(cat, per_interest=20):
    if not 1 <= per_interest <= 50:
        raise ValueError("Choose 1–50 additional artist labels per interest")
    nodes = {row["id"]: row for row in cat.rows(entities)}
    # This only excludes observed snapshot labels, not a fabricated full library.
    exposed = {row["payload"]["artist_id"] for row in cat.rows(evidence, source="listening_history")}
    exposed.update(row["id"] for row in nodes.values() if row["data"].get("exposure_anchor"))
    exposed_names = {nodes[node]["name"].casefold() for node in exposed}
    by_seed = defaultdict(list)
    for edge in cat.rows(relations, kind="lastfm_artist_similarity"):
        head = nodes[edge["head"]]
        if not head["data"].get("pilot_id") or nodes[edge["tail"]]["name"].casefold() in exposed_names:
            continue
        by_seed[head["data"].get("interest", "all"), head["id"]].append(edge)
    grouped = defaultdict(list)
    for (interest, seed), edges in sorted(by_seed.items()):
        grouped[interest].append(sorted(edges, key=lambda edge: edge["rank"] or 999))
    selected, seen = [], set()
    for interest, lists in sorted(grouped.items()):
        count = 0
        for position in range(max((len(rows) for rows in lists), default=0)):
            for edges in lists:
                if position >= len(edges):
                    continue
                edge = edges[position]
                artist = nodes[edge["tail"]]
                if artist["id"] in seen:
                    continue
                selected.append({"artist_id": artist["id"], "name": artist["name"], "interest": interest,
                                 "retrieval_relation_id": edge["id"], "familiarity": "no observation in partial snapshot; unconfirmed"})
                seen.add(artist["id"])
                count += 1
                if count >= per_interest:
                    break
            if count >= per_interest:
                break
    return selected


def extend_lastfm(cat, output, per_interest=20, progress=None):
    """At most two requests per planned artist, spaced one second apart."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    plan_path = output / "plan.json"
    plan = json.loads(plan_path.read_text()) if plan_path.exists() else expansion_plan(cat, per_interest)
    if len(plan) > 100:
        raise ValueError("Expansion manifest exceeds the 100-artist limit")
    if not plan_path.exists():
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2))
    nodes = {row["id"]: row for row in cat.rows(entities)}
    exposed = {row["payload"]["artist_id"] for row in cat.rows(evidence, source="listening_history")}
    exposed.update(row["id"] for row in nodes.values() if row["data"].get("exposure_anchor"))
    exposed_names = {nodes[node]["name"].casefold() for node in exposed}
    reviewed = [{**item,"exposure_observed":item["name"].casefold() in exposed_names,
                 "familiarity":"unconfirmed; source label exposure is a separate signal"} for item in plan]
    (output/"plan-reviewed.json").write_text(json.dumps(reviewed,ensure_ascii=False,indent=2))
    key = load_api_key(ROOT / ".env")
    requested = False
    completed = []
    for item in plan:
        if not cat.get(entities, item["artist_id"]):
            raise ValueError("Expansion plan references an unknown source artist")
        for method, section, params in (
            ("artist.getTopTracks", "toptracks", {"artist":item["name"], "autocorrect":0, "limit":5, "page":1}),
            ("artist.getSimilar", "similarartists", {"artist":item["name"], "autocorrect":0, "limit":50}),
        ):
            path = output / f'{stable_id(item["artist_id"], method)}.json'
            if path.exists():
                saved = json.loads(path.read_text())
                if saved.get("params") != params or saved.get("method") != method:
                    raise ValueError("Cached expansion parameters differ; use a fresh output directory")
            else:
                if requested:
                    time.sleep(1)
                payload = fetch(key, method, params)
                requested = True
                saved = {"method":method,"params":params,"response":payload,"fetched_at":now()}
                if not isinstance(payload.get(section), dict):
                    raise SnapshotError("Unexpected Last.fm shape; expansion coverage is unknown")
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps(saved,ensure_ascii=False,indent=2)); temporary.replace(path)
            payload = saved["response"]
            if not isinstance(payload.get(section), dict):
                raise ValueError("Invalid cached expansion response")
            rows = payload[section].get("track" if section=="toptracks" else "artist", [])
            if isinstance(rows,dict):
                rows=[rows] if rows else []
            if not isinstance(rows,list) or any(not isinstance(row,dict) or not isinstance(row.get("name"),str) for row in rows):
                raise ValueError("Invalid Last.fm candidate records")
            with cat.transaction():
                ev = cat.observe("lastfm", str(path), saved, saved["fetched_at"])
                for rank,row in enumerate(rows,1):
                    if section=="toptracks":
                        recording=cat.entity("recording","lastfm",row.get("url") or stable_id(item["artist_id"],row["name"]),row["name"],
                                             {"url":row.get("url"),"supplied_mbid":row.get("mbid"),"version_status":"source listing"})
                        cat.relate(item["artist_id"],recording,"artist_has_recording",ev,rank=rank,
                                   data={"attribution":"Last.fm top-track source credit; canonical recording unresolved"})
                    else:
                        artist=cat.entity("artist","lastfm",row["name"],row["name"],{"url":row.get("url"),"supplied_mbid":row.get("mbid")})
                        cat.relate(item["artist_id"],artist,"lastfm_artist_similarity",ev,rank=rank,weight=float(row["match"]))
        completed.append(item["artist_id"])
        if progress:
            progress({"completed":len(completed),"planned":len(plan),"artist":item["name"]})
    report={"completed_at":now(),"planned":len(plan),"completed":completed,"catalog":cat.stats(),
            "selected_with_observed_exposure":sum(row["exposure_observed"] for row in reviewed),
            "limitations":"Unobserved in a partial snapshot does not establish unfamiliarity. Source names, supplied IDs, and entry recordings remain reviewable; no new audio was obtained."}
    (output/"report.json").write_text(json.dumps(report,indent=2))
    return report
