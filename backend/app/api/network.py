"""Resolve unknown hospital network status and recalculate the recommendation."""

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, StrictBool

from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.clauses import citations
from app.services.rules.engine import adjudicate
from app.services.rules.m7 import VERSION
from app.services.wordings import registry

router = APIRouter()


class NetworkChoice(BaseModel):
    network: StrictBool


@router.patch("/api/claims/{claim_id}/network")
async def confirm_network(claim_id: str, choice: NetworkChoice, request: Request):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            """
            SELECT network,result FROM claim_jobs
            WHERE claim_id=$1 AND status='ready' FOR UPDATE
        """,
            claim_id,
        )
        if not row:
            raise HTTPException(404, "Completed claim not found")
        result = json.loads(row["result"])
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
            "UPDATE claim_jobs SET network=$2,result=$3 WHERE claim_id=$1",
            claim_id,
            choice.network,
            json.dumps(result),
        )
        return ruling
