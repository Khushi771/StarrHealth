import { useEffect, useState } from "react";
import { label, money } from "./format";

type Receipt = {
  state: string;
  attempts: number;
  reference: string | null;
  request_id: string;
  error: string | null;
  observed?: { amount: string; status: string; reference: string };
};
export function Submission({
  url,
  allowed,
  send,
}: {
  url: string;
  allowed: boolean;
  send: (path: string) => Promise<void>;
}) {
  const [receipt, setReceipt] = useState<Receipt | null>();
  const [error, setError] = useState(false);
  const [version, refresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function check() {
      try {
        const response = await fetch(url + "/submission", {
          signal: controller.signal,
          cache: "no-store",
        });
        if (response.status === 404) {
          setReceipt(null);
          return;
        }
        if (!response.ok) throw Error();
        const data: Receipt = await response.json();
        if (controller.signal.aborted) return;
        setReceipt(data);
        if (["queued", "retry", "processing"].includes(data.state))
          timer = window.setTimeout(check, 2000);
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }
    check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [url, version]);
  function reload() {
    setReceipt(undefined);
    setError(false);
    refresh((v) => v + 1);
  }
  async function submit(path: string) {
    await send(path);
    reload();
  }
  if (error)
    return (
      <button type="button" onClick={reload}>
        Retry status check
      </button>
    );
  if (receipt === undefined) return <p>Checking core status…</p>;
  if (!receipt)
    return (
      <>
        <p>
          No submission recorded. Sending queues the locked decision for the
          SOAP core.
        </p>
        <button
          type="button"
          className="refresh"
          disabled={!allowed}
          onClick={() => submit("submission")}
        >
          Submit to core
        </button>
      </>
    );
  return (
    <div aria-live="polite">
      <b>Core · {label(receipt.state)}</b>
      <p>
        Attempts {receipt.attempts} · Reference {receipt.reference ?? "pending"}
      </p>
      <small>Request {receipt.request_id}</small>
      {receipt.observed && (
        <p>
          Last observed · {receipt.observed.reference} ·{" "}
          {receipt.observed.status} · {money(receipt.observed.amount)}
        </p>
      )}
      {receipt.error && (
        <p className="warning">{label(receipt.error.toLowerCase())}</p>
      )}
      {["failed", "conflict", "reconciled"].includes(receipt.state) && (
        <button
          type="button"
          disabled={!allowed}
          onClick={() => submit("submission/reconcile")}
        >
          Recheck status only
        </button>
      )}
    </div>
  );
}
