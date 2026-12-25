import asyncio
from time import monotonic

import httpx
from lxml import etree as xml
from pydantic import ValidationError

from app.core.config import SoapSettings
from app.core.soap_constants import (
    GET_POLICY,
    LOGIN,
    REFRESH_MARGIN_SECONDS,
    SESSION_CALL_LIMIT,
    SESSION_EXPIRED,
    SESSION_TTL_SECONDS,
)
from app.schemas.policy import Policy
from app.services.soap import CoreError, call


class PolicyClient:
    """Share one sandbox session per API process, never across applications."""

    def __init__(self, http: httpx.AsyncClient, settings: SoapSettings):
        self.http = http
        self.settings = settings
        self._lock = asyncio.Lock()
        self._token = ""
        self._expires = 0.0
        self._uses = 0

    async def _login(self) -> None:
        if not self.settings.username or not self.settings.password:
            raise CoreError("NOT_CONFIGURED")
        start = monotonic()
        reply = await call(
            self.http,
            self.settings,
            LOGIN,
            Username=self.settings.username,
            Password=self.settings.password.get_secret_value(),
        )
        token = reply.findtext("{*}SessionToken")
        ttl = reply.findtext("{*}ExpiresInSeconds", str(SESSION_TTL_SECONDS))
        if (
            not token
            or not token.strip()
            or not ttl.isascii()
            or not ttl.isdecimal()
            or len(ttl) > 10
        ):
            raise CoreError("INVALID_RESPONSE")
        lifetime = min(int(ttl), SESSION_TTL_SECONDS)
        if lifetime <= REFRESH_MARGIN_SECONDS:
            raise CoreError("INVALID_RESPONSE")
        self._token = token
        self._expires = start + lifetime - REFRESH_MARGIN_SECONDS
        self._uses = 0

    async def _session(self, expired: str = "") -> str:
        # Only login is serialized. Concurrent lookups can still run in parallel.
        async with self._lock:
            # A concurrent request may already have replaced the expired token.
            needs_login = (
                self._token == expired
                or monotonic() >= self._expires
                or self._uses >= SESSION_CALL_LIMIT - 1
            )
            if needs_login:
                await self._login()
            self._uses += 1
            return self._token

    async def authenticated(self, operation: str, **fields: str) -> xml._Element:
        token = await self._session()
        try:
            return await call(self.http, self.settings, operation, SessionToken=token, **fields)
        except CoreError as exc:
            if exc.code != SESSION_EXPIRED:
                raise
        token = await self._session(expired=token)
        return await call(self.http, self.settings, operation, SessionToken=token, **fields)

    async def lookup(self, number: str) -> Policy:
        reply = await self.authenticated(GET_POLICY, PolicyNumber=number)
        node = reply.find("{*}Policy")
        if node is None:
            raise CoreError("INVALID_RESPONSE")
        fields = {xml.QName(child).localname: child.text for child in node}
        try:
            policy = Policy.model_validate(fields)
        except ValidationError:
            raise CoreError("INVALID_RESPONSE") from None
        if policy.policy_number != number:
            raise CoreError("INVALID_RESPONSE")
        return policy
