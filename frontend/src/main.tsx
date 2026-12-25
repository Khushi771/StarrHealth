import { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  Layers,
  ClipboardList,
  Flag,
  Clock3,
  RefreshCw,
  Search,
  SlidersHorizontal,
  ChevronLeft,
  ChevronRight,
  UserRound,
  Inbox,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import { ClaimDetail } from "./ClaimDetail";
import { label } from "./format";
import { ClaimsTable } from "./ClaimsTable";
import { pageSize, useQueue } from "./queue";

const initial = {
  q: "",
  status: "",
  review_status: "",
  flagged: "",
  owner: "",
  unassigned: "",
  claim_type: "",
};
const cards = [
  ["total", "All claims", Layers, {}],
  [
    "needs_review",
    "Needs review",
    ClipboardList,
    { review_status: "needs_review" },
  ],
  [
    "awaiting_approval",
    "Awaiting approval",
    Clock3,
    { review_status: "awaiting_approval" },
  ],
  ["flagged", "Flagged claims", Flag, { flagged: "true" }],
] as const;
function App() {
  const [route, setRoute] = useState(location.hash);
  useEffect(() => {
    const navigate = () => {
      setRoute(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const id = route.startsWith("#claim/") ? route.slice(7) : "";
  const [filters, setFilters] = useState(initial);
  const [number, setNumber] = useState(1);
  const [sort, setSort] = useState("created_at");
  const [order, setOrder] = useState("desc");
  const [more, setMore] = useState(false);
  const active = Object.entries(filters).filter(([, v]) => v.trim());
  const params = new URLSearchParams({
    page: String(number),
    page_size: String(pageSize),
    sort,
    order,
  });
  for (const [key, value] of active) params.set(key, value.trim());
  const { page, metrics, busy, error, updated, refresh } = useQueue(
    params.toString(),
  );
  const pages = Math.ceil((page?.total ?? 0) / pageSize);
  function change(values: Partial<typeof initial>) {
    setFilters({ ...filters, ...values });
    setNumber(1);
  }
  function select(key: keyof typeof initial, title: string, options: string[]) {
    return (
      <select
        aria-label={title}
        value={filters[key]}
        onChange={(e) => change({ [key]: e.target.value })}
      >
        <option value="">{title}</option>
        {options.map((opt) => (
          <option key={opt} value={opt}>
            {label(opt)}
          </option>
        ))}
      </select>
    );
  }
  return (
    <>
      <header>
        <div className="wrap bar">
          <strong>
            <svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true">
              <rect width="36" height="36" rx="10" fill="#007e78" />
              <path fill="white" d="M15 7h6v8h8v6h-8v8h-6v-8H7v-6h8z" />
              <path fill="#7ee2d6" d="M21 15h8l-8 6z" />
            </svg>
            Starr<span>Health</span>
          </strong>
          <div className="workspace">Officer workbench</div>
          <div className="profile">
            <UserRound size={17} />
            Claims officer
          </div>
        </div>
      </header>
      {id ? (
        <ClaimDetail key={id} id={id} />
      ) : (
        <main className="wrap">
          <div className="heading">
            <h1>Claims queue</h1>
            <div className="sync" role="status">
              {error
                ? "Refresh failed"
                : updated
                  ? "Updated " + updated.toLocaleTimeString("en-IN")
                  : "Connecting…"}
            </div>
            <button className="refresh" onClick={refresh} disabled={busy}>
              <RefreshCw size={15} className={busy ? "spin" : ""} />
              Refresh
            </button>
          </div>
          <div className="cards">
            {cards.map(([key, title, Icon, preset]) => (
              <button
                key={key}
                aria-pressed={
                  JSON.stringify(filters) ===
                  JSON.stringify({ ...initial, ...preset })
                }
                onClick={() => change({ ...initial, ...preset })}
              >
                <span>
                  <span>{title}</span>
                  <b>{metrics?.[key] ?? "—"}</b>
                </span>
                <i className={key}>
                  <Icon size={21} />
                </i>
              </button>
            ))}
          </div>
          <section aria-label="Queue results">
            <div className="tools">
              <label className="search">
                <Search size={18} />
                <input
                  type="search"
                  aria-label="Search claims"
                  placeholder="Search claim ID, patient, hospital or policy"
                  maxLength={120}
                  value={filters.q}
                  onChange={(e) => change({ q: e.target.value })}
                />
              </label>
              {select("review_status", "All review statuses", [
                "needs_review",
                "awaiting_approval",
                "approved",
                "overridden",
                "evidence_requested",
                "pending",
                "failed",
              ])}
              {select("status", "All stages", [
                "queued",
                "processing",
                "ready",
                "failed",
              ])}
              <button aria-expanded={more} onClick={() => setMore(!more)}>
                <SlidersHorizontal size={16} />
                Filters
              </button>
              {active.length > 0 && (
                <button className="clear" onClick={() => change(initial)}>
                  Clear all
                </button>
              )}
            </div>
            {more && (
              <div className="tools extra">
                {select("claim_type", "All claim types", [
                  "inpatient",
                  "daycare",
                ])}
                <select
                  aria-label="Fraud flags"
                  value={filters.flagged}
                  onChange={(e) => change({ flagged: e.target.value })}
                >
                  <option value="">All flags</option>
                  <option value="true">Flagged</option>
                  <option value="false">No flags</option>
                </select>
                <input
                  aria-label="Officer ID"
                  placeholder="Exact officer ID"
                  maxLength={80}
                  value={filters.owner}
                  onChange={(e) =>
                    change({ owner: e.target.value, unassigned: "" })
                  }
                />
                <label>
                  <input
                    type="checkbox"
                    checked={!!filters.unassigned}
                    onChange={(e) =>
                      change({
                        unassigned: e.target.checked ? "true" : "",
                        owner: "",
                      })
                    }
                  />{" "}
                  Unassigned only
                </label>
              </div>
            )}
            {error && (
              <div role="alert">
                Couldn’t refresh claims.{" "}
                {page ? "Showing the last available results. " : ""}
                <button onClick={refresh}>Retry</button>
              </div>
            )}
            {page ? (
              <>
                {page.items.length ? (
                  <ClaimsTable
                    items={page.items}
                    sort={sort}
                    order={order}
                    onSort={(key) => {
                      setOrder(
                        sort === key && order === "desc" ? "asc" : "desc",
                      );
                      setSort(key);
                      setNumber(1);
                    }}
                  />
                ) : (
                  <div className="empty">
                    <Inbox />
                    No matching claims
                    <button onClick={() => change(initial)}>
                      Show all claims
                    </button>
                  </div>
                )}
                {page.total > 0 && (
                  <footer>
                    <span>
                      {(number - 1) * pageSize + 1}–
                      {(number - 1) * pageSize + page.items.length} of{" "}
                      {page.total} claims
                    </span>
                    <button
                      aria-label="Previous page"
                      disabled={number === 1}
                      onClick={() => setNumber(number - 1)}
                    >
                      <ChevronLeft size={16} />
                    </button>
                    Page {number} of {pages}
                    <button
                      aria-label="Next page"
                      disabled={number >= pages}
                      onClick={() => setNumber(number + 1)}
                    >
                      <ChevronRight size={16} />
                    </button>
                  </footer>
                )}
              </>
            ) : (
              !error && (
                <div className="empty" role="status">
                  Loading claims…
                </div>
              )
            )}
          </section>
        </main>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
