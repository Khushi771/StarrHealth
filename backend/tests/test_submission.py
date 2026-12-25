import asyncio

import httpx
from fastapi import FastAPI
from lxml import etree

from app.api import audit, review
from app.api import submissions as api
from app.core.config import SoapSettings
from app.core.soap_constants import GET_STATUS, LOGIN, SOAP, SUBMIT_DECISION
from app.db import claims, submissions
from app.services.policies import PolicyClient
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from app.services.submission import process_submission
from tests.database import DatabaseTest
from tests.test_fraud import png
from tests.test_m7 import packet
from tests.test_policies import LOGIN as TOKEN
from tests.test_policies import fault

EMPTY = "<GetClaimStatusResponse><Status>PENDING</Status><ReferenceNumber/><PayableAmount/></GetClaimStatusResponse>"
RECEIPT = "<SubmitClaimDecisionResponse><Status>PARTIAL</Status><ReferenceNumber>R1</ReferenceNumber></SubmitClaimDecisionResponse>"
MATCH = "<GetClaimStatusResponse><Status>PARTIAL</Status><ReferenceNumber>R1</ReferenceNumber><PayableAmount>40000</PayableAmount></GetClaimStatusResponse>"


class SubmissionTests(DatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        app = FastAPI()
        app.state.pool = self.pool
        for router in (audit.router, review.router, api.router):
            app.include_router(router)
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test/api/claims/A/",
            headers={"X-Officer-ID": "one"},
        )
        self.addAsyncCleanup(self.http.aclose)
        await claims.enqueue(self.pool, "A", "P", True, "digest", [png(), png()], [])
        claim, policy = packet(plan="SENIOR")
        checks = reconcile(claim, policy)
        self.result = dict(
            extraction=claim.model_dump(mode="json"),
            policy=policy.model_dump(mode="json"),
            adjudication=adjudicate(claim, policy, checks, network=True),
            **checks,
        )
        await claims.complete(self.pool, await claims.acquire(self.pool), self.result)
        self.replies = []
        self.actions = []
        self.writes = []

        def respond(request):
            operation = request.headers["SOAPAction"]
            self.actions.append(operation)
            if operation == SUBMIT_DECISION:
                node = etree.fromstring(request.content).find(".//{*}SubmitClaimDecision")
                self.writes.append({etree.QName(x).localname: x.text for x in node})
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return httpx.Response(
                500 if "Fault" in reply else 200,
                text=f'<s:Envelope xmlns:s="{SOAP}"><s:Body>{reply}</s:Body></s:Envelope>',
            )

        soap = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        self.addAsyncCleanup(soap.aclose)
        self.client = PolicyClient(
            soap,
            SoapSettings(
                endpoint_url="https://example.org/core",
                username="test",
                password="test",
                backoff_seconds=0,
            ),
        )

    async def authorize(self):
        self.assertEqual(
            (await self.http.post("review", json=dict(revision=0, action="approve"))).status_code,
            200,
        )
        self.assertIsNone(await submissions.acquire(self.pool))
        response = await self.http.post("submission", json={"revision": 1})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["request_id"]

    async def cycle(self, *replies):
        self.replies.extend(replies)
        job = await submissions.acquire(self.pool)
        self.assertIsNotNone(job)
        await process_submission(self.pool, self.client, job)
        self.assertFalse(self.replies)
        return (await self.http.get("submission")).json()

    async def test_expiry_and_duplicate_authorization(self):
        request_id = await self.authorize()
        response = await self.http.post("submission", json={"revision": 1})
        self.assertEqual(response.json()["request_id"], request_id)
        result = await self.cycle(TOKEN, EMPTY, fault("SESSION_EXPIRED"), TOKEN, RECEIPT, MATCH)
        self.assertEqual(
            self.actions, [LOGIN, GET_STATUS, SUBMIT_DECISION, LOGIN, SUBMIT_DECISION, GET_STATUS]
        )
        self.assertEqual(result["state"], "reconciled")
        self.assertEqual(result["reference"], "R1")
        self.assertEqual({x["RequestId"] for x in self.writes}, {request_id})
        self.assertEqual(self.writes[0]["PayableAmount"], "40000.00")
        self.assertEqual(self.writes[0]["Decision"], "PARTIAL")
        audit_log = (await self.http.get("audit")).json()["events"]
        self.assertEqual(audit_log[-1]["event_type"], "core_reconciled")
        self.assertNotIn("temporary", str(audit_log))

    async def test_uncertain_committed(self):
        await self.authorize()
        result = await self.cycle(TOKEN, EMPTY, httpx.ReadTimeout("lost response"))
        self.assertEqual(result["state"], "retry")
        recovered = await self.cycle(MATCH)
        self.assertEqual(recovered["state"], "reconciled")
        self.assertEqual(len(self.writes), 1)

    async def test_uncertain_not_committed(self):
        request_id = await self.authorize()
        await self.cycle(TOKEN, EMPTY, httpx.ReadTimeout("lost response"))
        await self.cycle(EMPTY, RECEIPT, MATCH)
        self.assertEqual([w["RequestId"] for w in self.writes], [request_id] * 2)
        self.assertEqual(
            self.actions,
            [LOGIN, GET_STATUS, SUBMIT_DECISION, GET_STATUS, SUBMIT_DECISION, GET_STATUS],
        )

    async def test_conflict_and_read_only_recheck(self):
        await self.authorize()
        result = await self.cycle(TOKEN, EMPTY, RECEIPT, MATCH.replace("40000", "39000"))
        self.assertEqual(result["error"], "AMOUNT_MISMATCH")
        for reply, code in [
            (MATCH.replace("R1", "R2"), "REFERENCE_MISMATCH"),
            (MATCH.replace("PARTIAL", "REJECTED"), "STATUS_MISMATCH"),
            (MATCH, None),
        ]:
            response = await self.http.post("submission/reconcile", json={"revision": 1})
            self.assertEqual(response.status_code, 202)
            result = await self.cycle(reply)
            self.assertEqual(result["error"], code)
        self.assertEqual(result["state"], "reconciled")
        self.assertEqual(len(self.writes), 1)

    async def test_preexisting_claim(self):
        await self.authorize()
        result = await self.cycle(TOKEN, MATCH)
        self.assertEqual(result["error"], "ALREADY_EXISTS")
        self.assertFalse(self.writes)

    async def test_invalid_mapping_stops(self):
        await self.authorize()
        result = await self.cycle(TOKEN, EMPTY, fault("INVALID_REQUEST"))
        self.assertEqual(result["state"], "failed")
        self.assertIsNone(await submissions.acquire(self.pool))

    async def test_no_approval_or_wrong_officer(self):
        self.assertEqual(
            (await self.http.post("submission", json={"revision": 1})).status_code, 409
        )
        await self.http.post(
            "review", json=dict(action="request_evidence", reason="Verify", revision=0)
        )
        for officer in ["one", "two"]:
            result = await self.http.post(
                "submission", headers={"X-Officer-ID": officer}, json={"revision": 1}
            )
            self.assertEqual(result.status_code, 409)
        self.assertIsNone(await submissions.acquire(self.pool))

    async def test_concurrent_workers_and_lease(self):
        await self.authorize()
        jobs = await asyncio.gather(submissions.acquire(self.pool), submissions.acquire(self.pool))
        self.assertEqual(jobs.count(None), 1)
        stale = next(j for j in jobs if j)
        await self.pool.execute("UPDATE core_submissions SET available_at=now()")
        await self.cycle(TOKEN, EMPTY, RECEIPT, MATCH)
        self.assertFalse(await submissions.mark_sending(self.pool, stale))
        await submissions.finish(self.pool, stale, "failed")
        self.assertEqual((await submissions.get(self.pool, "A"))["state"], "reconciled")

    async def test_incomplete_status_never_permits_write(self):
        await self.authorize()
        result = await self.cycle(TOKEN, EMPTY.replace("<PayableAmount/>", ""))
        self.assertEqual(result["error"], "INVALID_RESPONSE")
        self.assertFalse(self.writes)

    async def test_delayed_visibility(self):
        await self.authorize()
        result = await self.cycle(TOKEN, EMPTY, RECEIPT, EMPTY)
        self.assertEqual(result["state"], "retry")
        self.assertEqual((await self.cycle(MATCH))["state"], "reconciled")
        self.assertEqual(len(self.writes), 1)

    async def test_contradictory_receipt(self):
        await self.authorize()
        result = await self.cycle(TOKEN, EMPTY, RECEIPT.replace("PARTIAL", "REJECTED"), MATCH)
        self.assertEqual(result["error"], "STATUS_MISMATCH")

    async def test_sandbox_recorded_then_decided(self):
        await self.authorize()
        receipt = RECEIPT.replace("PARTIAL", "RECORDED")
        decided = MATCH.replace("PARTIAL", "DECIDED")
        result = await self.cycle(TOKEN, EMPTY, receipt, decided.replace("40000", "39000"))
        self.assertEqual(result["error"], "AMOUNT_MISMATCH")
        for reply, error in [
            (decided.replace("R1", "R2"), "REFERENCE_MISMATCH"),
            (decided.replace("DECIDED", "UNKNOWN"), "STATUS_MISMATCH"),
            (decided, None),
        ]:
            await self.http.post("submission/reconcile", json={"revision": 1})
            result = await self.cycle(reply)
            self.assertEqual(result["error"], error)
        self.assertEqual(result["state"], "reconciled")
        self.assertEqual(len(self.writes), 1)

    async def test_decided_without_receipt_is_ambiguous(self):
        await self.authorize()
        await self.cycle(TOKEN, EMPTY, httpx.ReadTimeout("lost response"))
        result = await self.cycle(MATCH.replace("PARTIAL", "DECIDED"))
        self.assertEqual(result["error"], "STATUS_MISMATCH")
        self.assertEqual(len(self.writes), 1)
