import { Info } from "lucide-react";
import type { Detail } from "./ClaimDetail";
import { money, label } from "./format";
import "./adjudication.css";

const deductions = {
  excluded: "Exclusions",
  prorated: "Room and proportional deductions",
  sub_limit: "Sub-limit",
  copay: "Co-pay",
  annual_limit: "Annual limit",
};
type Amount = string | number;
type Line = Record<keyof typeof deductions, Amount> & {
  page: number;
  description: string;
  category: string;
  billed: Amount;
  payable: Amount;
  deduction: Amount;
  reasons: string[];
};
type Ruling = {
  review?: string[];
  decision: string;
  payable_amount: Amount | null;
  reason: string;
  claim_type: string;
  version: string;
  plan?: string;
  network?: boolean | null;
  room_factor?: Amount;
  copay_rate?: Amount;
  base_copay_rate?: Amount;
  assumptions?: string[];
  lines: Line[];
  deduction_order?: typeof keys;
  wording_sha256?: string;
};
type PolicyEvidence = {
  status: string;
  filename?: string;
  page?: number;
  wording_sha256?: string;
  rules_version?: string;
  clauses?: Record<string, string>;
  line_clauses?: Record<string, string[]>;
  amendment?: Record<string, string>;
  findings?: {
    source_page: number;
    observation: string;
    status: string;
    clause?: string;
    quote?: string;
    interpretation?: string;
  }[];
  requires_review?: boolean;
};
export type Report = {
  adjudication?: Ruling;
  policy_evidence?: PolicyEvidence;
  fraud_flags?: string[];
  line_total?: Amount | null;
  duplicate_bills?: {
    page: number;
    matched_claim_id: string;
    matched_page: number;
    reason: string;
  }[];
  reconciliation?: {
    impossible_date_pages?: number[];
    billed_minus_lines?: Amount | null;
  };
};
type Select = (page: number) => void;
const percent = new Intl.NumberFormat("en-IN", {
  style: "percent",
  maximumFractionDigits: 2,
});
const rates = (value?: Amount) =>
  value == null ? "—" : percent.format(Number(value));
const keys = Object.keys(deductions) as (keyof typeof deductions)[];
function Breakdown({
  lines,
  order = keys,
}: {
  lines: Line[];
  order?: typeof keys;
}) {
  return (
    <>
      {order.map((key) => {
        const paise = lines.reduce(
          (n, row) => n + Math.round(Number(row[key]) * 100),
          0,
        );
        return paise > 0 ? (
          <div className="value" key={key}>
            {deductions[key]}
            <b>−{money(paise / 100)}</b>
          </div>
        ) : null;
      })}
    </>
  );
}

function Alerts({ claim, select }: { claim: Detail; select: Select }) {
  const report = claim.preview ?? claim.result;
  const flags = report?.fraud_flags ?? claim.fraud_flags;
  const fields = claim.result?.reconciliation?.fields;
  if (!flags.length)
    return (
      <p>
        {claim.status === "ready"
          ? "No fraud signals recorded."
          : "Fraud checks unavailable."}
      </p>
    );
  return (
    <div className="alerts">
      <b>Fraud signals · {flags.length}</b>
      <small>
        Investigate before deciding. A signal alone does not establish fraud.
      </small>
      {flags.map((flag) => {
        const names: Record<string, string[]> = {
          name_age_mismatch: ["patient_name", "age"],
          impossible_dates: ["admission_date", "discharge_date"],
          total_mismatch: ["total_billed"],
        };
        return (
          <div key={flag} className="signal">
            <b>{label(flag)}</b>
            {flag === "total_mismatch" && (
              <p>
                Bill items {money(report?.line_total ?? null)} · Difference{" "}
                {money(report?.reconciliation?.billed_minus_lines ?? null)}
              </p>
            )}
            {flag === "duplicate_bill" &&
              claim.result?.duplicate_bills?.map((match, i) => (
                <button key={i} onClick={() => select(match.page)}>
                  Page {match.page} matches {match.matched_claim_id}, p.{" "}
                  {match.matched_page} · {label(match.reason)}
                </button>
              ))}
            {flag === "impossible_dates" &&
              report?.reconciliation?.impossible_date_pages?.map((n) => (
                <button key={n} onClick={() => select(n)}>
                  Check page {n}
                </button>
              ))}
            {names[flag]?.map((key) =>
              fields?.[key]?.evidence?.map((e, i) => {
                const text =
                  label(key) + " · " + e.value + " · " + label(e.source);
                return e.page ? (
                  <button key={key + i} onClick={() => select(e.page!)}>
                    {text} · p. {e.page}
                  </button>
                ) : (
                  <small key={key + i}>{text}</small>
                );
              }),
            )}
          </div>
        );
      })}
    </div>
  );
}

function Policy({
  evidence,
  select,
}: {
  evidence?: PolicyEvidence;
  select: Select;
}) {
  if (!evidence?.clauses)
    return (
      <p className="warning">
        Verified policy wording unavailable. Check the policy manually.
      </p>
    );
  return (
    <div className="fact">
      <b>
        {evidence.filename} · p. {evidence.page}
      </b>
      <small>Clause interpretation · {label(evidence.status)}</small>
      {evidence.requires_review && (
        <p className="warning">Officer verification required</p>
      )}
      {evidence.findings?.map((f, i) => (
        <div className="finding" key={i}>
          <button className="source" onClick={() => select(f.source_page)}>
            {label(f.observation)} · p. {f.source_page}
          </button>
          {f.status === "verified" ? (
            <p>
              §{f.clause} “{f.quote}” · {f.interpretation}
            </p>
          ) : (
            <p className="warning">Uncertain interpretation</p>
          )}
        </div>
      ))}
      {Object.entries(evidence.clauses).map(([id, text]) => (
        <details key={id}>
          <summary>Clause {id}</summary>
          <blockquote>{text}</blockquote>
        </details>
      ))}
      {evidence.amendment && (
        <details>
          <summary>{evidence.amendment.source}</summary>
          {Object.entries(evidence.amendment).map(
            ([key, text]) => key !== "source" && <p key={key}>{text}</p>,
          )}
        </details>
      )}
    </div>
  );
}

export function Adjudication({
  claim,
  select,
}: {
  claim: Detail;
  select: Select;
}) {
  const report = claim.preview ?? claim.result;
  const a = report?.adjudication;
  const policy = report?.policy_evidence;
  const evidence =
    policy?.wording_sha256 &&
    policy.wording_sha256 === a?.wording_sha256 &&
    policy.rules_version === a.version
      ? policy
      : undefined;
  return (
    <div className="pricing">
      {claim.preview && (
        <div className="notice">
          Read-only preview using current rules for the admission date. No saved
          recommendation.
        </div>
      )}
      {a ? (
        <div className="fact totals">
          <div className="value">
            <b>
              {label(a.claim_type)} · {a.plan}
            </b>
            <span className="badge">{label(a.decision)}</span>
          </div>
          <small>
            Rules {a.version} ·{" "}
            {a.network == null
              ? "Network unknown"
              : a.network
                ? "In network"
                : "Out of network"}
          </small>
          <div className="value">
            Printed bill<b>{money(claim.total_billed)}</b>
          </div>
          <div className="value">
            Bill items<b>{money(report?.line_total ?? null)}</b>
          </div>
          <Breakdown order={a.deduction_order} lines={a.lines} />
          <div className="value payable">
            Provisional payable<b>{money(a.payable_amount)}</b>
          </div>
          {claim.final_decision && (
            <div className="value confirmedAmount">
              Officer decision · {label(claim.final_decision)}
              <b>{money(claim.final_payable_amount)}</b>
            </div>
          )}
          <p>{a.reason}</p>
          <small>
            Room factor{" "}
            {a.claim_type === "daycare" ? "waived" : rates(a.room_factor)} ·
            Base co-pay {rates(a.base_copay_rate)} · Applied{" "}
            {rates(a.copay_rate)}
          </small>
          {!!a.assumptions?.length && (
            <div className="assumptions">
              <b>
                <Info size={15} />
                Assumptions to verify
              </b>
              <ul>
                {a.assumptions.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <p>Adjudication unavailable for this claim.</p>
      )}
      <Alerts claim={claim} select={select} />
      {a && (
        <>
          <h2>Bill items · {a.lines.length}</h2>
          {a.lines.map((line, i) => (
            <details
              className="charge fact"
              key={i}
              onToggle={(e) => {
                if (e.currentTarget.open) select(line.page);
              }}
            >
              <summary>
                <span className="value">
                  <b>{line.description}</b>
                  <b>{money(line.payable)}</b>
                </span>
                <small>
                  p. {line.page} · Billed {money(line.billed)} · Deducted{" "}
                  {money(line.deduction)}
                </small>
              </summary>
              <button className="source" onClick={() => select(line.page)}>
                View bill page {line.page}
              </button>
              <Breakdown order={a.deduction_order} lines={[line]} />
              {line.reasons.map((reason) => (
                <p key={reason}>{reason}</p>
              ))}
              {evidence?.line_clauses?.["line:" + (i + 1)]?.map(
                (id) =>
                  evidence.clauses?.[id] && (
                    <blockquote key={id}>
                      <b>
                        §{id} · {evidence.filename} · p. {evidence.page}
                      </b>
                      {evidence.clauses[id]}
                    </blockquote>
                  ),
              )}
            </details>
          ))}
          <h2>Policy citations</h2>
          <Policy evidence={evidence} select={select} />
        </>
      )}
    </div>
  );
}
