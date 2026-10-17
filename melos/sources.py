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


def enrich_library(cat, settings, limit=30, progress=None, cancelled=None, fetcher=None):
    """A bounded source graph for pilot labels and listener-confirmed artists.

    Artist labels are queried as Last.fm labels, never auto-resolved through a
    supplied MBID. Local uploader credits remain proposed performer joins.
    """
    from .catalog import assets, links
    if not 1 <= limit <= 100:
        raise ValueError("Enrich between one and 100 artist labels at a time")
    key = load_api_key(ROOT / ".env")
    fetcher = fetcher or fetch
    directory = settings.artifacts / "sources" / "library-lastfm-v1"
    directory.mkdir(parents=True,exist_ok=True)
    pilot = json.loads((ROOT / "config/pilot-artists.json").read_text())["artists"]
    with cat.transaction():
        for row in pilot:
            cat.entity("artist","lastfm",row["source_name"],row["source_name"],
                       {"pilot_id":row["id"],"interest":row["interest"],"exposure_anchor":row.get("anchor",False)})
    names = {row["id"]:row for row in cat.rows(entities,kind="artist")}
    verified = {link["target_id"] for link in cat.rows(links,role="performer",status="verified")}
    # Balanced pilot coverage, with actual confirmed local artists first.
    anchors = sorted(names.values(),key=lambda r:(r["id"] not in verified, not bool(r["data"].get("pilot_id")),r["name"].casefold()))
    anchors = [r for r in anchors if r["namespace"] == "lastfm"][:limit]
    requested = False
    request_count, completed = 0, 0

    def response(method, params):
        nonlocal requested, request_count
        path = directory / f"{stable_id(method,params)}.json"
        if path.exists():
            saved = json.loads(path.read_text())
        else:
            if requested:
                time.sleep(1)
            payload = fetcher(key,method,params)
            requested = True; request_count += 1
            saved = {"method":method,"params":params,"response":payload,"fetched_at":now()}
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(saved,ensure_ascii=False)); temp.replace(path)
        return saved,path

    def tracks(artist):
        saved,path = response("artist.getTopTracks",{"artist":artist["name"],"autocorrect":0,"limit":3,"page":1})
        section = saved["response"].get("toptracks")
        if not isinstance(section,dict):
            raise ValueError("Last.fm returned an invalid top-track response")
        rows = section.get("track",[])
        rows = [rows] if isinstance(rows,dict) else rows
        with cat.transaction():
            ev = cat.observe("lastfm",str(path),saved,saved["fetched_at"])
            for rank,row in enumerate(rows,1):
                rec = cat.entity("recording","lastfm",row.get("url") or stable_id(artist["id"],row["name"]),row["name"],{"url":row.get("url")})
                cat.relate(artist["id"],rec,"artist_has_recording",ev,rank=rank)

    neighbors = {}
    for artist in anchors:
        if cancelled and cancelled():
            break
        saved,path = response("artist.getSimilar",{"artist":artist["name"],"autocorrect":0,"limit":30})
        section = saved["response"].get("similarartists")
        if not isinstance(section,dict):
            raise ValueError("Last.fm returned an invalid artist-similarity response")
        rows = section.get("artist",[])
        rows = [rows] if isinstance(rows,dict) else rows
        with cat.transaction():
            ev = cat.observe("lastfm",str(path),saved,saved["fetched_at"])
            for rank,row in enumerate(rows,1):
                target = cat.entity("artist","lastfm",row["name"],row["name"],{"url":row.get("url"),"supplied_mbid":row.get("mbid")})
                cat.relate(artist["id"],target,"lastfm_artist_similarity",ev,rank=rank,weight=float(row["match"]))
                if rank <= 3:
                    neighbors[target] = {"id":target,"name":row["name"]}
        tracks(artist)
        completed += 1
        if progress:
            progress({"stage":"enrich","completed":completed,"total":len(anchors),"requests":request_count,"artist":artist["name"]})
    # Entry recordings make the strongest context routes usable immediately.
    for artist in list(neighbors.values())[:limit]:
        if cancelled and cancelled():
            break
        tracks(artist)
    labels = defaultdict(list)
    for artist in cat.rows(entities,kind="artist"):
        if artist["namespace"] == "lastfm":
            labels[artist["name"].casefold()].append(artist)
    with cat.transaction():
        for asset in cat.rows(assets):
            for credit in asset["data"].get("tags",{}).get("artist",[]):
                for artist in labels.get(credit.casefold(),[]):
                    ev = cat.observe("local_credit_candidate",asset["id"],{"literal_credit":credit,"artist_label":artist["name"]})
                    cat.propose(asset["recording_id"],artist["id"],"performer",ev,
                                "Exact source-credit label match only. Confirm the performer; this may be an uploader.")
    report = {"completed":completed,"total":len(anchors),"requests":request_count,"finished_at":now()}
    (directory/"report.json").write_text(json.dumps(report,indent=2))
    return report
