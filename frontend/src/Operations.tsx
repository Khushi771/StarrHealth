import { useState, useEffect } from "react";
import { read, type Metrics } from "./queue";
import { Layers, CircleCheck, Flag, Percent, RefreshCw } from "lucide-react";

const metricIcons = [Layers, CircleCheck, Flag, Percent];
type Officer = {
  actor_id: string | null;
  actions: number;
  claims: number;
  accepted: number;
  overrides: number;
  corrections: number;
  requests: number;
  active_seconds: number | null;
  timed: number;
};
function duration(seconds: number | null) {
  if (seconds == null) return "—";
  const n = Math.round(seconds);
  if (seconds > 0 && n === 0) return "<1s";
  if (n < 60) return n + "s";
  if (n < 3600) return Math.floor(n / 60) + "m " + (n % 60) + "s";
  return Math.floor(n / 3600) + "h " + Math.floor((n % 3600) / 60) + "m";
}
function Activity({ updated }: { updated?: Date }) {
  const [rows, setRows] = useState<Officer[]>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    read<Officer[]>("/metrics/officers", controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setRows(data);
          setFailed(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [updated]);
  return (
    <section>
      <h2>Officer activity</h2>
      {failed ? (
        <p role="alert">Officer activity unavailable. Refresh to retry.</p>
      ) : !rows ? (
        <p>Loading activity…</p>
      ) : !rows.length ? (
        <p>No officer actions recorded yet.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Officer ID",
                  "Claims",
                  "Actions",
                  "Accepted",
                  "Overrides",
                  "Corrections",
                  "Evidence requests",
                  "Timed actions",
                  "Active time",
                ].map((key) => (
                  <th key={key}>{key}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => (
                <tr key={o.actor_id ?? ""}>
                  <td>{o.actor_id ?? "Unattributed"}</td>
                  <td>{o.claims}</td>
                  <td>{o.actions}</td>
                  <td>{o.accepted}</td>
                  <td>{o.overrides}</td>
                  <td>{o.corrections}</td>
                  <td>{o.requests}</td>
                  <td>{o.timed}</td>
                  <td>{duration(o.active_seconds)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p>
        Grouped by self-reported officer ID. Active time estimates focused
        review for saved actions and pauses after one minute of inactivity.
        Claims can appear under multiple officers.
      </p>
    </section>
  );
}

export function Operations({
  metrics: m,
  busy,
  error,
  refresh,
  updated,
}: {
  metrics?: Metrics;
  busy: boolean;
  error: boolean;
  refresh: () => void;
  updated?: Date;
}) {
  return (
    <main className="wrap operations">
      <div className="heading">
        <h1>Operations</h1>
        <button className="refresh" onClick={refresh} disabled={busy}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>
      <p>
        All claims · All time{" "}
        {updated && " · Updated " + updated.toLocaleTimeString("en-IN")}
      </p>
      {error && (
        <p role="alert">
          Refresh failed. Any displayed totals are from the last successful
          update.
        </p>
      )}
      {!m && !error && <p>Loading metrics…</p>}
      {m && (
        <>
          <div className="kpis">
            {Object.entries({
              "Total claims": m.total,
              "Final decisions": m.approved + m.overridden,
              "Flagged claims": m.flagged,
              "Override rate":
                m.override_rate == null
                  ? "—"
                  : (100 * m.override_rate).toFixed(1) + "%",
            }).map(([name, value], index) => {
              const Icon = metricIcons[index];
              return (
                <section key={name}>
                  <span aria-hidden="true">
                    <Icon size={21} />
                  </span>
                  {name}
                  <b>{value}</b>
                </section>
              );
            })}
          </div>
          <div className="opGrid">
            <section>
              <h2>Claim status</h2>
              {Object.entries({
                Queued: m.queued,
                Processing: m.processing,
                Failed: m.failed,
                "Needs review": m.needs_review,
                "Awaiting approval": m.awaiting_approval,
                "Evidence requested": m.evidence_requested,
                Accepted: m.approved,
                Overridden: m.overridden,
              }).map(([name, count]) => (
                <div className="barRow" key={name}>
                  {name}
                  <progress
                    aria-label={name}
                    value={count}
                    max={m.total || 1}
                  />
                  <b>{count}</b>
                </div>
              ))}
              <p>
                Override rate uses finalized claims only. Flags can overlap any
                status.
              </p>
            </section>
            <section>
              <h2>Turnaround</h2>
              {Object.entries({
                "Oldest queued claim": m.oldest_queued_seconds,
                "Mean queue wait": m.mean_queue_seconds,
                "Mean processing": m.mean_processing_seconds,
                "Mean to recommendation": m.mean_turnaround_seconds,
                "Median to recommendation": m.median_turnaround_seconds,
                "95th percentile to recommendation": m.p95_turnaround_seconds,
                "Mean to officer decision": m.mean_final_turnaround_seconds,
              }).map(([name, time]) => (
                <div className="timeRow" key={name}>
                  {name}
                  <b>{duration(time)}</b>
                </div>
              ))}
              <p>
                {m.timed_ready} of {m.ready} ready claims have turnaround data.
                Times to recommendation and officer decision start at intake. A
                dash means no measurement.
              </p>
            </section>
          </div>
        </>
      )}
      <Activity updated={updated} />
    </main>
  );
}
