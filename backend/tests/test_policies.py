import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from app.core.config import SoapSettings
from app.core.soap_constants import SOAP
from app.main import app
from app.services.policies import PolicyClient
from app.services.soap import CoreError

LOGIN = "<LoginResponse><SessionToken>temporary</SessionToken></LoginResponse>"
POLICY = """<GetPolicyResponse><Policy>
<PolicyNumber>P1</PolicyNumber><Plan>Smart</Plan><MemberName>Example</MemberName>
<Age>40</Age><Gender>F</Gender><DateOfBirth>1986-01-01</DateOfBirth>
<SumInsured>500000</SumInsured><FirstPolicyStartDate>2023-01-01</FirstPolicyStartDate>
</Policy></GetPolicyResponse>"""


def fault(code):
    return f"<s:Fault><detail><ErrorCode>{code}</ErrorCode></detail></s:Fault>"


class PolicyTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.replies = []
        self.actions = []

        def respond(request):
            self.assertEqual(str(request.url), "https://example.org/core")
            self.actions.append(request.headers["SOAPAction"])
            body = self.replies.pop(0)
            status = 500 if "s:Fault" in body else 200
            return httpx.Response(
                status, text=(f'<s:Envelope xmlns:s="{SOAP}"><s:Body>{body}</s:Body></s:Envelope>')
            )

        http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        self.addAsyncCleanup(http.aclose)
        settings = SoapSettings(
            endpoint_url="https://example.org/core", username="test", password="test"
        )
        self.client = PolicyClient(http, settings)

    async def test_concurrent_lookups_share_login(self):
        self.replies = [LOGIN, POLICY, POLICY]
        results = await asyncio.gather(self.client.lookup("P1"), self.client.lookup("P1"))
        self.assertEqual(results[0].sum_insured, 500000)
        self.assertEqual(self.actions.count("Login"), 1)

    async def test_expiry_refreshes_once(self):
        self.replies = [LOGIN, fault("SESSION_EXPIRED"), LOGIN, POLICY]
        await self.client.lookup("P1")
        self.assertEqual(self.actions, ["Login", "GetPolicy"] * 2)

    async def test_wrong_member_is_never_returned(self):
        self.replies = [LOGIN, POLICY]
        with self.assertRaisesRegex(CoreError, "INVALID_RESPONSE"):
            await self.client.lookup("P2")

    @patch("app.services.soap.asyncio.sleep")
    async def test_busy_retries_are_bounded(self, sleep):
        self.replies = [LOGIN] + [fault("SYSTEM_BUSY")] * 3
        with self.assertRaisesRegex(CoreError, "UNAVAILABLE"):
            await self.client.lookup("P1")
        self.assertEqual(sleep.await_count, 2)

    async def test_not_found(self):
        self.replies = [LOGIN, fault("POLICY_NOT_FOUND")]
        app.state.policies = self.client
        self.addCleanup(delattr, app.state, "policies")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            response = await api.post("/api/policies/lookup", json={"policy_number": "P1"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.actions, ["Login", "GetPolicy"])

    async def test_attempt_override(self):
        self.client.settings.max_attempts = 1
        self.replies = [fault("SYSTEM_BUSY")]
        with self.assertRaisesRegex(CoreError, "UNAVAILABLE"):
            await self.client.lookup("P1")
        self.assertEqual(self.actions, ["Login"])

    async def test_repeated_expiry_does_not_loop(self):
        self.replies = [LOGIN, fault("SESSION_EXPIRED")] * 2
        with self.assertRaisesRegex(CoreError, "SESSION_EXPIRED"):
            await self.client.lookup("P1")
        self.assertEqual(self.actions.count("Login"), 2)

    async def test_bad_session_lifetime_is_rejected(self):
        self.replies = [
            LOGIN.replace(
                "</LoginResponse>", "<ExpiresInSeconds>²</ExpiresInSeconds></LoginResponse>"
            )
        ]
        with self.assertRaisesRegex(CoreError, "INVALID_RESPONSE"):
            await self.client.lookup("P1")

    async def test_missing_credentials_do_not_trigger_network_calls(self):
        self.client.settings.username = ""
        with self.assertRaisesRegex(CoreError, "NOT_CONFIGURED"):
            await self.client.lookup("P1")
        self.assertEqual(self.actions, [])
