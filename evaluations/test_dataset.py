import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from evaluations.cache import atomic_output
from evaluations.dataset import cohort


class DatasetTests(unittest.TestCase):
    def test_interruption_preserves_previous_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "scores.jsonl"
            path.write_text("original")
            with self.assertRaises(InterruptedError), atomic_output(path) as output:
                output.write("partial")
                raise InterruptedError
            self.assertEqual(path.read_text(), "original")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_duplicate_gold_id(self):
        with ZipFile(BytesIO(), "w") as archive:
            archive.writestr("gold_set_20.json", json.dumps([{"claim_id": "A"}] * 20))
            archive.writestr("claims_index.json", "[]")
            with self.assertRaisesRegex(ValueError, "duplicate gold"):
                cohort(archive)
