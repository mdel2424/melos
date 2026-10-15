"""Collect a resumable Last.fm coverage audit for a fixed pilot artist sample.

Run from the repository root with python3 -m scripts.audit_pilot. This measures
source coverage; the exported relationships are not listener preference labels.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

from scripts.lastfm_snapshot import ENDPOINT, ROOT, SnapshotError, fetch, load_api_key, save_json


def as_list(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and value:
        return [value]
    return []


def history_evidence(directory):
    evidence = {}
    for file in sorted(directory.glob("*.json")):
        response = json.loads(file.read_text()).get("response", {})
        for section, item in (("topartists", "artist"), ("toptracks", "track"), ("topalbums", "album")):
            for row in as_list(response.get(section, {}).get(item)):
                artist = row if item == "artist" else row.get("artist", {})
                if isinstance(artist, dict) and artist.get("name"):
                    evidence.setdefault(artist["name"].casefold(), []).append({
                        "file": file.name, "source_name": artist["name"],
                        "artist_mbid": artist.get("mbid") or None,
                    })
    return evidence


def cached_response(path, method, params):
    if not path.exists():
        return None
    saved = json.loads(path.read_text())
    if saved.get("method") != method or saved.get("params") != params:
        raise SnapshotError("Cached request parameters differ; use a new output directory.")
    if not isinstance(saved.get("response"), dict):
        raise SnapshotError("Invalid cached response; review the saved file before resuming.")
    validate_payload(method, saved["response"])
    return saved


def validate_payload(method, payload):
    section = {"artist.getSimilar": "similarartists", "artist.getTopTracks": "toptracks"}[method]
    if not isinstance(payload.get(section), dict):
        raise SnapshotError("Last.fm returned an unexpected result shape; coverage is unknown.")


def summarize_artist(artist, similar, top_tracks, evidence):
    neighbors = as_list(similar["response"].get("similarartists", {}).get("artist")) if similar else []
    tracks = as_list(top_tracks["response"].get("toptracks", {}).get("track")) if top_tracks else []
    supplied_ids = {row["artist_mbid"] for row in evidence if row["artist_mbid"]}
    supplied_ids.update(
        track["artist"]["mbid"] for track in tracks
        if isinstance(track.get("artist"), dict) and track["artist"].get("mbid")
    )
    return {
        **artist, "history_evidence": evidence,
        "supplied_artist_mbids": sorted(supplied_ids),
        "identity_status": "multiple_source_ids" if len(supplied_ids) > 1 else "source_ids_unverified" if supplied_ids else "name_only",
        "similarity_status": "nonempty" if neighbors else "empty" if similar else "request_failed",
        "similar_artist_count": len(neighbors),
        "top_tracks_status": "nonempty" if tracks else "empty" if top_tracks else "request_failed",
        "top_track_count": len(tracks),
        "tracks_with_supplied_mbid": sum(bool(track.get("mbid")) for track in tracks),
        "track_candidates": [{"name": track.get("name"), "mbid": track.get("mbid") or None,
                              "source_artist": track.get("artist"), "url": track.get("url")}
                             for track in tracks],
        "audio_input_status": "not_collected",
    }


def similarity_edges(artist, saved):
    if not saved:
        return []
    edges = []
    rows = as_list(saved["response"].get("similarartists", {}).get("artist"))
    for rank, neighbor in enumerate(rows, 1):
        edges.append({
            "relation": "lastfm_artist_similarity", "source_pilot_id": artist["id"],
            "source_name": artist["source_name"], "target_name": neighbor.get("name"),
            "target_mbid": neighbor.get("mbid") or None, "target_url": neighbor.get("url"),
            "source_rank": rank, "source_match": neighbor.get("match"),
            "fetched_at": saved["fetched_at"],
            "semantics": "Source-reported relatedness; not a user preference or influence claim.",
        })
    return edges


def collect(sample, snapshot, output):
    evidence = history_evidence(snapshot)
    artists = sample["artists"]
    ids = [artist["id"] for artist in artists]
    names = [artist["source_name"].casefold() for artist in artists]
    if len(ids) != len(set(ids)) or len(names) != len(set(names)):
        raise SnapshotError("The sample contains duplicate IDs or source names.")
    if any(name not in evidence for name in names):
        raise SnapshotError("A pilot artist has no evidence in the supplied history snapshot.")
    if any(not artist_id.replace("_", "").isalnum() for artist_id in ids):
        raise SnapshotError("Pilot IDs must contain only letters, numbers, or underscores.")
    output.mkdir(parents=True, exist_ok=True)
    sample_file = output / "sample.json"
    if sample_file.exists() and json.loads(sample_file.read_text()) != sample:
        raise SnapshotError("The sample differs from this audit's saved sample; use a new output directory.")
    save_json(sample_file, sample)
    raw = output / "raw"
    raw.mkdir(exist_ok=True)
    key = load_api_key(ROOT / ".env")
    summaries, edges, failures = [], [], []
    consecutive_failures = 0
    requested = False
    for artist in artists:
        responses = {}
        for label, method, extra in (
            ("similar", "artist.getSimilar", {"limit": 50}),
            ("tracks", "artist.getTopTracks", {"limit": 5, "page": 1}),
        ):
            params = {"artist": artist["source_name"], "autocorrect": 0, **extra}
            path = raw / f"{artist['id']}_{label}.json"
            saved = cached_response(path, method, params)
            if saved is None:
                if requested:
                    time.sleep(1)
                requested = True
                try:
                    payload = fetch(key, method, params)
                    validate_payload(method, payload)
                except SnapshotError as error:
                    failures.append({"pilot_id": artist["id"], "method": method, "error": str(error)})
                    save_json(output / "failures.json", failures)
                    consecutive_failures += 1
                    if consecutive_failures >= 3 or any(text in str(error) for text in ("API key", "rate limit", "HTTP 429", "HTTP 401", "HTTP 403")):
                        raise SnapshotError("Collection stopped after source failures; saved responses can be resumed.") from None
                    responses[label] = None
                    continue
                saved = {"source": "Last.fm API", "endpoint": ENDPOINT, "method": method,
                         "params": params, "fetched_at": datetime.now(timezone.utc).isoformat(),
                         "response": payload}
                save_json(path, saved)
                consecutive_failures = 0
            responses[label] = saved
        summaries.append(summarize_artist(artist, responses.get("similar"), responses.get("tracks"), evidence[artist["source_name"].casefold()]))
        edges.extend(similarity_edges(artist, responses.get("similar")))
        save_json(output / "coverage.json", {"complete": False, "artists": summaries})
        print(f"Audited {len(summaries)}/{len(artists)}: {artist['source_name']}", flush=True)
    save_json(output / "coverage.json", {
        "complete": not failures, "snapshot": str(snapshot),
        "summarized_at": datetime.now(timezone.utc).isoformat(), "artists": summaries,
        "limitations": [
            "This is a manually stratified artist sample, not a random catalog sample.",
            "IDs are source-supplied and do not prove that same-name artists are resolved.",
            "Top tracks are entry-track candidates, not personalized recommendations.",
            "Audio has not been collected. Public playability does not establish embedding-input availability.",
            "NTS and AOTY page checks are recorded separately from this Last.fm collection.",
        ],
    })
    save_json(output / "failures.json", failures)
    (output / "similarity_edges.jsonl").write_text("".join(json.dumps(edge, ensure_ascii=False) + "\n" for edge in edges))
    groups = {}
    for interest in sorted({artist["interest"] for artist in artists}):
        group = [row for row in summaries if row["interest"] == interest]
        groups[interest] = {
            "artists": len(group),
            "similarity_nonempty": sum(row["similarity_status"] == "nonempty" for row in group),
            "similarity_empty": sum(row["similarity_status"] == "empty" for row in group),
            "similarity_failed": sum(row["similarity_status"] == "request_failed" for row in group),
            "with_track_candidates": sum(row["top_track_count"] > 0 for row in group),
            "with_supplied_artist_mbid": sum(bool(row["supplied_artist_mbids"]) for row in group),
            "with_multiple_artist_mbids": sum(row["identity_status"] == "multiple_source_ids" for row in group),
            "returned_tracks": sum(row["top_track_count"] for row in group),
            "tracks_with_supplied_mbid": sum(row["tracks_with_supplied_mbid"] for row in group),
            "similarity_edges": sum(row["similar_artist_count"] for row in group),
        }
    save_json(output / "summary.json", {"complete": not failures, "groups": groups,
                                       "failures": len(failures), "relation_count": len(edges)})
    print(json.dumps(groups, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--sample", type=Path, default=ROOT / "config/pilot-artists.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data/pilot/coverage-v1")
    args = parser.parse_args()
    try:
        if not (args.snapshot / "manifest.json").is_file():
            raise SnapshotError("Supply a completed listening-history snapshot directory.")
        return collect(json.loads(args.sample.read_text()), args.snapshot, args.output)
    except SnapshotError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
