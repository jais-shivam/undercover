import { useState } from "react";
import { LoginScreen } from "./auth";
import { useAuth } from "./authContext";
import { ClaimDetail } from "./ClaimDetail";
import {
  ApiError,
  effortFor,
  money,
  readApi,
  statuses,
  useResource,
} from "./claims";
import type { RunDetail, Status, Summary } from "./claims";
import { ModelSelect } from "./ModelSelect";
import { RunPanel } from "./RunPanel";
import { Scoreboard } from "./Scoreboard";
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

function Metrics({
  claims,
  filter,
  onChoose,
}: {
  readonly claims?: Summary[];
  readonly filter: Status | "all";
  readonly onChoose: (status: Status | "all") => void;
}) {
  return (
    <div className="metrics" aria-label="Filter claims by status">
      {(Object.keys(statuses) as Status[]).map((status) => {
        const count = claims?.filter((c) => c.status === status).length ?? "—";
        return (
          <button
            type="button"
            className={"metric " + status}
            aria-label={statuses[status] + " " + String(count)}
            aria-pressed={filter === status}
            key={status}
            onClick={() => {
              onChoose(filter === status ? "all" : status);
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
  );
}

function StartDispatch({
  running,
  onStarted,
}: {
  readonly running: boolean;
  readonly onStarted: () => void;
}) {
  const [n, setN] = useState(3);
  const [model, setModel] = useState("openai/gpt-6-luna");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  async function start() {
    setStarting(true);
    setError("");
    try {
      await readApi("dispatches", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          n,
          model,
          reasoning_effort: effortFor(model),
        }),
      });
      onStarted();
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "The dispatch could not be started.",
      );
    } finally {
      setStarting(false);
    }
  }
  let label = "Start dispatch";
  if (running) label = "Dispatch running";
  else if (starting) label = "Starting…";
  return (
    <section className="panel start-controls" aria-label="Start a dispatch">
      <label>
        Claim agents at once
        <input
          type="number"
          min={1}
          max={25}
          value={n}
          onChange={(event) => {
            setN(Number(event.target.value));
          }}
        />
      </label>
      <ModelSelect
        value={model}
        onChange={(value) => {
          setModel(value);
        }}
      />
      <button
        type="button"
        className="primary"
        disabled={starting || running || n < 1 || n > 25}
        onClick={() => {
          void start();
        }}
      >
        {label}
      </button>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

function Queue({
  initialClaim,
  onOpen,
}: {
  readonly initialClaim?: string;
  readonly onOpen: (claimId: string) => void;
}) {
  const {
    value: claims,
    error,
    refresh,
  } = useResource<Summary[]>("claims", 1800);
  const [filter, setFilter] = useState<Status | "all">("all");
  const [selected, setSelected] = useState<string | undefined>(initialClaim);
  const run = useResource<RunDetail>("dispatch", 1200);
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
      <Metrics claims={claims} filter={filter} onChoose={choose} />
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
      <StartDispatch
        running={run.value?.status === "running"}
        onStarted={() => {
          run.refresh();
          refresh();
        }}
      />
      <RunPanel run={run.value} error={run.error} onOpen={onOpen} />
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
  const { session, handler, loading, signOut } = useAuth();
  const [page, setPage] = useState<"queue" | "scoreboard" | "instructions">(
    "queue",
  );
  const [focusClaim, setFocusClaim] = useState<string>();
  function openClaim(claimId: string) {
    setFocusClaim(claimId);
    setPage("queue");
  }
  if (loading)
    return <main className="login-page">Loading the workspace...</main>;
  if (!session) return <LoginScreen />;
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
              aria-current={page === "scoreboard" ? "page" : undefined}
              onClick={() => {
                setPage("scoreboard");
              }}
            >
              Scoreboard
            </button>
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
          {handler && (
            <div className="signed-in">
              <span>{handler.name}</span>
              <button
                type="button"
                onClick={() => {
                  void signOut();
                }}
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </header>
      {page === "queue" && (
        <Queue
          key={focusClaim ?? "queue"}
          initialClaim={focusClaim}
          onOpen={openClaim}
        />
      )}
      {page === "scoreboard" && <Scoreboard onOpen={openClaim} />}
      {page === "instructions" && <Instructions />}
    </>
  );
}
