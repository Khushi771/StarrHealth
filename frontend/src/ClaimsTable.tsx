import { Fragment, useState } from "react";
import {
  ChevronRight,
  ChevronDown,
  Flag,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
} from "lucide-react";
import type { Claim } from "./queue";

import { label, money } from "./format";
function age(date: string) {
  const minutes = Math.max(
    0,
    Math.floor((Date.now() - Date.parse(date)) / 60000),
  );
  if (minutes < 1) return "Just now";
  if (minutes < 60) return minutes + "m ago";
  return minutes < 1440
    ? Math.floor(minutes / 60) + "h ago"
    : Math.floor(minutes / 1440) + "d ago";
}
function Summary({ claim: c }: { claim: Claim }) {
  const fields = {
    ...(c.claim_type === "inpatient" || c.claim_type === "daycare"
      ? { Type: label(c.claim_type) }
      : {}),
    ...(c.network != null
      ? { Network: c.network ? "In network" : "Out of network" }
      : {}),
    Admission: c.admission_date,
    Pages: c.page_count,
    Processing: label(c.status),
    ...(c.payable_amount != null
      ? { "Provisional payable": money(c.payable_amount) }
      : {}),
    ...(c.final_payable_amount != null
      ? { "Final payable": money(c.final_payable_amount) }
      : {}),
    "Fraud signals": c.fraud_flags.map(label).join(", ") || "None recorded",
    ...(c.error ? { Error: c.error } : {}),
  };
  return (
    <dl>
      <div>
        <dt>Owner</dt>
        <dd>{c.owner ?? "Unassigned"}</dd>
      </div>
      {Object.entries(fields).map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
export function ClaimsTable({
  items,
  sort,
  order,
  onSort,
}: {
  items: Claim[];
  sort: string;
  order: string;
  onSort: (key: string) => void;
}) {
  const [open, setOpen] = useState("");
  function heading(title: string, key: string) {
    const Icon =
      key !== sort ? ArrowUpDown : order === "asc" ? ArrowUp : ArrowDown;
    return (
      <th
        aria-sort={
          key !== sort ? "none" : order === "asc" ? "ascending" : "descending"
        }
      >
        <button aria-label={title} onClick={() => onSort(key)}>
          <span>{title}</span>
          <span className="shortSort">{title.split(/[ /]/)[0]}</span>
          <Icon size={14} />
        </button>
      </th>
    );
  }
  return (
    <div className="scroll">
      <table className="claimTable">
        <thead>
          <tr>
            {heading("Claim ID", "claim_id")}
            {heading("Patient / Hospital", "patient_name")}
            {heading("Billed amount", "total_billed")}
            <th>Review status</th>
            <th>Fraud flags</th>
            {heading("Received", "created_at")}
            <th aria-label="Expand" />
          </tr>
        </thead>
        <tbody>
          {items.map((c) => {
            const id = c.claim_id,
              expanded = open === id;
            const toggle = () => setOpen(expanded ? "" : id);
            const status =
              c.review_status === "pending" ? c.status : c.review_status;
            return (
              <Fragment key={id}>
                <tr className="claim" onClick={toggle}>
                  <td>
                    <button
                      aria-expanded={expanded}
                      onClick={(e) => {
                        e.stopPropagation();
                        toggle();
                      }}
                    >
                      <ChevronDown size={14} aria-hidden="true" />
                      {id}
                    </button>
                    <small>{c.policy_number}</small>
                  </td>
                  <td>
                    <div className="patientCell">
                      {c.patient_name && (
                        <span className="monogram" aria-hidden="true">
                          {c.patient_name
                            .trim()
                            .split(/\s+/)
                            .slice(0, 2)
                            .map((part) => part[0])
                            .join("")
                            .toUpperCase()}
                        </span>
                      )}
                      <div>
                        <b>{c.patient_name || "—"}</b>
                        <small>{c.hospital_name || "—"}</small>
                      </div>
                    </div>
                  </td>
                  <td>{money(c.total_billed)}</td>
                  <td>
                    <span className={"badge " + status}>{label(status)}</span>
                  </td>
                  <td>
                    {c.fraud_flags.length ? (
                      <span
                        className="flag"
                        title={c.fraud_flags.map(label).join(", ")}
                      >
                        <Flag size={14} fill="currentColor" />
                        {c.fraud_flags.length} flag
                        {c.fraud_flags.length > 1 ? "s" : ""}
                      </span>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td title={new Date(c.created_at).toLocaleString("en-IN")}>
                    {age(c.created_at)}
                  </td>
                  <td>
                    <a
                      className="openClaim"
                      href={"#claim/" + encodeURIComponent(id)}
                      aria-label={"Open " + id}
                      onClick={(e) => e.stopPropagation()}
                    >
                      Open <ChevronRight size={15} />
                    </a>
                  </td>
                </tr>
                {expanded && (
                  <tr>
                    <td colSpan={7}>
                      <Summary claim={c} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
