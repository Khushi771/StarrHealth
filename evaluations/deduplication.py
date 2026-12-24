"""Exercise production rendering and matching on the entire synthetic pack offline."""

import json
from zipfile import ZipFile

from backend.app.services.deduplication import identify_pages
from backend.app.services.documents import prepare
from evaluations.dataset import PACK


def main():
    total = unique = affected = 0
    with ZipFile(PACK) as archive:
        claims = json.loads(archive.read("claims_index.json"))
        for row in claims:
            key = row["claim_id"]
            files = [(name, archive.read(f"claims/{key}/{name}")) for name in row["files"]]
            pages, _ = prepare(files)
            mapping = identify_pages(pages)
            total += len(pages)
            unique += len(mapping.originals)
            if mapping.duplicates:
                affected += 1
                print(key, mapping.summary()["duplicates"], flush=True)
    print(
        f"{len(claims)} claims, {affected} affected, {total} pages, {unique} unique, {total - unique} repeated"
    )


if __name__ == "__main__":
    main()
