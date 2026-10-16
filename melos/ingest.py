"""Idempotent imports of the existing audit artifacts. No network requests."""

import json
from pathlib import Path

from .catalog import assets, entities, links, stable_id


def read(path):
    return json.loads(Path(path).read_text())


def jsonl(path):
    with Path(path).open() as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def import_pilot(cat, directory):
    directory = Path(directory)
    coverage = read(directory / "coverage.json")
    with cat.transaction():
        for artist in coverage["artists"]:
            head = cat.entity("artist", "lastfm", artist["source_name"], artist["source_name"],
                              {"pilot_id": artist["id"], "interest": artist["interest"], "exposure_anchor": True})
            ev = cat.observe("pilot_audit", str(directory / "coverage.json"), artist, coverage.get("summarized_at"))
            for mbid in artist.get("supplied_artist_mbids", []):
                target = cat.entity("artist", "musicbrainz", mbid, f"Unreviewed MusicBrainz {mbid}")
                cat.propose(head, target, "identity", ev, "Source-supplied identifier; same-name collisions require review.")
            for rank, track in enumerate(artist.get("track_candidates", []), 1):
                recording = cat.entity("recording", "lastfm", track.get("url") or stable_id(head, track["name"]),
                                       track["name"], {"supplied_mbid": track.get("mbid"), "url": track.get("url"), "version_status": "source_listing"})
                cat.relate(head, recording, "artist_has_recording", ev, rank=rank,
                           data={"attribution": "Last.fm artist top-track listing; canonical identity unverified"})
        for edge in jsonl(directory / "similarity_edges.jsonl"):
            head = cat.entity("artist", "lastfm", edge["source_name"], edge["source_name"])
            tail = cat.entity("artist", "lastfm", edge["target_name"], edge["target_name"],
                              {"supplied_mbid": edge.get("target_mbid"), "url": edge.get("target_url")})
            ev = cat.observe("lastfm", str(directory / "similarity_edges.jsonl"), edge, edge.get("fetched_at"))
            cat.relate(head, tail, "lastfm_artist_similarity", ev,
                       weight=float(edge["source_match"]), rank=edge["source_rank"])
        path = directory / "aoty_similarity_edges.jsonl"
        if path.exists():
            for edge in jsonl(path):
                head = cat.entity("artist", "aoty", edge["source_url"], edge["source_name"], {"url": edge["source_url"]})
                # Target links were not captured: do not invent canonical AOTY IDs.
                tail = cat.entity("artist", "aoty_label", edge["target_name"], edge["target_name"])
                ev = cat.observe("aoty", edge["source_url"], edge, edge.get("checked_at"))
                cat.relate(head, tail, "aoty_artist_similarity", ev, rank=edge["observed_order"])
        path = directory / "nts_episode_observations.json"
        if path.exists():
            for item in read(path)["episodes"]:
                ev = cat.observe("nts", item["url"], item, item.get("checked_at"))
                episode = cat.entity("episode", "nts", item["url"], f'{item["show"]} · {item["date"]}',
                                     {"date": item["date"], "url": item["url"], "capture_scope": item["capture_scope"]})
                show = cat.entity("show", "nts", item["show"], item["show"])
                curator = cat.entity("curator", "nts_credit", item["curator_credit"], item["curator_credit"])
                cat.relate(episode, show, "episode_of_show", ev)
                cat.relate(episode, curator, "curated_by", ev)

                def track_node(track):
                    performer = cat.entity("artist", "nts_credit", track["artist_credit"], track["artist_credit"],
                                           {"identity_status": "literal unsplit tracklist credit"})
                    rec = cat.entity("recording", "nts", stable_id(item["url"], track), track["title"],
                                     {"raw_credit": track["artist_credit"], "url": item["url"], "version_status": "unresolved"})
                    cat.relate(episode, rec, "episode_contains_track", ev)
                    cat.relate(rec, performer, "credited_to", ev)
                    cat.relate(performer, rec, "artist_has_recording", ev)
                    return rec

                for snippet_index, snippet in enumerate(item.get("ordered_snippets", [])):
                    sequence = [track_node(track) for track in snippet]
                    for position, (head, tail) in enumerate(zip(sequence, sequence[1:])):
                        cat.relate(head, tail, "listed_track_adjacency", ev,
                                   data={"snippet": snippet_index, "relative_position": position,
                                         "absolute_position": None, "semantics": "listed sequence adjacency"})
                for key in ("membership_observations", "unresolved_credit_observations"):
                    for track in item.get(key, []):
                        track_node(track)
        propose_source_matches(cat)
    return cat.stats()


def propose_source_matches(cat):
    artists = cat.rows(entities, kind="artist")
    lastfm = {}
    for item in artists:
        if item["namespace"] == "lastfm":
            lastfm.setdefault(item["name"].casefold(), []).append(item)
    for item in artists:
        if item["namespace"] not in {"aoty", "aoty_label", "nts_credit"}:
            continue
        matches = lastfm.get(item["name"].casefold(), [])
        for target in matches:
            ev = cat.observe("identity_candidate", item["id"], {"source": item["id"], "target": target["id"], "method": "casefold label equality"})
            cat.propose(item["id"], target["id"], "identity", ev,
                        "Name-only candidate. Review source catalogs; similar names do not verify identity.")


def import_audio(cat, directory, library=None):
    directory = Path(directory)
    summary = read(directory / "summary.json")
    root = Path(library or summary["library"]).resolve()
    imported = {}
    with cat.transaction():
        for row in jsonl(directory / "files.jsonl"):
            path = (root / row["relative_path"]).resolve()
            if not path.is_relative_to(root):
                raise ValueError("Audio inventory path escapes the library")
            tags = row.get("tags", {})
            title = (tags.get("title") or [Path(row["relative_path"]).stem])[0]
            recording = cat.entity("recording", "local_asset", row["sha256"], title,
                                   {"version_status": "exact local file; canonical recording unresolved", "raw_tags": tags})
            ev = cat.observe("local_inventory", str(directory / "files.jsonl"), row, summary.get("completed_at"))
            cat.add(assets, {"id": row["sha256"], "recording_id": recording, "sha256": row["sha256"],
                             "path": str(path), "data": row})
            for raw_credit in tags.get("artist", []):
                credit = cat.entity("credit", "local_tag", raw_credit, raw_credit)
                cat.relate(recording, credit, "credited_to", ev, data={"role": "raw tag; may be uploader"})
            imported[row["sha256"]] = recording
        review_path = directory / "identity_review.json"
        checked_artists = {}
        checks_path = directory / "artist_identity_checks.json"
        if checks_path.exists():
            for check in read(checks_path):
                if check.get("status") == "returned" and check.get("returned_mbid") == check.get("queried_mbid"):
                    ev = cat.observe("musicbrainz_identity_check",check["url"],check,check.get("checked_at"))
                    mbid = check["returned_mbid"]
                    checked_artists[mbid] = cat.entity("artist","musicbrainz",mbid,check["name"],
                        {"disambiguation":check.get("disambiguation"),"identity_evidence_id":ev,"url":check["url"]})
        if review_path.exists():
            review = read(review_path)
            ev = cat.observe("identity_audit", str(review_path), review)
            corbin = cat.entity("artist", "lastfm", review["pilot_artist"], review["pilot_artist"])
            wrong = review["rejected_join_candidate"]
            mbid = cat.entity("artist", "musicbrainz", wrong["supplied_lastfm_mbid"], "Corbin (Norwegian band)")
            link = cat.propose(corbin, mbid, "identity", ev, wrong["reason"])
            if cat.get(links, link)["status"] == "proposed":
                cat.review(link, "rejected", wrong["reason"], "source audit")
            family = [checked_artists[mbid] for mbid in review.get("related_persona_ids",[]) if mbid in checked_artists]
            if family:
                cat.propose(corbin,family[0],"identity",ev,"Audited artist-family candidate; keep source and persona identities reviewable.")
                for persona in family[1:]:
                    cat.relate(persona,family[0],"persona_related",ev,data={"semantics":"audited related performance identities; distinct source entities"})
            for candidate in review["candidate_files"]:
                if candidate["sha256"] in imported:
                    cat.propose(imported[candidate["sha256"]], corbin, "performer", ev,
                                "Artist-family candidate from metadata. Confirm performer and local version by listening/source review.")
    return cat.stats()


def import_history(cat, directory):
    """Store period counts/exposures separately; a scrobble never becomes a like."""
    directory = Path(directory)
    count = 0
    with cat.transaction():
        for path in sorted(directory.glob("*.json")):
            item = read(path)
            response = item.get("response", {})
            for root, key in (("topartists", "artist"), ("toptracks", "track"), ("topalbums", "album"), ("recenttracks", "track"), ("lovedtracks", "track")):
                for entry in response.get(root, {}).get(key, []):
                    if root == "recenttracks" and entry.get("@attr", {}).get("nowplaying") == "true":
                        continue
                    artist_name = entry["name"] if key == "artist" else entry.get("artist", {}).get("name") or entry.get("artist", {}).get("#text")
                    if not artist_name:
                        continue
                    artist = cat.entity("artist", "lastfm", artist_name, artist_name)
                    cat.observe("listening_history", str(path), {"artist_id": artist, "period": item.get("params", {}).get("period"),
                                "signal": "confirmed_love" if root == "lovedtracks" else "exposure",
                                "entry": entry}, item.get("fetched_at"))
                    count += 1
    return {"observations": count, **cat.stats()}
