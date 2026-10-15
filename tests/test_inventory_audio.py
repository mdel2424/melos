from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest

from scripts.inventory_audio import pilot_hints, provenance_links, summarize, validate_output


class AudioInventoryTests(unittest.TestCase):
    def test_uploader_and_filename_mentions_do_not_become_performer_matches(self):
        artists = [{"source_name": "Summrs"}, {"source_name": "Corbin"}]
        hints = pilot_hints({"artist": ["Archive uploader"], "title": ["Summrs - Song"]}, "Archive uploader - Summrs - Song.mp3", artists)
        self.assertEqual(hints["tag_name_candidates"], [])
        self.assertEqual(hints["title_or_filename_mentions"], ["Summrs"])
        self.assertEqual(hints["identity_status"], "unresolved")
        hints = pilot_hints({"artist": ["corbin smidzik"]}, "Spook/Track.mp3", artists)
        self.assertEqual(hints["tag_name_candidates"], [])

    def test_output_cannot_be_written_inside_source_library(self):
        with tempfile.TemporaryDirectory() as directory:
            library = Path(directory) / "library"
            library.mkdir()
            with self.assertRaises(ValueError):
                validate_output(library, library / "inventory")
            validate_output(library, Path(directory) / "reports")

    def test_provenance_links_exclude_query_tokens_and_credentials(self):
        frame = SimpleNamespace(FrameID="TXXX", desc="purl", text=["https://name:password@soundcloud.com/u/track?secret_token=private#fragment"])
        links = provenance_links({"purl": frame})
        self.assertEqual(links[0]["url_without_parameters"], "https://soundcloud.com/u/track")
        self.assertTrue(links[0]["parameters_removed"])
        for secret in ("password", "secret_token", "private", "fragment"):
            self.assertNotIn(secret, json.dumps(links))

    def test_unrun_or_failed_decodes_are_not_counted_as_completed(self):
        records = [
            {"folder": ".", "metadata_status": "read", "decode": {"status": "not_run"}, "source_unchanged": True},
            {"folder": ".", "metadata_status": "read", "decode": {"status": "failed"}, "source_unchanged": True},
            {"folder": ".", "metadata_status": "read", "decode": {"status": "completed", "duration_seconds": 10}, "source_unchanged": True},
        ]
        result = summarize(records)
        self.assertEqual(result["files"], 3)
        self.assertEqual(result["decoded_completed"], 1)
        self.assertEqual(result["decoded_duration_seconds"], 10)


if __name__ == "__main__":
    unittest.main()
