import { Fragment, useState } from "react";
import {
  ChevronRight,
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
    Owner: c.owner ?? "Unassigned",
    Type: c.claim_type ? label(c.claim_type) : "Unknown",
    Network:
      c.network == null
        ? "Unknown"
        : c.network
          ? "In network"
          : "Out of network",
    Admission: c.admission_date,
    Pages: c.page_count,
    Processing: label(c.status),
    "Provisional payable": money(c.payable_amount),
    "Final payable": money(c.final_payable_amount),
    "Fraud signals": c.fraud_flags.map(label).join(", ") || "None recorded",
    ...(c.error ? { Error: c.error } : {}),
  };
  return (
    <dl>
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
        <button onClick={() => onSort(key)}>
          {title}
          <Icon size={14} />
        </button>
      </th>
    );
  }
  return (
    <div className="scroll">
      <table>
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
                      {id}
                    </button>
                    <small>{c.policy_number}</small>
                  </td>
                  <td>
                    <b>{c.patient_name || "—"}</b>
                    <small>{c.hospital_name || "—"}</small>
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
