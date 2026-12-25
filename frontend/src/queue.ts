import { useEffect, useState } from "react";

export type Claim = {
  claim_id: string;
  policy_number: string;
  owner: string | null;
  status: string;
  review_status: string;
  patient_name: string | null;
  hospital_name: string | null;
  created_at: string;
  admission_date: string | null;
  total_billed: number | null;
  payable_amount: number | null;
  final_decision: string | null;
  final_payable_amount: number | null;
  claim_type: string | null;
  network: boolean | null;
  fraud_flags: string[];
  page_count: number;
  error: string | null;
};
export type Metrics = Record<
  | "ready"
  | "failed"
  | "approved"
  | "overridden"
  | "evidence_requested"
  | "timed_ready"
  | "total"
  | "needs_review"
  | "awaiting_approval"
  | "flagged"
  | "queued"
  | "processing",
  number
> &
  Record<
    | "override_rate"
    | "mean_final_turnaround_seconds"
    | "mean_queue_seconds"
    | "mean_processing_seconds"
    | "mean_turnaround_seconds"
    | "median_turnaround_seconds"
    | "p95_turnaround_seconds"
    | "oldest_queued_seconds",
    number | null
  >;
type Page = { items: Claim[]; total: number; page: number };
export const pageSize = 10;
const endpoint = "/api/claims";
export async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(endpoint + path, { signal, cache: "no-store" });
  if (!response.ok) throw new Error("Queue unavailable");
  return response.json();
}

export function useQueue(query: string) {
  const [data, setData] = useState<{
    query: string;
    page: Page;
    metrics: Metrics;
    updated: Date;
  }>();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(true);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number;
    async function load() {
      setBusy(true);
      let delay = 30000;
      try {
        const [page, metrics] = await Promise.all([
          read<Page>("?" + query, signal),
          read<Metrics>("/metrics/summary", signal),
        ]);
        if (signal.aborted) return;
        setData({ query, page, metrics, updated: new Date() });
        setError(false);
        if (metrics.queued + metrics.processing > 0) delay = 2000;
      } catch {
        if (!signal.aborted) setError(true);
      } finally {
        if (!signal.aborted) {
          setBusy(false);
          timer = window.setTimeout(load, delay);
        }
      }
    }
    setError(false);
    timer = window.setTimeout(load, 220);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [query, version]);
  return {
    page: data?.query === query ? data.page : undefined,
    metrics: data?.metrics,
    updated: data?.updated,
    error,
    busy,
    refresh: () => setVersion((v) => v + 1),
  };
}
