import { duration, money, modelCost, statuses, words } from "./claims";
import type { ApiError, RunDetail, RunSummary } from "./claims";
import { claimTone } from "./status";
import { EmptyState, ErrorState, LoadingState, StatusLabel } from "./ui";

function Summary({ summary }: { readonly summary: RunSummary }) {
  return (
    <div className="run-summary" aria-label="Dispatch summary">
      <span>
        <strong>{summary.approved}</strong> approved
      </span>
      <span>
        <strong>{summary.declined}</strong> declined
      </span>
      <span>
        <strong>{summary.referred}</strong> referred
      </span>
      <span>
        <strong>{summary.waiting_for_sign_off.length}</strong> held for sign-off
      </span>
      <span>
        <strong>{summary.left_for_handler.length}</strong> left for a handler
      </span>
      <span>
        <strong>{summary.still_in_progress.length}</strong> in progress
      </span>
      <span>
        Model cost <strong>{modelCost(summary.total_cost)}</strong>
      </span>
      <span>
        Work time <strong>{duration(summary.total_seconds)}</strong>
      </span>
      <span className="run-detail-ids">
        Held: {summary.waiting_for_sign_off.join(", ") || "none"}
      </span>
      <span className="run-detail-ids">
        For a handler: {summary.left_for_handler.join(", ") || "none"}
      </span>
    </div>
  );
}

function displayStatus(run: RunDetail, status: keyof typeof statuses) {
  if (run.kind === "evaluation" && status === "waiting_for_sign_off")
    return "Decided";
  return statuses[status];
}

export function RunPanel({
  run,
  error,
  onOpen,
}: {
  readonly run?: RunDetail;
  readonly error: ApiError | null;
  readonly onOpen: (claimId: string) => void;
}) {
  if (error?.status === 404)
    return (
      <EmptyState
        className="run-panel"
        title="No dispatch has been started yet."
      >
        <span>Choose 1 to 25 claim agents above and start a dispatch.</span>
      </EmptyState>
    );
  if (!run)
    return error ? (
      <ErrorState className="run-panel" title="Unable to load the dispatch." />
    ) : (
      <LoadingState className="run-panel" label="Loading the dispatch…" />
    );
  return (
    <section className="panel run-panel" aria-label="Dispatch run">
      <div className="section-top run-head">
        <div>
          <h2>{run.kind === "dispatch" ? "Dispatch" : "Evaluation"}</h2>
          <p className="muted">
            {words(run.status)} · {run.n} agents · {run.model} ·{" "}
            {run.reasoning_effort} reasoning
            {run.version_id !== null
              ? ` · version ${String(run.version_id)}`
              : ""}
          </p>
        </div>
        <StatusLabel label={words(run.status)} tone={run.status} />
      </div>
      <p className="run-id">{run.run_id}</p>
      {run.summary && <Summary summary={run.summary} />}
      <div className="run-claims" role="list" aria-label="Claims in this run">
        {run.claims.map((claim) => (
          <div className="run-claim" role="listitem" key={claim.claim_id}>
            <button
              type="button"
              className="run-claim-link"
              onClick={() => {
                onOpen(claim.claim_id);
              }}
            >
              <span className="identifier">{claim.claim_id}</span>
              <span>{claim.summary}</span>
            </button>
            <StatusLabel
              label={displayStatus(run, claim.status)}
              tone={
                run.kind === "evaluation" &&
                claim.status === "waiting_for_sign_off"
                  ? "finished"
                  : claimTone(claim.status)
              }
              dot
            />
            <span className="run-number">{modelCost(claim.cost)}</span>
            <span className="run-number">{duration(claim.seconds)}</span>
          </div>
        ))}
      </div>
      <p className="muted run-total">
        Model cost {money(run.total_cost)} · work time{" "}
        {duration(run.total_seconds)}
      </p>
    </section>
  );
}
