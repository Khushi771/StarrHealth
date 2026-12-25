import { useEffect, useRef, useState } from "react";
import { LockKeyhole, Send, Hospital, X } from "lucide-react";

type Confirmation = {
  kind: "decision" | "submission" | "network";
  title: string;
  action: string;
  description: string;
  rows: [string, string][];
};
type Pending = Confirmation & { resolve: (answer: boolean) => void };
const icons = { decision: LockKeyhole, submission: Send, network: Hospital };

function ConfirmationDialog({
  request,
  close,
}: {
  request: Pending;
  close: (answer: boolean) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const Icon = icons[request.kind];
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector<HTMLButtonElement>(".cancel")?.focus();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      className="confirmation"
      ref={ref}
      aria-labelledby="confirmTitle"
      aria-describedby="confirmDescription"
      onCancel={(e) => {
        e.preventDefault();
        close(false);
      }}
    >
      <div className="dialogTop">
        <span className="dialogIcon">
          <Icon size={22} />
        </span>
        <button
          type="button"
          className="dismiss"
          aria-label="Close confirmation"
          onClick={() => close(false)}
        >
          <X size={18} />
        </button>
      </div>
      <h2 id="confirmTitle">{request.title}</h2>
      <p id="confirmDescription">{request.description}</p>
      <div className="decisionSummary">
        {request.rows.map(([key, value]) => (
          <div key={key}>
            <span>{key}</span>
            <b>{value}</b>
          </div>
        ))}
      </div>
      <div className="dialogButtons">
        <button type="button" className="cancel" onClick={() => close(false)}>
          Cancel
        </button>
        <button type="button" className="refresh" onClick={() => close(true)}>
          {request.action}
        </button>
      </div>
    </dialog>
  );
}

export function useConfirmation() {
  const [request, setRequest] = useState<Pending>();
  function ask(options: Confirmation) {
    return new Promise<boolean>((resolve) =>
      setRequest({ ...options, resolve }),
    );
  }
  const dialog = request && (
    <ConfirmationDialog
      request={request}
      close={(yes) => {
        setRequest(undefined);
        request.resolve(yes);
      }}
    />
  );
  return { ask, dialog };
}
