"""Install only the three reviewed policy wordings from the synthetic pack."""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from backend.app.core.policy_rules import PLANS
from evaluations.dataset import PACK

if __name__ == "__main__":
    directory = Path("data/policies")
    directory.mkdir(parents=True, exist_ok=True)
    with ZipFile(PACK) as archive:
        for name, plan in PLANS.items():
            filename = f"{name.lower()}_policy_wording.pdf"
            raw = archive.read(f"policies/{filename}")
            if sha256(raw).hexdigest() != plan.sha256:
                raise ValueError(f"Unreviewed wording for {name}")
            (directory / filename).write_bytes(raw)
            print(name, plan.sha256[:12])
