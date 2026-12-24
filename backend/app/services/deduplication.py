"""Exact rendered-page matching within a single claim. All page numbers are one-based."""

import hashlib
import io
from dataclasses import dataclass

from PIL import Image


def pixel_digest(png: bytes) -> bytes:
    """Ignore PNG metadata and compression while preserving geometry and transparency."""
    with Image.open(io.BytesIO(png)) as image:
        mode = "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
        digest = hashlib.sha256(f"{image.width}:{image.height}:{mode}:".encode())
        digest.update(image.convert(mode).tobytes())
        return digest.digest()


@dataclass
class PageMap:
    # For [A, A, B], Gemini sees [A, B] at original positions [1, 3].
    originals: list[int]
    duplicates: dict[int, int]

    def summary(self) -> dict:
        return {
            "input_pages": len(self.originals) + len(self.duplicates),
            "unique_pages": len(self.originals),
            "duplicates": [
                {"page": p, "duplicate_of": first} for p, first in self.duplicates.items()
            ],
        }


def identify_pages(pages: list[bytes]) -> PageMap:
    first_seen = {}
    originals = []
    duplicates = {}
    for number, png in enumerate(pages, 1):
        digest = pixel_digest(png)
        if digest in first_seen:
            duplicates[number] = first_seen[digest]
        else:
            first_seen[digest] = number
            originals.append(number)
    return PageMap(originals, duplicates)
