"""Fixed values from the Starr Health SOAP 1.1 contract."""

SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
CORE = "http://starrhealth.example/core/v1"
CONTENT_TYPE = "text/xml; charset=utf-8"
LOGIN = "Login"
GET_POLICY = "GetPolicy"

SESSION_TTL_SECONDS = 300
SESSION_CALL_LIMIT = 25
REFRESH_MARGIN_SECONDS = 10
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}

SESSION_EXPIRED = "SESSION_EXPIRED"
SYSTEM_BUSY = "SYSTEM_BUSY"
POLICY_NOT_FOUND = "POLICY_NOT_FOUND"

SUBMIT_DECISION = "SubmitClaimDecision"
GET_STATUS = "GetClaimStatus"
INVALID_REQUEST = "INVALID_REQUEST"
EMPTY_STATUS = "PENDING"
DECISION_STATUSES = {
    "APPROVE": {"APPROVE", "APPROVED"},
    "PARTIAL": {"PARTIAL", "PARTIALLY_APPROVED"},
    "REJECT": {"REJECT", "REJECTED"},
}

# SubmitClaimDecision acknowledges storage. GetClaimStatus reports lifecycle.
RECORDED = "RECORDED"
DECIDED = "DECIDED"
