import { useState } from "react";
import { ClaimDetail } from "./ClaimDetail";
import { money, statuses, useResource } from "./claims";
import type { Status, Summary } from "./claims";
import "./style.css";

function Instructions() {
  const { value, error, refresh } = useResource<{
    instructions: string;
    wording: string;
  }>("instructions");
  return (
    <main className="workspace instructions">
      <h1>Agent instructions</h1>
      {error && (
        <button
          type="button"
          onClick={() => {
            refresh();
          }}
        >
          Retry loading instructions
        </button>
      )}
      {value ? (
        <>
          <section className="panel">
            <h2>Claim handling</h2>
            <div className="prose">{value.instructions}</div>
          </section>
          <section className="panel">
            <details>
              <summary>Policy wording</summary>
              <div className="prose">{value.wording}</div>
            </details>
          </section>
        </>
      ) : (
        <p>Loading instructions…</p>
      )}
    </main>
  );
}

function Queue() {
  const {
    value: claims,
    error,
    refresh,
  } = useResource<Summary[]>("claims", 1800);
  const [filter, setFilter] = useState<Status | "all">("all");
  const [selected, setSelected] = useState<string>();
  const visible = (claims ?? []).filter(
    (c) => filter === "all" || c.status === filter,
  );
  const id = selected ?? visible[0]?.claim_id;
  function choose(status: Status | "all") {
    setFilter(status);
    const first = claims?.find((c) => status === "all" || c.status === status);
    setSelected(first?.claim_id);
  }
  return (
    <main className="workspace">
      <h1>Claims queue</h1>
      <div className="metrics" aria-label="Filter claims by status">
        {(Object.keys(statuses) as Status[]).map((status) => {
          const count =
            claims?.filter((c) => c.status === status).length ?? "—";
          return (
            <button
              type="button"
              className={"metric " + status}
              aria-label={statuses[status] + " " + String(count)}
              aria-pressed={filter === status}
              key={status}
              onClick={() => {
                choose(filter === status ? "all" : status);
              }}
            >
              <span>
                <i aria-hidden="true" />
                {statuses[status]}
              </span>
              <strong>{count}</strong>
            </button>
          );
        })}
      </div>
      {error && (
        <p role="alert">
          Unable to load the queue.{" "}
          <button
            type="button"
            onClick={() => {
              refresh();
            }}
          >
            Retry
          </button>
        </p>
      )}
      <div className="desk">
        <aside className="queue panel" aria-label="Claims">
          <div className="queue-title">
            <h2>{filter === "all" ? "All claims" : statuses[filter]}</h2>
            {filter !== "all" && (
              <button
                type="button"
                onClick={() => {
                  choose("all");
                }}
              >
                Show all
              </button>
            )}
          </div>
          {!claims && !error && <p>Loading claims…</p>}
          {claims && !visible.length && <p>No claims in this queue.</p>}
          <div className="queue-list">
            {visible.map((c) => (
              <button
                type="button"
                className="claim-row"
                aria-current={id === c.claim_id}
                key={c.claim_id}
                onClick={() => {
                  setSelected(c.claim_id);
                }}
              >
                <span className="row-meta">
                  <span className="identifier">{c.claim_id}</span>
                  <span>{money(c.amount_claimed)}</span>
                </span>
                <strong>{c.summary}</strong>
                <span className={"status " + c.status}>
                  {statuses[c.status]}
                </span>
              </button>
            ))}
          </div>
        </aside>
        {id && (
          <ClaimDetail
            key={id}
            id={id}
            onChange={() => {
              refresh();
            }}
          />
        )}
      </div>
    </main>
  );
}

export function App() {
  const [page, setPage] = useState<"queue" | "instructions">("queue");
  return (
    <>
      <header className="mast">
        <div className="mast-inner">
          <div className="brand">
            <span aria-hidden="true" className="brand-mark">
              U
            </span>
            UnderCover
          </div>
          <nav aria-label="Workspace">
            <button
              type="button"
              aria-current={page === "queue" ? "page" : undefined}
              onClick={() => {
                setPage("queue");
              }}
            >
              Claims
            </button>
            <button
              type="button"
              aria-current={page === "instructions" ? "page" : undefined}
              onClick={() => {
                setPage("instructions");
              }}
            >
              Agent instructions
            </button>
          </nav>
        </div>
      </header>
      {page === "queue" ? <Queue /> : <Instructions />}
    </>
  );
}
