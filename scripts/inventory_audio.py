"""Read local audio metadata and optionally decode every audio frame.

Source files are only read. Raw artist tags remain source credits; uploader
names and title/filename mentions are not automatically resolved to performers.
"""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from scripts.lastfm_snapshot import ROOT, save_json


AUDIO_SUFFIXES = {".mp3", ".flac", ".wav", ".m4a", ".ogg", ".opus", ".aif", ".aiff", ".aac"}


def normalized_name(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def pilot_hints(tags, relative_path, artists):
    credits = {normalized_name(value) for value in tags.get("artist", [])}
    text = " ".join([relative_path, *tags.get("title", [])]).casefold()
    exact, mentions = [], []
    for artist in artists:
        name = artist["source_name"]
        if normalized_name(name) in credits:
            exact.append(name)
        if re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", text):
            mentions.append(name)
    return {"tag_name_candidates": exact, "title_or_filename_mentions": mentions,
            "identity_status": "unresolved", "semantics": "Candidate matches only; uploader, performer, and version are not inferred."}


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def provenance_links(raw_tags):
    links = {}
    for frame in (raw_tags or {}).values():
        values = []
        if frame.FrameID == "TXXX" and getattr(frame, "desc", "").casefold() in {"purl", "source", "sourceurl", "source_url"}:
            values = frame.text
        elif frame.FrameID in {"WXXX", "WOAS", "WOAR"}:
            values = [frame.url]
        for value in values:
            try:
                parts = urlsplit(str(value))
                if parts.scheme not in {"http", "https"} or not parts.hostname:
                    continue
                # Keep a source reference without copying access tokens or credentials.
                url = urlunsplit((parts.scheme, parts.hostname, parts.path, "", ""))
                links[url] = {"url_without_parameters": url, "host": parts.hostname,
                              "source_tag": frame.FrameID + ":" + getattr(frame, "desc", ""),
                              "parameters_removed": bool(parts.query or parts.fragment or parts.username or parts.password),
                              "identity_status": "source_reference_unverified"}
            except ValueError:
                continue
    return list(links.values())


def decode_check(path):
    import av

    frames, duration = 0, 0.0
    rates, layouts = set(), set()
    try:
        with av.open(str(path), mode="r") as container:
            if not container.streams.audio:
                return {"status": "no_audio_stream"}
            for frame in container.decode(audio=0):
                if not frame.sample_rate:
                    return {"status": "invalid_sample_rate"}
                frames += 1
                duration += frame.samples / frame.sample_rate
                rates.add(frame.sample_rate)
                layouts.add(frame.layout.name)
        return {"status": "completed" if frames else "no_frames", "frames": frames,
                "duration_seconds": duration, "sample_rates": sorted(rates), "layouts": sorted(layouts),
                "scope": "All frames from the first audio stream; not a perceptual quality assessment."}
    except Exception as error:
        return {"status": "failed", "error_type": type(error).__name__, "frames_before_error": frames}


def inspect_file(path, library, artists, decode):
    import mutagen

    relative = str(path.relative_to(library))
    result = {"relative_path": relative, "folder": str(path.relative_to(library).parent), "suffix": path.suffix.lower()}
    try:
        before = path.stat()
        result.update({"bytes": before.st_size, "sha256": file_hash(path)})
        audio = mutagen.File(path, easy=True)
        if audio is None:
            result["metadata_status"] = "unrecognized_format"
        else:
            tags = {str(key): [str(value) for value in values] for key, values in (audio.tags or {}).items()}
            raw_audio = mutagen.File(path)
            result.update({"metadata_status": "read", "tags": tags,
                           "duration_seconds": getattr(audio.info, "length", None),
                           "sample_rate": getattr(audio.info, "sample_rate", None),
                           "channels": getattr(audio.info, "channels", None),
                           "bitrate": getattr(audio.info, "bitrate", None),
                           "source_links": provenance_links(raw_audio.tags if raw_audio else None),
                           "pilot_hints": pilot_hints(tags, relative, artists)})
        result["decode"] = decode_check(path) if decode else {"status": "not_run"}
        after = path.stat()
        result["source_unchanged"] = before.st_mtime_ns == after.st_mtime_ns and before.st_size == after.st_size and result["sha256"] == file_hash(path)
    except Exception as error:
        result.update({"inspection_status": "failed", "error_type": type(error).__name__})
    return result


def validate_output(library, output):
    if output.resolve().is_relative_to(library.resolve()):
        raise ValueError("Save the inventory outside the source audio library.")


def summarize(records):
    folders, artist_tags, rates, bitrates, candidates, mentions = (Counter() for _ in range(6))
    hashes = defaultdict(list)
    source_hosts = Counter()
    for row in records:
        folders[row["folder"]] += 1
        artist_tags.update(row.get("tags", {}).get("artist", []))
        rates[str(row.get("sample_rate"))] += 1
        bitrates[str(row.get("bitrate"))] += 1
        candidates.update(row.get("pilot_hints", {}).get("tag_name_candidates", []))
        mentions.update(row.get("pilot_hints", {}).get("title_or_filename_mentions", []))
        source_hosts.update({link["host"] for link in row.get("source_links", [])})
        if row.get("sha256"):
            hashes[row["sha256"]].append(row["relative_path"])
    return {
        "files": len(records), "bytes": sum(row.get("bytes", 0) for row in records),
        "metadata_read": sum(row.get("metadata_status") == "read" for row in records),
        "decoded_completed": sum(row.get("decode", {}).get("status") == "completed" for row in records),
        "decoded_duration_seconds": sum(row.get("decode", {}).get("duration_seconds", 0) for row in records),
        "source_unchanged": all(row.get("source_unchanged", False) for row in records),
        "folders": dict(folders), "artist_tag_counts": dict(artist_tags.most_common()),
        "sample_rates": dict(rates), "bitrates": dict(bitrates),
        "pilot_tag_name_candidates": dict(candidates), "pilot_title_or_filename_mentions": dict(mentions),
        "files_with_source_links": sum(bool(row.get("source_links")) for row in records),
        "source_link_hosts_by_file": dict(source_hosts),
        "byte_identical_groups": [paths for paths in hashes.values() if len(paths) > 1],
        "limitations": [
            "Exact artist-tag matches and filename mentions are candidates, not verified performer identities.",
            "Byte-identical deduplication does not identify the same recording in different encodings or versions.",
            "Successful decoding does not establish perceptual quality or suitability as a preference-training example.",
            "This inventory does not establish the provenance or input-use arrangements for each recording.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path)
    parser.add_argument("--decode", action="store_true", help="Decode every frame to check actual readability")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, help="New output directory outside the library; defaults to ignored local data")
    args = parser.parse_args()
    library = args.library.resolve()
    if not library.is_dir():
        parser.error("The library folder does not exist or is not readable.")
    if not 1 <= args.workers <= 8:
        parser.error("--workers must be between 1 and 8.")
    started = datetime.now(timezone.utc)
    output = args.output or ROOT / "data/audio" / started.strftime("%Y%m%dT%H%M%S%fZ")
    try:
        validate_output(library, output)
        versions = {name: importlib.metadata.version(name) for name in ("mutagen", "av")}
    except (ValueError, importlib.metadata.PackageNotFoundError) as error:
        print(f"{error}\nInstall requirements-audio.txt in the local environment before running this tool.", file=sys.stderr)
        return 1
    artists = json.loads((ROOT / "config/pilot-artists.json").read_text())["artists"]
    paths = []
    for directory, dirs, files in os.walk(library, followlinks=False):
        dirs.sort()
        for name in sorted(files):
            path = Path(directory) / name
            if path.suffix.lower() in AUDIO_SUFFIXES and not path.is_symlink():
                paths.append(path)
    output.mkdir(parents=True, exist_ok=False)
    records = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        with (output / "files.jsonl").open("w") as stream:
            for row in pool.map(lambda path: inspect_file(path, library, artists, args.decode), paths):
                records.append(row)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"Inspected {len(records)}/{len(paths)}: {row['relative_path']}", flush=True)
    summary = {"library": str(library), "started_at": started.isoformat(),
               "completed_at": datetime.now(timezone.utc).isoformat(), "tools": versions,
               "decode_requested": args.decode, **summarize(records)}
    save_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Inventory: {output}")
    return 0 if summary["source_unchanged"] and summary["metadata_read"] == len(paths) and (not args.decode or summary["decoded_completed"] == len(paths)) else 1


if __name__ == "__main__":
    sys.exit(main())
