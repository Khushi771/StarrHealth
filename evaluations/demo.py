"""Send the first synthetic packet to the local worker and check its result."""

import json
import time
import zipfile

import httpx

from evaluations.dataset import FIELDS, PACK
from evaluations.gemini_score import matches


def main():
    with zipfile.ZipFile(PACK) as archive:
        row = json.loads(archive.read("claims_index.json"))[0]
        key = row["claim_id"]
        files = [("files", (name, archive.read(f"claims/{key}/{name}"))) for name in row["files"]]
        gold = next(g for g in json.loads(archive.read("gold_set_20.json")) if g["claim_id"] == key)
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=30) as client:
        data = {"claim_id": f"{key}-v2", "policy_number": row["policy_number"]}
        url = (
            client.post("/api/claims/upload", data=data, files=files)
            .raise_for_status()
            .json()["status_url"]
        )
        print(url, flush=True)
        for _ in range(120):
            job = client.get(url).raise_for_status().json()
            if job["status"] == "failed":
                raise SystemExit(job["error"])
            if job["status"] == "ready":
                result = job["result"]
                fields = result["extraction"]
                if result["policy"]["policy_number"] != row["policy_number"]:
                    raise ValueError("Unexpected policy")
                print("Pages", len(job["pages"]), "attempts", job["attempts"])
                print("Document types", [p["document_type"] for p in fields["pages"]])
                print("Gold matches", sum(matches(f, fields[f], gold[f]) for f in FIELDS))
                print(
                    "Lines",
                    len(fields["lines"]),
                    "total",
                    result["line_total"],
                    "flags",
                    result["fraud_flags"],
                )
                return
            time.sleep(2)
        raise TimeoutError("Check the status URL for progress")


if __name__ == "__main__":
    main()
