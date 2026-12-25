"""Resolve unknown hospital network status and recalculate the recommendation."""

import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool

from app.api.audit import OfficerConnection
from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.clauses import citations
from app.services.rules.engine import adjudicate
from app.services.rules.m7 import VERSION
from app.services.wordings import registry

router = APIRouter()


class NetworkChoice(BaseModel):
    network: StrictBool
    revision: int | None = Field(default=None, ge=0, strict=True)


@router.patch("/api/claims/{claim_id}/network")
async def confirm_network(claim_id: str, choice: NetworkChoice, conn: OfficerConnection):
    row = await conn.fetchrow(
        """
        SELECT network,result,revision,owner,current_setting('starr.officer_id',true) AS actor FROM claim_jobs
        WHERE claim_id=$1 AND status='ready' FOR UPDATE
    """,
        claim_id,
    )
    if not row:
        raise HTTPException(404, "Completed claim not found")
    if choice.revision is not None and choice.revision != row["revision"]:
        raise HTTPException(409, "Stale revision. Refresh details.")
    if row["owner"] and row["owner"] != row["actor"]:
        raise HTTPException(409, "Claim assigned to another officer")
    result = json.loads(row["result"])
    if result.get("review", {}).get("decision"):
        raise HTTPException(409, "This claim has a final decision")
    prior = result.get("adjudication", {})
    if (
        row["network"] is not None
        or prior.get("network") is not None
        or prior.get("version") != VERSION
    ):
        raise HTTPException(409, "Only unresolved 2027 network status can be set")
    ruling = adjudicate(
        Extraction.model_validate(result["extraction"]),
        Policy.model_validate(result["policy"]),
        result,
        network=choice.network,
    )
    evidence = result.get("policy_evidence", {})
    if "clauses" in evidence:
        try:
            updated = citations(ruling, registry(ruling["plan"], ruling["wording_sha256"]))
            evidence["line_clauses"] = updated["line_clauses"]
            evidence["clauses"].update(updated["clauses"])
        except (OSError, ValueError):
            result["policy_evidence"] = dict(status="unverified_wording", requires_review=True)
    result["adjudication"] = ruling
    result["network_source"] = "officer"
    result["previous_adjudication"] = prior
    await conn.execute(
        "UPDATE claim_jobs SET network=$2,result=$3,revision=revision+1 WHERE claim_id=$1",
        claim_id,
        choice.network,
        json.dumps(result),
    )
    return ruling
