import unittest
from io import BytesIO
from zipfile import ZipFile

from PIL import Image

from evaluations.explore import inspect_claims, validate


class ExplorationTests(unittest.TestCase):
    index = [{"claim_id": "A", "files": ["one.png"]}]

    def test_missing_or_extra_file(self):
        for names in ([], ["claims/A/one.png", "claims/A/two.png"]):
            with self.assertRaises(ValueError):
                validate(self.index, [], names)

    def test_unknown_gold_claim(self):
        with self.assertRaises(ValueError):
            validate(self.index, [{"claim_id": "B"}], ["claims/A/one.png"])

    def test_same_pixels_different_encodings(self):
        with ZipFile(BytesIO(), "w") as archive:
            for name, level in [("A/1", 0), ("A/2", 9), ("B/1", 9)]:
                content = BytesIO()
                Image.new("RGB", (32, 32)).save(content, "PNG", compress_level=level)
                archive.writestr(f"claims/{name}.png", content.getvalue())
            stats = inspect_claims(archive, archive.namelist())
        self.assertEqual(stats["repeated_files"], 1)
        self.assertEqual(stats["within"], 1)
        self.assertEqual(stats["across"], 1)
