import { useState, useEffect } from "react";
import { read } from "./queue";
import { label, money } from "./format";
import type { Detail } from "./ClaimDetail";

type State = Record<string, unknown> | null;
type Event = {
  event_id: number;
  event_type: string;
  occurred_at: string;
  actor_type: string;
  actor_id: string | null;
  reason: string;
  attempt: number;
  before_state: State;
  after_state: State;
};
type History = {
  events: Event[];
  correlation_id: string;
  next_after: number | null;
};
type Snapshot = { result: Detail["result"] };
function eventTitle(event: Event) {
  const state = event.after_state;
  if (event.event_type === "core_queued" && state?.check_only)
    return "Status recheck queued";
  if (event.event_type !== "core_processing" || !state)
    return label(event.event_type);
  if (event.before_state?.state !== "processing") return "Checking core status";
  if (state.reference) return "Core reference saved";
  if (state.sends) return "Preparing decision submission";
  return label(event.event_type);
}

function value(key: string, v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "object") return JSON.stringify(v, null, 2);
  if (["payable_amount", "final_amount"].includes(key)) return money(String(v));
  return String(v);
}
function field(snapshot: Snapshot, path: string) {
  const [target, num, key] = path.split(/[:.]/);
  const packet = snapshot.result?.extraction;
  const i = Number(num) - 1;
  const page = packet?.pages?.[i];
  if (target === "eligibility")
    return page?.eligibility?.find((item) => item.field === key);
  const row = target === "line" ? packet?.lines?.[i] : page;
  return row && Reflect.get(row, key);
}
function Corrections({ url, event }: { url: string; event: Event }) {
  const [pair, setPair] = useState<Snapshot[]>();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const fields = event.after_state?.changed_fields;
  if (!Array.isArray(fields) || !fields.length) return null;
  async function compare() {
    setBusy(true);
    setError(false);
    try {
      const controller = new AbortController();
      setPair(
        await Promise.all(
          [event.before_state, event.after_state].map((s) =>
            read<Snapshot>(
              url + "/revisions/" + s?.revision,
              controller.signal,
            ),
          ),
        ),
      );
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {pair ? (
        fields.map((path) => (
          <div key={path} className="delta">
            <b>{path}</b>
            {value("", field(pair[0], path))} →{" "}
            {value("", field(pair[1], path))}
          </div>
        ))
      ) : (
        <button disabled={busy} onClick={compare}>
          {error ? "Retry comparison" : "Compare corrected values"}
        </button>
      )}
    </>
  );
}
function Changes({ event }: { event: Event }) {
  const before = event.before_state ?? {},
    after = event.after_state ?? {};
  const keys = [
    ...new Set([...Object.keys(before), ...Object.keys(after)]),
  ].filter((k) => before[k] != null || after[k] != null);
  if (!keys.length) return null;
  return (
    <details>
      <summary>Event details</summary>
      {keys.map((k) => (
        <div key={k} className="delta">
          <b>{label(k)}</b>
          {k in before && <div>Before · {value(k, before[k])}</div>}
          {k in after && <div>After · {value(k, after[k])}</div>}
        </div>
      ))}
    </details>
  );
}
export function AuditTrail({ id }: { id: string }) {
  const [data, setData] = useState<History>();
  const [cursor, setCursor] = useState(0);
  const [version, retry] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);
  const [filter, setFilter] = useState("all");
  const url = "/" + encodeURIComponent(id);
  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError(false);
    read<History>(url + "/audit?after=" + cursor, controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        setData((last) =>
          cursor && last
            ? { ...page, events: [...last.events, ...page.events] }
            : page,
        );
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [url, cursor, version]);
  const events =
    data?.events.filter(
      (e) =>
        filter === "all" ||
        (filter === "officer") === (e.actor_type === "officer"),
    ) ?? [];
  return (
    <div className="history">
      <div className="value">
        <select
          aria-label="Filter loaded events"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="all">All events</option>
          <option value="officer">Officer events</option>
          <option value="system">Automated events</option>
        </select>
        <button
          disabled={busy}
          onClick={() => {
            setCursor(0);
            retry((v) => v + 1);
          }}
        >
          Refresh history
        </button>
      </div>
      {data && <small>Correlation ID · {data.correlation_id}</small>}
      {error && (
        <p role="alert">
          Could not load history.
          <button onClick={() => retry((v) => v + 1)}>Retry</button>
        </p>
      )}
      {data && !events.length && (
        <p>
          {data.events.length
            ? "No matching events in loaded history."
            : "No audit events recorded. Older claims may predate audit logging."}
        </p>
      )}
      <ol>
        {events.map((e) => (
          <li
            key={e.event_id}
            className={e.actor_type === "officer" ? "human" : ""}
          >
            <b>{eventTitle(e)}</b>
            <small>
              #{e.event_id} ·{" "}
              {new Date(e.occurred_at)
                .toISOString()
                .replace("T", " ")
                .replace("Z", " UTC")}
            </small>
            <small>
              {label(e.actor_type)}
              {e.actor_id !== e.actor_type
                ? " · " + (e.actor_id ?? "Unattributed")
                : ""}{" "}
              {e.event_type.startsWith("core_")
                ? e.after_state?.attempts
                  ? "· Core attempt " + e.after_state.attempts
                  : ""
                : "· Attempt " + e.attempt}
            </small>
            {e.event_type === "core_processing" &&
            e.reason === "Core submission processing" ? null : (
              <p>{e.reason}</p>
            )}
            <Corrections url={url} event={e} />
            <Changes event={e} />
          </li>
        ))}
      </ol>
      {busy ? (
        <p role="status">Loading history…</p>
      ) : (
        !error &&
        data?.next_after != null && (
          <button onClick={() => setCursor(data.next_after!)}>
            Load more events
          </button>
        )
      )}
    </div>
  );
}
