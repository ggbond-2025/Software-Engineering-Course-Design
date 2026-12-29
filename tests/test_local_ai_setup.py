"""Offline checks for the GitHub Releases model installer."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import setup_local_ai as setup


def digest(data):
    return hashlib.sha256(data).hexdigest()


class LocalModelInstall(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = root / "qwen3-4b-instruct.gguf"
        self.parts = {"test.001": b"first", "test.002": b"second", "test.003": b"last"}
        manifest = json.dumps({"parts": [
            dict(name=name, size=len(data), sha256=digest(data)) for name, data in self.parts.items()
        ]}).encode()
        self.assets = {**self.parts, "model-parts.json": manifest}
        self.original = b"".join(self.parts.values())
        self.enterContext(patch.multiple(setup, ROOT=root, MODEL_HASH=digest(self.original),
                                         MANIFEST_HASH=digest(manifest)))

        def fetch(url, target, *options):
            self.assertEqual(url, f"{setup.RELEASE}/{target.name}")
            target.write_bytes(self.assets[target.name])

        self.fetch = self.enterContext(patch.object(setup, "fetch", side_effect=fetch))

    def test_resume_and_skip_valid_install(self):
        self.target.with_name("test.001").write_bytes(self.parts["test.001"])
        self.target.with_name("test.002").write_bytes(b"broken")
        setup.model()
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertFalse(any(self.target.parent.glob("test.*")))
        setup.model()
        self.assertEqual(self.fetch.call_count, 3)

    def test_reject_unverified_assets_and_recover(self):
        for name in ("model-parts.json", "test.002"):
            with patch.dict(self.assets, {name: b"invalid"}), self.assertRaises(RuntimeError):
                setup.model()
            self.assertFalse(self.target.exists())
        setup.model()
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_never_replace_existing_file_on_bad_combined_hash(self):
        self.target.write_bytes(b"previous")
        with patch.object(setup, "MODEL_HASH", digest(b"other")), self.assertRaises(RuntimeError):
            setup.model()
        self.assertEqual(self.target.read_bytes(), b"previous")
