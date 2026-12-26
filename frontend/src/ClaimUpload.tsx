import { useEffect, useRef, useState, type FormEvent } from "react";
import { CloudUpload, FileText, LoaderCircle, X } from "lucide-react";
import "./upload.css";

const maxFiles = 40;
const maxBytes = 12 * 1024 * 1024;
const identifier = /^[A-Za-z0-9_-]{1,64}$/;
const accept = ".pdf,.jpg,.jpeg,.png";

function validateFiles(files: File[]) {
  if (!files.length) return "Add at least one document.";
  if (files.length > maxFiles) return "A claim can have at most 40 pages.";
  if (
    files.some((file) => !/\.(pdf|jpe?g|png)$/i.test(file.name) || !file.size)
  )
    return "Choose non-empty PDF, JPEG or PNG files.";
  if (files.reduce((sum, file) => sum + file.size, 0) > maxBytes)
    return "The combined file size exceeds 12 MiB.";
}

export function ClaimUpload({
  close,
  refresh,
}: {
  close: () => void;
  refresh: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  function add(list: FileList | null) {
    if (!list?.length || busy) return;
    const next = [...files, ...Array.from(list)];
    const issue = validateFiles(next);
    setError(issue ?? "");
    if (!issue) setFiles(next);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const body = new FormData(event.currentTarget);
    for (const key of ["claim_id", "policy_number"]) {
      const value = String(body.get(key) ?? "").trim();
      if (!identifier.test(value)) {
        setError(
          "Claim ID and policy number each need 1–64 letters, digits, underscores or hyphens.",
        );
        return;
      }
      body.set(key, value);
    }
    const issue = validateFiles(files);
    if (issue) return setError(issue);
    if (!body.get("network")) body.delete("network");
    files.forEach((file) => body.append("files", file));
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/claims/upload", {
        method: "POST",
        body,
      });
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        setError(
          response.status === 413
            ? "The packet exceeds 40 pages or 12 MiB after rendering."
            : typeof problem?.detail === "string"
              ? problem.detail
              : "Upload failed. Check the documents and try again.",
        );
        return;
      }
      refresh();
      if (dialog.current?.open) {
        location.hash = "#claim/" + body.get("claim_id");
        close();
      }
    } catch {
      setError(
        "Could not confirm the upload. Retry with the same claim ID and documents.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      className="confirmation uploadDialog"
      ref={dialog}
      aria-labelledby="uploadTitle"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) close();
      }}
    >
      <form onSubmit={submit} noValidate>
        <div className="dialogTop">
          <h2 id="uploadTitle">Upload claim</h2>
          <button
            type="button"
            aria-label="Close upload"
            className="dismiss"
            disabled={busy}
            onClick={close}
          >
            <X size={18} />
          </button>
        </div>
        <p>
          Use synthetic documents only. Pages are sent to Gemini for extraction.
        </p>
        <fieldset disabled={busy}>
          <label>
            Claim ID
            <input
              required
              name="claim_id"
              placeholder="e.g. CLM061"
              autoComplete="off"
            />
          </label>
          <label>
            Policy number
            <input
              required
              name="policy_number"
              placeholder="e.g. STH2400074"
              autoComplete="off"
            />
          </label>
          <label>
            Hospital network
            <select name="network" defaultValue="">
              <option value="">Unknown · Check hospital directory</option>
              <option value="true">In network</option>
              <option value="false">Out of network</option>
            </select>
          </label>
          <input
            type="file"
            hidden
            multiple
            accept={accept}
            ref={picker}
            onChange={(event) => {
              add(event.currentTarget.files);
              event.currentTarget.value = "";
            }}
          />
          <button
            type="button"
            className="dropFiles"
            data-over={dragging}
            onClick={() => picker.current?.click()}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              add(event.dataTransfer.files);
            }}
          >
            <CloudUpload size={29} />
            <span>
              Drop documents here or <u>browse files</u>
            </span>
            <small>PDF, JPEG or PNG · Up to 40 pages and 12 MiB</small>
          </button>
          {files.length > 0 && (
            <ol className="uploadFiles">
              {files.map((file, i) => (
                <li key={i}>
                  <FileText size={17} />
                  <span>{file.name}</span>
                  <small>{Math.ceil(file.size / 1024)} KiB</small>
                  <button
                    type="button"
                    aria-label={"Remove " + file.name}
                    onClick={() => {
                      setFiles(files.filter((_, n) => n !== i));
                      setError("");
                    }}
                  >
                    <X size={16} />
                  </button>
                </li>
              ))}
            </ol>
          )}
        </fieldset>
        {error && (
          <div className="uploadError" role="alert">
            {error}
          </div>
        )}
        <div className="dialogButtons">
          <small aria-live="polite">
            {files.length} {files.length === 1 ? "file" : "files"} selected
          </small>
          <button type="button" disabled={busy} onClick={close}>
            Cancel
          </button>
          <button className="refresh" disabled={busy || !files.length}>
            {busy ? (
              <>
                <LoaderCircle className="spin" size={16} /> Uploading…
              </>
            ) : (
              "Upload and process"
            )}
          </button>
        </div>
      </form>
    </dialog>
  );
}
