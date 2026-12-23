from fastapi import APIRouter, HTTPException, Request, Response

from app.core.soap_constants import POLICY_NOT_FOUND, SYSTEM_BUSY
from app.schemas.policy import Policy, PolicyLookup
from app.services.soap import CoreError

router = APIRouter()


@router.post("/api/policies/lookup", response_model_by_alias=False)
async def lookup_policy(query: PolicyLookup, request: Request, response: Response) -> Policy:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await request.app.state.policies.lookup(query.policy_number)
    except CoreError as exc:
        if str(exc) == POLICY_NOT_FOUND:
            raise HTTPException(404, "Policy not found") from None
        if str(exc) in {"NOT_CONFIGURED", "UNAVAILABLE", SYSTEM_BUSY}:
            raise HTTPException(503, "Policy service unavailable") from None
        raise HTTPException(502, "Policy lookup failed") from None
