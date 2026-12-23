"""Publish benchmark outputs only after a complete write."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TextIO


@contextmanager
def atomic_output(path: Path) -> Iterator[TextIO]:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            yield stream
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def save_json(path: Path, record: dict) -> None:
    with atomic_output(path) as stream:
        json.dump(record, stream)
