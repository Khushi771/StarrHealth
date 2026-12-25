import { useState } from "react";
import type { Detail } from "./ClaimDetail";
import { label } from "./format";

const fields = {
  page: [
    "patient_name",
    "hospital_name",
    "bill_number",
    "admission_date",
    "discharge_date",
    "diagnosis",
    "procedure",
    "age",
    "total_billed",
    "room_type",
    "days",
    "daily_room_rent",
    "stay_label",
  ],
  line: ["description", "amount", "category"],
  eligibility: [
    "illness_onset",
    "continuous_from",
    "admission_time",
    "discharge_time",
    "eyes",
    "stay_hours",
    "accident",
    "cosmetic_treatment",
    "self_inflicted",
    "outside_india",
  ],
};
const categories = [
  "room_rent",
  "nursing",
  "doctor",
  "surgeon",
  "anaesthetist",
  "ot",
  "pharmacy",
  "diagnostics",
  "implants",
  "consumables",
  "non_payable",
  "other",
];
type Target = keyof typeof fields;
export function Correction({
  claim,
  select,
}: {
  claim: Detail;
  select: (page: number) => void;
}) {
  const packet = claim.result!.extraction!;
  const [target, setTarget] = useState<Target>("page");
  const [index, setIndex] = useState(1);
  const [field, setField] = useState(fields.page[0]);
  const [clear, setClear] = useState(false);
  const line = target === "line";
  const eligibility = target === "eligibility";
  const page = packet.pages[index - 1];
  const row = line ? packet.lines[index - 1] : page;
  const fact = page?.eligibility?.find((f) => f.field === field);
  const before = eligibility ? fact?.value : Reflect.get(row, field);
  const choices =
    field === "category"
      ? categories
      : field === "eyes"
        ? ["1", "2"]
        : [
              "accident",
              "cosmetic_treatment",
              "self_inflicted",
              "outside_india",
            ].includes(field)
          ? ["true", "false"]
          : null;
  const integer = ["days", "age"].includes(field);
  const numeric =
    integer ||
    ["amount", "total_billed", "daily_room_rent", "stay_hours"].includes(field);
  const type = numeric
    ? "number"
    : field.endsWith("_time")
      ? "time"
      : field.endsWith("_date") ||
          ["illness_onset", "continuous_from"].includes(field)
        ? "date"
        : "text";
  function choose(kind: Target, n: number) {
    setTarget(kind);
    setIndex(n);
    setClear(false);
    if (kind !== target) setField(fields[kind][0]);
    select(kind === "line" ? packet.lines[n - 1].page : n);
  }
  return (
    <>
      <label>
        Correction type
        <select
          name="target"
          value={target}
          onChange={(e) => choose(e.target.value as Target, 1)}
        >
          <option value="page">Document field</option>
          <option value="line" disabled={!packet.lines.length}>
            Bill item
          </option>
          <option value="eligibility">Eligibility evidence</option>
        </select>
      </label>
      <label>
        Source
        <select
          name="index"
          value={index}
          onChange={(e) => choose(target, Number(e.target.value))}
        >
          {line
            ? packet.lines.map((l, i) => (
                <option key={i} value={i + 1}>
                  {i + 1}. {l.description} · p. {l.page}
                </option>
              ))
            : packet.pages.map((p) => (
                <option
                  key={p.page_number}
                  value={p.page_number}
                  disabled={!!p.duplicate_of}
                >
                  Page {p.page_number} · {label(p.document_type)}
                  {p.duplicate_of ? " (duplicate)" : ""}
                </option>
              ))}
        </select>
      </label>
      <button
        type="button"
        className="source"
        popoverTarget="officerActions"
        popoverTargetAction="hide"
        onClick={() => select(line ? packet.lines[index - 1].page : index)}
      >
        View source
      </button>
      <label>
        Field
        <select
          name="field"
          value={field}
          onChange={(e) => {
            setField(e.target.value);
            setClear(false);
          }}
        >
          {fields[target].map((f) => (
            <option key={f} value={f}>
              {label(f)}
            </option>
          ))}
        </select>
      </label>
      <div key={[target, index, field].join(":")}>
        <p>Current value · {before ?? "Not recorded"}</p>
        {!clear && (
          <label>
            New value
            {choices ? (
              <select name="value" required defaultValue="">
                <option value="">Choose value</option>
                {choices.map((c) => (
                  <option key={c} value={c}>
                    {label(c)}
                  </option>
                ))}
              </select>
            ) : (
              <input
                name="value"
                required
                type={type}
                min={numeric ? 0 : undefined}
                step={integer ? 1 : numeric ? 0.01 : undefined}
                maxLength={eligibility ? 80 : 500}
              />
            )}
          </label>
        )}
        {eligibility ? (
          <label>
            Supporting quote
            <textarea
              required
              name="quote"
              maxLength={500}
              defaultValue={fact?.quote}
            />
          </label>
        ) : (
          before != null &&
          (!line || field === "amount") && (
            <label className="check">
              <input
                type="checkbox"
                checked={clear}
                onChange={(e) => setClear(e.target.checked)}
              />
              Clear value
            </label>
          )
        )}
      </div>
    </>
  );
}
