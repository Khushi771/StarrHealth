import asyncio
import io
import unittest

from PIL import Image

from app.db import claims
from app.services.fraud import fingerprints, match_reason
from tests.database import DatabaseTest

PAGE = dict(
    document_type="bill",
    page_number=1,
    hospital_name="City Hospital",
    bill_number="INV-100",
    discharge_date="2026-05-01",
    total_billed="500.00",
)


def png():
    data = io.BytesIO()
    Image.new("RGB", (30, 30), "white").save(data, "PNG")
    return data.getvalue()


class FraudTests(unittest.TestCase):
    def test_only_original_bills(self):
        for page in (dict(PAGE, document_type="id"), dict(PAGE, duplicate_of=1)):
            self.assertFalse(fingerprints([page], []))

    def test_normalized_identity(self):
        def keys(**changes):
            return set(fingerprints([dict(PAGE, **changes)], [png()]))

        self.assertEqual(keys(), keys(hospital_name="CITY Hospital.", bill_number="inv 100"))
        self.assertEqual(len(keys() & keys(bill_number="INV-101")), 1)
        self.assertEqual(len(keys(hospital_name=None)), 1)

    def test_corroboration(self):
        bill = next(iter(fingerprints([PAGE], [png()]).values()))
        previous = dict(stay_end=bill.date, amount=500, visual="255")
        self.assertEqual(match_reason("hospital_bill", bill, previous), "hospital_bill_date_amount")
        previous["amount"] = 400
        self.assertIsNone(match_reason("hospital_bill", bill, previous))
        previous["visual"] = "1"
        self.assertEqual(
            match_reason("hospital_bill", bill, previous), "hospital_bill_similar_image"
        )
        previous["stay_end"] = "2025-05-01"
        self.assertIsNone(match_reason("hospital_bill", bill, previous))


class ConcurrentClaims(DatabaseTest):
    async def test_concurrent_completion_and_replay(self):
        pool = self.pool

        def result():
            return dict(
                extraction=dict(pages=[PAGE]),
                fraud_flags=[],
                reconciliation=dict(requires_review=False),
                adjudication=dict(decision="approve", review=[]),
            )

        jobs = []
        for name in ("a", "b", "c"):
            await claims.enqueue(pool, name, "policy", True, name, [png()], [])
            jobs.append(await claims.acquire(pool))
        await claims.complete(pool, dict(jobs[0], attempts=0), result())
        self.assertEqual(await pool.fetchval("SELECT count(*) FROM bill_fingerprints"), 0)
        await asyncio.gather(*(claims.complete(pool, job, result()) for job in jobs[:2]))
        await claims.complete(pool, jobs[2], result())
        await claims.complete(pool, jobs[2], result())
        results = {name: (await claims.get_status(pool, name))["result"] for name in "abc"}
        owners = [name for name, row in results.items() if not row["fraud_flags"]]
        self.assertEqual(len(owners), 1)
        self.assertIn(owners[0], "ab")
        for name, row in results.items():
            if name != owners[0]:
                self.assertEqual(row["fraud_flags"], ["duplicate_bill"])
                self.assertTrue(row["reconciliation"]["requires_review"])
                self.assertEqual(row["adjudication"]["decision"], "query")
                self.assertEqual(
                    row["duplicate_bills"],
                    [
                        dict(
                            page=1,
                            matched_claim_id=owners[0],
                            matched_page=1,
                            reason="identical_pixels",
                        )
                    ],
                )
