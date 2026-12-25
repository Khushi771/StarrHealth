import { useConfirmation } from "./Confirmation";
import { useReviewTime } from "./useReviewTime";
import { useState, type FormEvent } from "react";
import type { Detail } from "./ClaimDetail";
import { Correction } from "./Correction";
import { Submission } from "./Submission";
import { money, label } from "./format";
import "./actions.css";

const actions = {
  approve: "Accept recommendation",
  override: "Override decision",
  correct: "Correct extraction",
  recalculate: "Recalculate and save",
  request_evidence: "Request evidence",
  resolve_evidence: "Resolve evidence request",
  network: "Confirm hospital network",
};
type Action = keyof typeof actions;
import { validOfficerID as validID } from "./AssignClaim";

type Props = {
  claim: Detail;
  officer: string;
  setOfficer: (id: string) => void;
  select: (n: number) => void;
  reload: () => void;
};
export function OfficerActions({
  claim,
  officer,
  setOfficer,
  select,
  reload,
}: Props) {
  const { ask, dialog } = useConfirmation();
  const [action, choose] = useState<Action | "">("");
  const [decision, setDecision] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);
  const activeSeconds = useReviewTime(
    claim.status === "ready" && !claim.final_decision,
  );
  if (claim.status !== "ready")
    return <p>Review is available when processing completes.</p>;
  const url = "/api/claims/" + encodeURIComponent(claim.claim_id);
  const result = claim.result;
  const prior = result?.review;
  const ruling = result?.adjudication;
  const waiting = prior?.action === "request_evidence";
  const final = claim.final_decision;
  const requiredOfficer = final ? prior?.officer : claim.owner;
  const allowed =
    validID.test(officer) &&
    (!requiredOfficer || officer === requiredOfficer) &&
    officer === claim.owner;
  const unknown = ruling?.version === "starr-2027-01" && ruling.network == null;
  const canPrice = !!result?.extraction?.pages?.length;
  const warning = result?.policy_evidence?.requires_review;
  const payable = ruling?.payable_amount ?? null;
  const accept =
    !!ruling?.plan &&
    !waiting &&
    ruling.decision !== "query" &&
    !ruling.review?.length &&
    !claim.fraud_flags.length &&
    payable != null &&
    (!unknown || Number(payable) === 0);
  const enabled = {
    approve: accept,
    override: !!ruling?.plan,
    correct: canPrice,
    recalculate: canPrice && !waiting,
    request_evidence: !waiting,
    resolve_evidence: waiting,
    network: unknown,
  };
  const reasonRequired = action !== "approve" || warning;
  const locked = busy || stale;
  const finalText =
    label(final || "") + " · " + money(claim.final_payable_amount);
  async function send(path: string, body: Record<string, unknown> = {}) {
    if (!allowed || locked) return;
    if (
      path === "submission" &&
      !(await ask({
        kind: "submission",
        title: "Submit decision to core?",
        action: "Confirm submission",
        description:
          "This queues the locked decision for delivery to the insurer’s core system.",
        rows: [
          ["Claim ID", claim.claim_id],
          ["Decision", label(final!)],
          ["Payable amount", money(claim.final_payable_amount)],
        ],
      }))
    )
      return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(url + "/" + path, {
        method: path === "network" ? "PATCH" : "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Officer-ID": officer,
        },
        body: JSON.stringify({ ...body, revision: claim.revision }),
      });
      if (!response.ok) {
        const detail = (await response.json()).detail;
        setError(
          typeof detail === "string"
            ? detail
            : "Check the submitted values and try again.",
        );
        setStale(response.status === 409 || response.status >= 500);
        return;
      }
      if (path === "review" || path === "network") {
        setStale(true);
        reload();
      }
    } catch {
      setError("Save status unknown. Reload before trying again.");
      setStale(true);
    } finally {
      setBusy(false);
    }
  }
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!action || !enabled[action]) return;
    const invalid = e.currentTarget.querySelector<HTMLInputElement>(
      ":invalid:not(fieldset)",
    );
    if (invalid) {
      invalid.focus();
      const name =
        invalid.labels?.[0]?.firstChild?.textContent?.trim() || "Field";
      setError(name + " · " + invalid.validationMessage);
      return;
    }
    const form = new FormData(e.currentTarget);
    const value = (key: string) => String(form.get(key) ?? "").trim();
    const reason = value("reason");
    const body: Record<string, unknown> = {
      action,
      ...(reason ? { reason } : {}),
    };
    if (action === "network") {
      const network = value("network") === "true";
      if (
        await ask({
          kind: "network",
          title: "Confirm hospital network?",
          action: "Save network",
          description:
            "This choice is permanent. Saving it recalculates the recommendation.",
          rows: [
            ["Claim ID", claim.claim_id],
            ["Hospital", claim.hospital_name || "Unknown"],
            ["Network status", network ? "In network" : "Out of network"],
          ],
        })
      )
        void send("network", { network });
      return;
    }
    if (reasonRequired && !reason) {
      setError("Enter a reason for this action.");
      return;
    }
    if (action === "correct") {
      const target = value("target");
      body.changes = [
        {
          target,
          index: Number(value("index")),
          field: value("field"),
          value: form.has("value") ? value("value") : null,
          ...(target === "eligibility" ? { quote: value("quote") } : {}),
        },
      ];
    }
    if (action === "override") {
      const amount = value("amount");
      if (
        decision === "partial" &&
        (Number(amount) <= 0 || Number(amount) >= Number(claim.total_billed))
      ) {
        setError(
          "Partial payment must be positive and below the billed amount.",
        );
        return;
      }
      Object.assign(body, { decision, payable_amount: amount });
    }
    if (action === "approve" || action === "override") {
      const outcome = action === "approve" ? ruling!.decision : decision;
      const amount = action === "approve" ? payable : value("amount");
      if (
        !(await ask({
          kind: "decision",
          title:
            action === "override"
              ? "Lock this override?"
              : "Lock this decision?",
          action: action === "override" ? "Lock override" : "Lock decision",
          description:
            "You won’t be able to edit this decision after locking it. Submission to the core is a separate step.",
          rows: [
            ["Claim ID", claim.claim_id],
            ["Decision", label(outcome)],
            ["Payable amount", money(amount)],
          ],
        }))
      )
        return;
    }
    void send("review", { ...body, active_seconds: activeSeconds() });
  }
  return (
    <>
      {dialog}
      <form
        className="actions"
        noValidate
        onSubmit={save}
        onInput={() => {
          if (!stale) setError("");
        }}
      >
        <fieldset disabled={locked}>
          <legend>
            Revision {claim.revision} · {claim.owner ?? "Unassigned"}
          </legend>
          {prior && (
            <p>
              {label(prior.action)} · {prior.officer}
              <small>{prior.reason}</small>
            </p>
          )}
          {final ? (
            <h3>Locked · {finalText}</h3>
          ) : ruling ? (
            <p>
              Recommendation · {label(ruling.decision)} · {money(payable)}
            </p>
          ) : (
            <p>
              {canPrice
                ? "Recalculate and save before finalizing this claim."
                : "Insufficient source data for recalculation."}
            </p>
          )}
          <label>
            Officer ID
            <input
              required
              autoComplete="off"
              maxLength={64}
              value={officer}
              onChange={(e) => setOfficer(e.target.value)}
              placeholder="Enter your officer ID"
            />
          </label>
          {requiredOfficer && (
            <small>Required officer · {requiredOfficer}</small>
          )}
          {officer && !allowed && (
            <p className="warning">
              Check officer ID and assignment. Use letters, digits, underscores
              or hyphens.
            </p>
          )}
          {final ? (
            <Submission url={url} allowed={allowed} send={send} />
          ) : (
            <>
              {waiting && (
                <p className="warning">
                  Evidence outstanding. Resolve the request before accepting a
                  recommendation.
                </p>
              )}
              {unknown && (
                <p className="warning">
                  Confirm network status before authorizing payment.
                </p>
              )}
              {!!claim.fraud_flags.length && (
                <p className="warning">
                  Review fraud signals ·{" "}
                  {claim.fraud_flags.map(label).join(", ")}
                </p>
              )}
              {warning && (
                <p className="warning">
                  Explain how the policy evidence warning was resolved.
                </p>
              )}
              <label>
                Action
                <select
                  value={action}
                  required
                  onChange={(e) => {
                    choose(e.target.value as Action);
                    setDecision("");
                    setError("");
                  }}
                >
                  <option value="">Choose an action</option>
                  {(Object.keys(actions) as Action[])
                    .filter((key) => enabled[key])
                    .map((key) => (
                      <option value={key} key={key}>
                        {actions[key]}
                      </option>
                    ))}
                </select>
              </label>
              {action && (
                <div key={action}>
                  {action === "correct" && (
                    <Correction claim={claim} select={select} />
                  )}
                  {action === "network" ? (
                    <label>
                      Hospital network
                      <select name="network" required defaultValue="">
                        <option value="">Choose status</option>
                        <option value="true">In network</option>
                        <option value="false">Out of network</option>
                      </select>
                    </label>
                  ) : (
                    <>
                      {action === "override" && (
                        <>
                          <label>
                            Final decision
                            <select
                              value={decision}
                              required
                              onChange={(e) => setDecision(e.target.value)}
                            >
                              <option value="">Choose decision</option>
                              {!unknown && !!claim.total_billed && (
                                <>
                                  <option value="approve">
                                    Approve in full
                                  </option>
                                  <option value="partial">
                                    Partial payment
                                  </option>
                                </>
                              )}
                              <option value="reject">Reject</option>
                            </select>
                          </label>
                          {decision && (
                            <label>
                              Payable amount (₹)
                              <input
                                key={decision}
                                name="amount"
                                type="number"
                                min="0"
                                step="0.01"
                                required
                                readOnly={decision !== "partial"}
                                defaultValue={
                                  decision === "reject"
                                    ? 0
                                    : decision === "approve"
                                      ? (claim.total_billed ?? 0)
                                      : ""
                                }
                              />
                            </label>
                          )}
                        </>
                      )}
                      {action === "request_evidence" && (
                        <small>
                          This records an internal request. No message is sent.
                        </small>
                      )}
                      <label>
                        Reason{!reasonRequired && " (optional)"}
                        <textarea
                          name="reason"
                          maxLength={240}
                          required={reasonRequired}
                        />
                      </label>
                    </>
                  )}
                  <button className="refresh" disabled={!allowed} type="submit">
                    {busy ? "Saving…" : actions[action]}
                  </button>
                </div>
              )}
            </>
          )}
        </fieldset>
        {error && <p role="alert">{error}</p>}
        {stale && error && (
          <button
            type="button"
            onClick={() => {
              choose("");
              setError("");
              setStale(false);
              reload();
            }}
          >
            Reload claim
          </button>
        )}
      </form>
    </>
  );
}
