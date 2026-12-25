import { UserPlus } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";

export const validOfficerID = /^[A-Za-z0-9_-]{1,64}$/;

type Props = {
  claimID: string;
  requiredOfficer?: string;
  officer: string;
  cancel: () => void;
  finish: (message: string, assigned?: string) => void;
};

export function AssignClaim({
  claimID,
  officer,
  cancel,
  finish,
  requiredOfficer,
}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [id, setID] = useState(officer);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const valid =
    validOfficerID.test(id.trim()) &&
    (!requiredOfficer || id.trim() === requiredOfficer);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  async function assign(event: FormEvent) {
    event.preventDefault();
    const owner = id.trim();
    if (busy || !valid) return;
    setBusy(true);
    try {
      const response = await fetch(
        "/api/claims/" + encodeURIComponent(claimID) + "/owner",
        {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            "X-Officer-ID": owner,
          },
          body: JSON.stringify({ owner, expected_owner: null }),
        },
      );
      if (response.status === 409) {
        finish("Assignment changed for " + claimID + ". Refreshing the claim.");
        return;
      }
      if (!response.ok) throw Error();
      finish(claimID + " assigned to " + owner + ".", owner);
    } catch {
      setError(
        "Could not confirm assignment. Refresh the claim before retrying.",
      );
      setBusy(false);
    }
  }
  return (
    <dialog
      className="assignDialog"
      ref={dialog}
      aria-labelledby="assignmentTitle"
      onCancel={(e) => {
        if (busy) e.preventDefault();
        else cancel();
      }}
    >
      <form onSubmit={assign}>
        <span className="dialogIcon">
          <UserPlus size={22} />
        </span>
        <h2 id="assignmentTitle">Assign claim to me</h2>
        <p>
          Confirm your officer ID to take ownership of <b>{claimID}</b>.
        </p>
        <label>
          My officer ID
          <input
            autoFocus
            required
            autoComplete="off"
            maxLength={64}
            value={id}
            disabled={busy}
            onChange={(e) => setID(e.target.value)}
          />
        </label>
        {id && !validOfficerID.test(id.trim()) && (
          <small>Use letters, digits, underscores or hyphens.</small>
        )}
        {requiredOfficer && (
          <small>
            Only the final reviewer ({requiredOfficer}) can claim this decision.
          </small>
        )}
        {error && <p role="alert">{error}</p>}
        <div>
          <button type="button" disabled={busy} onClick={cancel}>
            Cancel
          </button>
          <button className="refresh" disabled={busy || !valid || !!error}>
            {busy ? "Assigning…" : "Confirm assignment"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
