import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import audit_pilot as audit


class PilotAuditTests(unittest.TestCase):
    def setUp(self):
        self.artist = {"id": "rap_01", "interest": "rap", "source_name": "Artist"}
        self.evidence = [{"file": "artists_overall.json", "source_name": "Artist", "artist_mbid": "old-id"}]

    def test_unknown_coverage_is_distinct_from_empty_and_malformed_results(self):
        unknown = audit.summarize_artist(self.artist, None, None, self.evidence)
        empty = audit.summarize_artist(self.artist, {"response": {"similarartists": {}}}, None, self.evidence)
        self.assertEqual(unknown["similarity_status"], "request_failed")
        self.assertEqual(empty["similarity_status"], "empty")
        with self.assertRaises(audit.SnapshotError):
            audit.validate_payload("artist.getSimilar", {"unexpected": {}})

    def test_ids_are_preserved_and_singleton_track_shapes_are_counted(self):
        tracks = {"response": {"toptracks": {"track": {
            "name": "Track", "mbid": "recording-id", "artist": {"name": "Artist", "mbid": "other-id"},
        }}}}
        result = audit.summarize_artist(self.artist, None, tracks, self.evidence)
        self.assertEqual(result["top_track_count"], 1)
        self.assertEqual(result["tracks_with_supplied_mbid"], 1)
        self.assertEqual(result["supplied_artist_mbids"], ["old-id", "other-id"])
        self.assertEqual(result["identity_status"], "multiple_source_ids")
        self.assertEqual(result["audio_input_status"], "not_collected")

    def test_edges_preserve_source_rank_and_zero_match_without_preference_labels(self):
        saved = {"fetched_at": "2026-10-15", "response": {"similarartists": {"artist": [
            {"name": "Neighbor", "match": "0", "mbid": ""},
        ]}}}
        edge = audit.similarity_edges(self.artist, saved)[0]
        self.assertEqual(edge["source_match"], "0")
        self.assertEqual(edge["source_rank"], 1)
        self.assertEqual(edge["relation"], "lastfm_artist_similarity")
        self.assertNotIn("liked", edge)

    def test_completed_collection_reuses_cache_and_rejects_changed_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root / "history"
            history.mkdir()
            (history / "artists.json").write_text(json.dumps({"response": {"topartists": {"artist": {"name": "Artist"}}}}))
            output = root / "audit"
            sample = {"artists": [self.artist]}
            with patch.object(audit, "ROOT", root), patch.dict(os.environ, {"LASTFM_API_KEY": "sentinel-key"}):
                with patch.object(audit.time, "sleep"), patch("sys.stdout", io.StringIO()):
                    with patch.object(audit, "fetch", side_effect=[{"similarartists": {"artist": []}}, {"toptracks": {"track": []}}]) as request:
                        self.assertEqual(audit.collect(sample, history, output), 0)
                        self.assertEqual(request.call_count, 2)
                    with patch.object(audit, "fetch", side_effect=AssertionError("Unexpected network request")):
                        self.assertEqual(audit.collect(sample, history, output), 0)
                    raw = output / "raw/rap_01_similar.json"
                    with self.assertRaises(audit.SnapshotError):
                        audit.cached_response(raw, "artist.getSimilar", {"artist": "Different Artist"})
                    for path in output.rglob("*.json"):
                        self.assertNotIn("sentinel-key", path.read_text())

    def test_rate_limit_stops_collection_immediately(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root / "history"
            history.mkdir()
            (history / "artists.json").write_text(json.dumps({"response": {"topartists": {"artist": {"name": "Artist"}}}}))
            with patch.object(audit, "ROOT", root), patch.dict(os.environ, {"LASTFM_API_KEY": "sentinel-key"}):
                with patch.object(audit, "fetch", side_effect=audit.SnapshotError("Last.fm returned HTTP 429.")) as request:
                    with self.assertRaises(audit.SnapshotError):
                        audit.collect({"artists": [self.artist]}, history, root / "audit")
                    self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
