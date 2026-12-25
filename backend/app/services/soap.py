"""SOAP 1.1 wire format. Only reads can retry transport failures inline."""

import asyncio
import random

import httpx
from lxml import etree as xml

from app.core.config import SoapSettings
from app.core.soap_constants import (
    CONTENT_TYPE,
    CORE,
    RETRYABLE_STATUS_CODES,
    SOAP,
    SUBMIT_DECISION,
    SYSTEM_BUSY,
)


class CoreError(Exception):
    """Carry a stable fault code without exposing the SOAP response."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def envelope(operation: str, fields: dict[str, str]) -> bytes:
    root = xml.Element(f"{{{SOAP}}}Envelope", nsmap={"s": SOAP, "c": CORE})
    body = xml.SubElement(root, f"{{{SOAP}}}Body")
    request = xml.SubElement(body, f"{{{CORE}}}{operation}")
    for name, value in fields.items():
        xml.SubElement(request, f"{{{CORE}}}{name}").text = value
    return xml.tostring(root, encoding="utf-8")


def parse_response(response: httpx.Response, operation: str) -> xml._Element:
    if response.status_code in RETRYABLE_STATUS_CODES:
        raise CoreError(SYSTEM_BUSY)
    parser = xml.XMLParser(
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        remove_comments=True,
        remove_pis=True,
    )
    try:
        root = xml.fromstring(response.content, parser)
    except xml.XMLSyntaxError:
        raise CoreError("INVALID_RESPONSE") from None
    if root.tag != f"{{{SOAP}}}Envelope" or root.getroottree().docinfo.doctype:
        raise CoreError("INVALID_RESPONSE")

    body = root.find(f"{{{SOAP}}}Body")
    if body is None or len(body) != 1:
        raise CoreError("INVALID_RESPONSE")
    payload = body[0]
    # SOAP faults can arrive over HTTP 500. Read the detail before checking status.
    if payload.tag == f"{{{SOAP}}}Fault":
        raise CoreError(payload.findtext(".//{*}ErrorCode") or "UNKNOWN_FAULT")
    if not response.is_success or xml.QName(payload).localname != operation + "Response":
        raise CoreError("INVALID_RESPONSE")
    return payload


async def call(
    client: httpx.AsyncClient, settings: SoapSettings, operation: str, **fields: str
) -> xml._Element:
    headers = {"Content-Type": CONTENT_TYPE, "SOAPAction": operation}
    # The outbox must check status before replaying a potentially accepted write.
    attempts = 1 if operation == SUBMIT_DECISION else settings.max_attempts
    for attempt in range(attempts):
        try:
            response = await client.post(
                str(settings.endpoint_url), content=envelope(operation, fields), headers=headers
            )
            return parse_response(response, operation)
        except CoreError as exc:
            if exc.code != SYSTEM_BUSY:
                raise
        except httpx.TransportError:
            pass
        if attempt + 1 < attempts:
            await asyncio.sleep(
                min(10, settings.backoff_seconds * 2**attempt) * random.uniform(0.5, 1)
            )
    raise CoreError("UNAVAILABLE")
