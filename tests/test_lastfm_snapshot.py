import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from scripts import lastfm_snapshot as snapshot


class SnapshotTests(unittest.TestCase):
    def test_dotenv_quotes_comments_and_environment_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text('IGNORED=value\nexport LASTFM_API_KEY="file-key" # comment\n')
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(snapshot.load_api_key(env_file), "file-key")
            with patch.dict(os.environ, {"LASTFM_API_KEY": "process-key"}, clear=True):
                self.assertEqual(snapshot.load_api_key(env_file), "process-key")

    def test_transport_and_api_errors_do_not_expose_credentials(self):
        secret = "private-key-sentinel"
        errors = [
            HTTPError("https://example.invalid/?api_key=" + secret, 401, secret, {}, None),
            URLError("request failed: api_key=" + secret),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__), patch.object(snapshot, "urlopen", side_effect=error):
                with self.assertRaises(snapshot.SnapshotError) as caught:
                    snapshot.fetch_once(secret, "user.getInfo", {"user": "example"})
                self.assertNotIn(secret, str(caught.exception))
        response = io.BytesIO(json.dumps({"error": 10, "message": secret}).encode())
        with patch.object(snapshot, "urlopen", return_value=response):
            with self.assertRaises(snapshot.SnapshotError) as caught:
                snapshot.fetch(secret, "user.getInfo", {"user": "example"})
            self.assertNotIn(secret, str(caught.exception))
            self.assertIn("invalid API key", str(caught.exception))

    def test_transient_failures_retry_but_rate_limits_stop(self):
        transient = snapshot.SnapshotError("service unavailable", retryable=True)
        with patch.object(snapshot, "fetch_once", side_effect=[transient, {"user": {}}]) as request:
            with patch.object(snapshot.time, "sleep"):
                self.assertEqual(snapshot.fetch("key", "user.getInfo", {}), {"user": {}})
                self.assertEqual(request.call_count, 2)
        with patch.object(snapshot, "fetch_once", side_effect=transient) as request:
            with patch.object(snapshot.time, "sleep"):
                with self.assertRaises(snapshot.SnapshotError):
                    snapshot.fetch("key", "user.getInfo", {})
                self.assertEqual(request.call_count, 3)
        limited = snapshot.SnapshotError("rate limit exceeded")
        with patch.object(snapshot, "fetch_once", side_effect=limited) as request:
            with self.assertRaises(snapshot.SnapshotError):
                snapshot.fetch("key", "user.getInfo", {})
            self.assertEqual(request.call_count, 1)

    def test_interrupted_snapshot_resumes_without_refetching_saved_responses(self):
        secret = "private-key-sentinel"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(snapshot, "ROOT", root), patch.dict(os.environ, {"LASTFM_API_KEY": secret}):
                with patch.object(snapshot.time, "sleep"), patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()):
                    with patch("sys.argv", ["snapshot", "--user", "example"]):
                        with patch.object(snapshot, "fetch", side_effect=[{"user": {}}, {"topartists": {}}, snapshot.SnapshotError("unavailable")]):
                            self.assertEqual(snapshot.main(), 1)
                    destination = next((root / "data" / "lastfm" / "example").iterdir())
                    self.assertFalse((destination / "manifest.json").exists())
                    original = (destination / "profile.json").read_text()
                    with patch("sys.argv", ["snapshot", "--user", "example", "--resume", str(destination)]):
                        with patch.object(snapshot, "fetch", return_value={}) as request:
                            self.assertEqual(snapshot.main(), 0)
                            self.assertEqual(request.call_count, 8)
                    self.assertEqual((destination / "profile.json").read_text(), original)
                    self.assertEqual(len(json.loads((destination / "manifest.json").read_text())["files"]), 10)
                    for path in destination.glob("*.json"):
                        self.assertNotIn(secret, path.read_text())


if __name__ == "__main__":
    unittest.main()
