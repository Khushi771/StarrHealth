"""Score the offline rules replay, retaining queries in the amount denominator."""

import json
from zipfile import ZipFile

from evaluations.cache import save_json
from evaluations.dataset import DATA, PACK
from evaluations.metrics import evaluate


def main():
    folder = DATA / "evaluations"
    predictions = json.loads((folder / "rules.json").read_text())
    with ZipFile(PACK) as archive:
        gold = json.loads(archive.read("gold_set_20.json"))
    scores = evaluate(gold, predictions, adjudicated=True)
    report = dict(scores["adjudication"])
    report["cases"] = [
        {k: case[k] for k in ("claim_id", "decision_correct", "absolute_error_inr")}
        for case in scores["cases"]
    ]
    save_json(folder / "rules-score.json", report)
    print(json.dumps(scores["adjudication"], indent=2))


if __name__ == "__main__":
    main()
