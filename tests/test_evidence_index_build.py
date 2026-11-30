import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from pptx import Presentation
from scripts.build_evidence_index import build_index, local_inputs, public_inputs


class IncrementalIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = self.root / "local.json"
        self.out = self.root / "active.json"
        self.cache = self.root / "cache.sqlite"
        self.rows = []
        for key in ("one", "two"):
            deck = Presentation()
            deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = key
            deck.save(self.root / (key + ".pptx"))
            self.rows.append({"source_id": key, "file": key + ".pptx", "language": "en"})
        self.write()

    def write(self):
        self.manifest.write_text(json.dumps(self.rows), encoding="utf-8")

    def run_build(self, **options):
        return build_index(local_inputs(self.manifest, self.root), self.out, self.cache, **options)

    def test_resumable_build_and_removed_sources(self):
        result = self.run_build(max_new_sources=1)
        self.assertFalse(result["published"])
        self.assertFalse(self.out.exists())
        result = self.run_build(max_new_sources=1)
        self.assertTrue(result["published"])
        self.assertEqual((result["reused"], result["parsed"], result["pages"]), (1, 1, 2))
        previous = self.out.read_bytes()
        self.assertEqual(self.run_build()["reused"], 2)
        self.assertEqual(self.out.read_bytes(), previous)
        self.rows.pop()
        self.write()
        self.assertEqual(self.run_build()["pages"], 1)
        self.assertEqual([p["source_id"] for p in json.loads(self.out.read_bytes())["pages"]], ["one"])

    def test_stale_original_cannot_replace_last_good_index(self):
        self.run_build()
        before = self.out.read_bytes()
        self.rows[0]["sha256"] = "0" * 64
        self.write()
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_build()
        self.assertEqual(self.out.read_bytes(), before)

    def test_metadata_invalidates_cache_and_unsafe_path_or_duplicate_is_rejected(self):
        self.run_build()
        self.rows[0]["language"] = "fr"
        self.write()
        self.assertEqual(self.run_build()["parsed"], 1)
        self.rows[0]["file"] = "../outside.pptx"
        self.write()
        with self.assertRaises(ValueError):
            local_inputs(self.manifest, self.root)
        self.rows[0] = self.rows[1]
        self.write()
        with self.assertRaises(ValueError):
            local_inputs(self.manifest, self.root)

    def test_public_selection_binds_pinned_edition(self):
        checksum = hashlib.sha256((self.root / "one.pptx").read_bytes()).hexdigest()
        csv_path = self.root / "verified.csv"
        csv_path.write_text("id,title,source_page,download_url,sha256,language,slide_count\n"
                            f"one,Example,https://example.org/s,https://example.org/d,{checksum},en,1\n")
        selected = {"one": {"sha256": checksum, "pages": [1]}}
        result = build_index(public_inputs(csv_path, self.root, selected), self.out, self.cache)
        self.assertEqual(result["pages"], 1)
        p = json.loads(self.out.read_bytes())["pages"][0]
        self.assertEqual(p["source_uri"], "https://example.org/s")
        self.assertNotIn(str(self.root), self.out.read_text(encoding="utf-8"))
        selected["one"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            public_inputs(csv_path, self.root, selected)

    def test_invalid_publication_date_cannot_replace_active_manifest(self):
        self.run_build()
        before = self.out.read_bytes()
        self.rows[0]["issued"] = "2025-02-31"
        self.write()
        with self.assertRaisesRegex(ValueError, "calendar date"):
            self.run_build()
        self.assertEqual(self.out.read_bytes(), before)
