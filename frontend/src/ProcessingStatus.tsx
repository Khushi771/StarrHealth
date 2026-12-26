import { useState } from "react";
import { CircleAlert, CircleCheck, LoaderCircle, RotateCw } from "lucide-react";
import type { Detail } from "./ClaimDetail";
import { label } from "./format";

export function ProcessingStatus({
  claim,
  officer,
  reload,
}: {
  claim: Detail;
  officer: string;
  reload: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const failed = claim.status === "failed";
  async function retry() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/claims/" + claim.claim_id + "/retry", {
        method: "POST",
        headers: officer ? { "X-Officer-ID": officer } : {},
      });
      if (response.ok || response.status === 409) reload();
      else setError("Could not restart processing. Please try again.");
    } catch {
      setError("Connection lost. Check the claim status before retrying.");
    } finally {
      setBusy(false);
    }
  }
  const steps = [
    ["policy", "Policy lookup"],
    ["extraction", "Document extraction"],
  ];
  return (
    <div className="processingStatus" role="status">
      {failed ? (
        <CircleAlert size={25} color="#b54708" />
      ) : (
        <LoaderCircle size={25} className="spin" />
      )}
      <div>
        <b>
          {failed
            ? "Processing failed"
            : claim.status === "queued"
              ? "Queued for processing"
              : "Processing claim"}
        </b>
        <p>
          {failed
            ? label(claim.error || "Unknown error")
            : "This page updates automatically. You can also return to the queue."}
        </p>
        <div className="stepList">
          <span>
            <CircleCheck size={15} />
            {claim.page_count} {claim.page_count === 1 ? "page" : "pages"}{" "}
            uploaded
          </span>
          {steps.map(
            ([key, title]) =>
              claim.saved_steps?.includes(key) && (
                <span key={key}>
                  <CircleCheck size={15} />
                  {title}
                </span>
              ),
          )}
        </div>
        {error && (
          <div role="alert" className="uploadError">
            {error}
          </div>
        )}
      </div>
      {failed && (
        <button disabled={busy} onClick={retry}>
          <RotateCw size={15} /> {busy ? "Retrying…" : "Retry processing"}
        </button>
      )}
    </div>
  );
}
