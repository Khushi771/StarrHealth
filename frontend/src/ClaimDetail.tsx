import { CircleCheck, Info } from "lucide-react";
import { ProcessingStatus } from "./ProcessingStatus";
import { AssignClaim } from "./AssignClaim";
import { AuditTrail } from "./AuditTrail";
import { OfficerActions } from "./OfficerActions";
import { Adjudication, type Report } from "./Adjudication";
import { useEffect, useState } from "react";
import { ArrowLeft, FileText, X, ClipboardCheck } from "lucide-react";
import type { Claim } from "./queue";
import {
  DocumentViewer,
  type SourcePage,
  type Observation,
} from "./DocumentViewer";
import { label, money } from "./format";
import "./detail.css";

type Value = string | number | null;
type Evidence = {
  value: Value;
  page: number | null;
  source: string;
  comparison: string;
};
type Field = {
  value: Value;
  page: number | null;
  status: string;
  reason: string;
  evidence: Evidence[];
};
type Extraction = {
  pages: Observation[];
  lines: {
    category: string;
    description: string;
    amount: Value;
    page: number;
  }[];
  sources: Record<string, number | null>;
};
export type Detail = Claim & {
  saved_steps?: string[];
  revision: number;
  preview?: Report;
  pages: SourcePage[];
  result:
    | (Report & {
        review?: { officer: string; action: string; reason: string };
        extraction?: Extraction;
        reconciliation?: { fields: Record<string, Field> };
      })
    | null;
};
const priority = [
  "patient_name",
  "age",
  "hospital_name",
  "admission_date",
  "discharge_date",
  "diagnosis",
  "procedure",
  "bill_number",
  "total_billed",
];
function display(key: string, value: Value) {
  return ["total_billed", "daily_room_rent"].includes(key)
    ? money(value)
    : (value ?? "Not recorded");
}

function Fields({
  claim,
  current,
  select,
}: {
  claim: Detail;
  current: number;
  select: (n: number) => void;
}) {
  const extraction = claim.result?.extraction;
  if (!extraction)
    return (
      <div className="empty">
        {claim.error || "Extraction unavailable for this claim."}
      </div>
    );
  const fields = claim.result?.reconciliation?.fields ?? {};
  function link(page: number | null) {
    if (!page || !claim.pages.some((p) => p.page_number === page)) return null;
    return (
      <button
        className="source"
        aria-pressed={page === current}
        onClick={() => select(page)}
      >
        <FileText size={13} />
        Page {page}
      </button>
    );
  }
  const keys = new Set([
    ...priority,
    ...Object.keys(fields),
    ...Object.keys(extraction.sources ?? {}),
  ]);
  return (
    <>
      {Array.from(keys).map((key) => {
        const field = fields[key];
        const value = field ? field.value : Reflect.get(extraction, key);
        const page = field ? field.page : extraction.sources?.[key];
        const warning = ["conflict", "uncertain"].includes(field?.status);
        return (
          <div className="fact" key={key}>
            <div className="value">
              <div>
                <small>{label(key)}</small>
                <b>{display(key, value)}</b>
              </div>
              {link(page)}
            </div>
            {field?.reason === "policy_dob_at_admission" && (
              <small>Calculated from policy date of birth at admission</small>
            )}
            {!!field?.evidence?.length && (
              <details open={warning}>
                <summary className={warning ? "warning" : ""}>
                  {label(field.status)} · {field.evidence.length}{" "}
                  {field.evidence.length === 1 ? "source" : "sources"}
                </summary>
                {field.evidence.map((item, i) => (
                  <div className="value evidence" key={i}>
                    <div>
                      <small>
                        {label(item.source.replaceAll(".", " "))} ·{" "}
                        {label(item.comparison)}
                      </small>
                      {display(key, item.value)}
                    </div>
                    {link(item.page)}
                  </div>
                ))}
              </details>
            )}
          </div>
        );
      })}
      <h2>Bill items</h2>
      {!extraction.lines?.length && <p>No bill items available</p>}
      {extraction.lines?.map((line, i) => (
        <div className="value fact" key={i}>
          <div>
            {line.description}
            <b>{money(line.amount)}</b>
          </div>
          {link(line.page)}
        </div>
      ))}
      {extraction.pages?.map((p) => {
        const extra = Object.entries(p).filter(
          ([key, value]) =>
            value != null &&
            !keys.has(key) &&
            ![
              "eligibility",
              "page_number",
              "duplicate_of",
              "document_type",
              "subtype",
            ].includes(key) &&
            typeof value !== "object",
        );
        if (!extra.length && !p.eligibility?.length) return null;
        return (
          <div className="fact" key={p.page_number}>
            <div className="value">
              <b>{label(p.document_type)} observations</b>
              {link(p.page_number)}
            </div>
            {extra.map(([key, value]) => (
              <p key={key}>
                {label(key)} · {display(key, value as Value)}
              </p>
            ))}
            {p.eligibility?.map((fact, i) => (
              <p key={i}>
                {label(fact.field)} · {fact.value}
                <small>{fact.quote}</small>
              </p>
            ))}
          </div>
        );
      })}
    </>
  );
}

export function ClaimDetail({
  id,
  officer,
  setOfficer,
  refreshQueue,
}: {
  id: string;
  officer: string;
  setOfficer: (id: string) => void;
  refreshQueue: () => void;
}) {
  const [assigning, assign] = useState(false);
  const [message, notify] = useState<{ text: string; success: boolean }>();
  const [claim, setClaim] = useState<Detail>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  const [panel, setPanel] = useState("pricing");

  const [current, setCurrent] = useState(1);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        if (!/^[\w.%-]+$/.test(id) || /^\.+$/.test(id)) throw Error();
        const response = await fetch("/api/claims/" + id + "/details", {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) {
          setError(
            response.status === 404
              ? "Claim not found"
              : "Could not load claim",
          );
          return;
        }
        const data: Detail = await response.json();
        if (controller.signal.aborted) return;
        setClaim(data);
        if (["processing", "queued"].includes(data.status))
          timer = window.setTimeout(load, 2000);
      } catch {
        if (!controller.signal.aborted) setError("Could not load claim");
      }
    }
    load();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [id, attempt]);

  function select(page: number) {
    setCurrent(page);
    if (window.matchMedia("(max-width: 840px)").matches)
      document.querySelector(".viewer")?.scrollIntoView();
  }
  return (
    <main className="wrap detail">
      <a href="#queue">
        <ArrowLeft size={16} />
        Claims queue
      </a>
      {error ? (
        <div role="alert">
          {error}
          <button
            onClick={() => {
              setError("");
              retry(attempt + 1);
            }}
          >
            Retry
          </button>
        </div>
      ) : !claim ? (
        <div role="status">Loading claim…</div>
      ) : (
        <>
          <div className="identity">
            <div className="patientHeading">
              <h1>{claim.patient_name || claim.claim_id}</h1>
              <span className={"badge " + claim.review_status}>
                {label(
                  claim.review_status === "pending"
                    ? claim.status
                    : claim.review_status,
                )}
              </span>
            </div>
            <div className="claimButtons">
              {claim.owner ? (
                <span className="ownerLabel">Owner · {claim.owner}</span>
              ) : (
                (!claim.final_decision || claim.result?.review?.officer) && (
                  <button
                    className="actionTrigger"
                    onClick={() => {
                      notify(undefined);
                      assign(true);
                    }}
                  >
                    Assign to me
                  </button>
                )
              )}
              <button
                className="refresh actionTrigger"
                disabled={!claim.owner || claim.status !== "ready"}
                title={claim.owner ? undefined : "Assign this claim first"}
                popoverTarget="officerActions"
              >
                <ClipboardCheck size={17} />
                Officer actions
              </button>
            </div>
          </div>
          {assigning && (
            <AssignClaim
              claimID={claim.claim_id}
              requiredOfficer={
                claim.final_decision ? claim.result?.review?.officer : undefined
              }
              officer={officer}
              cancel={() => assign(false)}
              finish={(text, owner) => {
                if (owner) {
                  setOfficer(owner);
                  setClaim({ ...claim, owner });
                }
                assign(false);
                notify({ text, success: !!owner });
                retry((n) => n + 1);
                refreshQueue();
              }}
            />
          )}
          {message && (
            <div
              className={"assignmentNotice" + (message.success ? "" : " info")}
              role="status"
            >
              {message.success ? <CircleCheck size={19} /> : <Info size={19} />}
              <span>{message.text}</span>
              <button
                aria-label="Dismiss assignment message"
                onClick={() => notify(undefined)}
              >
                Dismiss
              </button>
            </div>
          )}
          <aside
            id="officerActions"
            popover="auto"
            aria-label="Officer actions"
          >
            <div className="actionTitle">
              <div>
                <b>Officer actions</b>
                <small>
                  {claim.patient_name} · {claim.claim_id}
                </small>
              </div>
              <button
                aria-label="Close officer actions"
                popoverTarget="officerActions"
                popoverTargetAction="hide"
              >
                <X size={18} />
              </button>
            </div>
            {claim.owner && (
              <OfficerActions
                key={claim.revision}
                claim={claim}
                officer={officer}
                setOfficer={setOfficer}
                select={select}
                reload={() => {
                  retry((n) => n + 1);
                  refreshQueue();
                }}
              />
            )}
          </aside>
          <div className="meta">
            {[
              claim.claim_id,
              claim.policy_number,
              claim.hospital_name,
              claim.claim_type && label(claim.claim_type),
              claim.total_billed != null &&
                money(claim.total_billed) + " billed",
            ]
              .filter(Boolean)
              .join("   ·   ")}
          </div>
          {claim.status !== "ready" && (
            <ProcessingStatus
              claim={claim}
              officer={officer}
              reload={() => {
                retry((n) => n + 1);
                refreshQueue();
              }}
            />
          )}
          <div className="split">
            <DocumentViewer
              pages={claim.pages}
              observations={claim.result?.extraction?.pages ?? []}
              current={current}
              select={select}
            />
            <section className="facts">
              <nav className="panels" aria-label="Claim information">
                <button
                  aria-pressed={panel === "pricing"}
                  onClick={() => setPanel("pricing")}
                >
                  Adjudication{" "}
                  {claim.fraud_flags.length > 0 && (
                    <span>{claim.fraud_flags.length}</span>
                  )}
                </button>
                <button
                  aria-pressed={panel === "fields"}
                  onClick={() => setPanel("fields")}
                >
                  Extracted fields
                </button>
                <button
                  aria-pressed={panel === "history"}
                  onClick={() => setPanel("history")}
                >
                  Audit trail
                </button>
              </nav>
              {panel === "history" ? (
                <AuditTrail
                  key={claim.revision + "-" + claim.owner}
                  id={claim.claim_id}
                />
              ) : panel === "pricing" ? (
                <Adjudication claim={claim} select={select} />
              ) : (
                <Fields claim={claim} current={current} select={select} />
              )}
            </section>
          </div>
        </>
      )}
    </main>
  );
}
