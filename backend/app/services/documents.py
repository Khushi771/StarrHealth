"""Prepare ordered images and retain their original file and page references."""

import io

import pymupdf
from PIL import Image, ImageOps

MAX_BYTES = 12 * 1024 * 1024
MAX_PAGES = 40
MAX_PIXELS = 12_000_000
DPI = 180


def render(raw):
    if raw.startswith(b"%PDF-"):
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or not 1 <= len(doc) <= MAX_PAGES:
                raise ValueError
            for page in doc:
                if page.rect.width * page.rect.height * (DPI / 72) ** 2 > MAX_PIXELS:
                    raise ValueError
                yield page.get_pixmap(dpi=DPI).tobytes("png")
    else:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG"]) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError
            buffer = io.BytesIO()
            ImageOps.exif_transpose(image).save(buffer, format="PNG")
            yield buffer.getvalue()


def prepare(files):
    pages, sources = [], []
    size = 0
    try:
        for index, (name, raw) in enumerate(files, 1):
            for number, image in enumerate(render(raw), 1):
                size += len(image)
                if size > MAX_BYTES or len(pages) >= MAX_PAGES:
                    raise OverflowError
                pages.append(image)
                sources.append(dict(file=name, file_index=index, page=number))
    except (RuntimeError, OSError, Image.DecompressionBombError, pymupdf.FileDataError) as exc:
        raise ValueError from exc
    return pages, sources
