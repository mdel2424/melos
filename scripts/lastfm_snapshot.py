#!/usr/bin/env python3
"""Save a bounded, read-only Last.fm snapshot for the discovery pilot.

Uses only Python's standard library. This captures ranking summaries and one
page of recent/loved tracks; it is deliberately not a full history import.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://ws.audioscrobbler.com/2.0/"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class SnapshotError(Exception):
    """An error whose message can be displayed without exposing credentials."""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def load_api_key(env_file):
    key = os.environ.get("LASTFM_API_KEY", "").strip()
    if key:
        return key
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            match = re.match(r"\s*(?:export\s+)?LASTFM_API_KEY\s*=\s*(.*)", line)
            if match:
                try:
                    values = shlex.split(match[1], comments=True)
                except ValueError:
                    raise SnapshotError("Invalid quoting for LASTFM_API_KEY in .env.") from None
                if len(values) == 1 and values[0].strip():
                    return values[0].strip()
    raise SnapshotError("Set LASTFM_API_KEY in the environment or the repository's .env.")


def fetch_once(api_key, method, params):
    query = urlencode({**params, "method": method, "api_key": api_key, "format": "json"})
    request = Request(ENDPOINT + "?" + query, headers={
        "User-Agent": "MelosPilotAudit/0.1 (personal music-discovery prototype)",
        "Accept": "application/json",
    })
    try:
        with urlopen(request, timeout=30) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        raise SnapshotError(f"Last.fm returned HTTP {error.code}.", retryable=500 <= error.code < 600) from None
    except (URLError, TimeoutError, OSError):
        # Exception strings can contain the request URL, including the API key.
        raise SnapshotError("Could not reach Last.fm. Check network access and retry.", retryable=True) from None
    if len(body) > MAX_RESPONSE_BYTES:
        raise SnapshotError("Last.fm response exceeded the per-request size limit.")
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise SnapshotError("Last.fm returned an invalid JSON response.") from None
    if not isinstance(payload, dict):
        raise SnapshotError("Last.fm returned an unexpected response shape.")
    if "error" in payload:
        labels = {6: "invalid parameters or user", 8: "operation failed", 10: "invalid API key",
                  11: "service offline", 16: "temporary error", 26: "suspended API key", 29: "rate limit exceeded"}
        code = payload["error"]
        label = labels.get(code, "API request failed") if isinstance(code, int) else "API request failed"
        raise SnapshotError(f"Last.fm API error: {label}.", retryable=isinstance(code, int) and code in (8, 11, 16))
    return payload


def fetch(api_key, method, params):
    for attempt in range(3):
        try:
            return fetch_once(api_key, method, params)
        except SnapshotError as error:
            if not error.retryable or attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))


def requests_for(user, limit, cutoff):
    yield "profile", "user.getInfo", {"user": user}
    for period in ("overall", "6month", "1month"):
        params = {"user": user, "period": period, "limit": limit, "page": 1}
        yield f"artists_{period}", "user.getTopArtists", params
        yield f"tracks_{period}", "user.getTopTracks", params
    yield "albums_6month", "user.getTopAlbums", {
        "user": user, "period": "6month", "limit": limit, "page": 1,
    }
    yield "loved_tracks", "user.getLovedTracks", {"user": user, "limit": limit, "page": 1}
    yield "recent_tracks", "user.getRecentTracks", {
        "user": user, "limit": limit, "page": 1, "to": cutoff, "extended": 1,
    }


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True, help="Last.fm username, not a profile URL")
    parser.add_argument("--limit", type=int, default=100, help="Rows per list (1–200; default 100)")
    parser.add_argument("--resume", type=Path, help="Resume an existing snapshot directory with the same user and limit")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.user):
        parser.error("Supply a username containing letters, numbers, underscores or hyphens.")
    if not 1 <= args.limit <= 200:
        parser.error("--limit must be between 1 and 200.")
    try:
        key = load_api_key(ROOT / ".env")
        user_directory = ROOT / "data" / "lastfm" / args.user
        if args.resume:
            destination = args.resume.resolve()
            if destination.parent != user_directory.resolve() or not destination.is_dir():
                raise SnapshotError("Resume directory must be an existing snapshot for this user.")
            try:
                started = datetime.strptime(destination.name, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
            except ValueError:
                raise SnapshotError("Resume directory has an invalid snapshot timestamp.") from None
        else:
            started = datetime.now(timezone.utc)
            destination = user_directory / started.strftime("%Y%m%dT%H%M%S%fZ")
            destination.mkdir(parents=True, exist_ok=False)
        completed = []
        for label, method, params in requests_for(args.user, args.limit, int(started.timestamp())):
            path = destination / f"{label}.json"
            if path.exists():
                try:
                    saved = json.loads(path.read_text())
                except (ValueError, UnicodeDecodeError):
                    raise SnapshotError(f"Cannot reuse invalid snapshot file: {label}.") from None
                if not isinstance(saved, dict) or saved.get("method") != method or saved.get("params") != params or not isinstance(saved.get("response"), dict):
                    raise SnapshotError(f"Existing snapshot parameters do not match for {label}.")
                completed.append(label)
                print(f"Reused {label}", flush=True)
                continue
            if completed:
                time.sleep(1)
            payload = fetch(key, method, params)
            fetched_at = datetime.now(timezone.utc).isoformat()
            save_json(path, {
                "source": "Last.fm API", "endpoint": ENDPOINT, "method": method,
                "params": params, "fetched_at": fetched_at, "response": payload,
            })
            completed.append(label)
            print(f"Saved {label}", flush=True)
        save_json(destination / "manifest.json", {
            "user": args.user, "started_at": started.isoformat(),
            "completed_at": datetime.now(timezone.utc).isoformat(), "files": completed,
            "scope": "Ranking summaries and first-page samples; not a full history import.",
            "recent_tracks_cutoff_unix": int(started.timestamp()),
            "interpretation": [
                "Scrobbles record listening/exposure, not confirmed likes or dislikes.",
                "Last.fm loved tracks are separate from Spotify liked tracks.",
                "Currently-playing entries are raw observations, not completed scrobbles.",
                "Names and supplied MBIDs are unresolved source identities.",
            ],
        })
        print(f"Snapshot: {destination}")
    except SnapshotError as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
