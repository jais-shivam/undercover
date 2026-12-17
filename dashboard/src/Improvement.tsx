import { useState } from "react";
import { useAuth } from "./authContext";
import { ApiError, readApi, useResource } from "./claims";
import type { RoundOverview, RoundProposal, RoundRecord } from "./claims";
import { ConfirmDialog } from "./ConfirmDialog";
import { Recipes, RoundHistory, VersionChart } from "./ImprovementHistory";
import { RoundOverview as RoundPanel } from "./RoundOverview";
import { statusLabel } from "./roundHelpers";
import {
  Button,
  EmptyState,
  ErrorState,
  InlineNotice,
  LoadingState,
  PageHeader,
} from "./ui";

type PendingAction =
  | { kind: "start" }
  | { kind: "stop"; round: RoundRecord }
  | {
      kind: "review";
      round: RoundRecord;
      proposal: RoundProposal;
      decision: "approve" | "reject";
      reason: string;
    };

function actionCopy(action: PendingAction) {
  if (action.kind === "start")
    return {
      title: "Start an improvement round?",
      confirmLabel: "Confirm start",
      danger: false,
      description:
        "The round uses the current settings and recipe, runs missing baseline evaluations, and pauses for each proposal.",
    };
  if (action.kind === "stop")
    return {
      title: "Stop this improvement round?",
      confirmLabel: "Confirm stop",
      danger: true,
      description:
        "Work in progress stops, and a version without a verdict leaves the current version unchanged.",
    };
  if (action.decision === "approve")
    return {
      title:
        action.proposal.kind === "change"
          ? "Approve this configuration change?"
          : "Approve this recipe change?",
      confirmLabel: "Confirm approval",
      danger: false,
      description:
        action.proposal.kind === "change"
          ? "A candidate version is created and evaluated before the held-out rule keeps or rolls it back."
          : "The new recipe becomes the recipe for later rounds.",
    };
  return {
    title: "Reject this proposal?",
    confirmLabel: "Confirm rejection",
    danger: true,
    description: action.reason
      ? "The reason returns to the improver: " + action.reason
      : "No reason is provided. The improver is told the proposal was rejected.",
  };
}

async function sendAction(action: PendingAction) {
  if (action.kind === "start") {
    await readApi<RoundRecord>("rounds", { method: "POST" });
    return;
  }
  if (action.kind === "stop") {
    await readApi<RoundRecord>("rounds/" + action.round.round_id + "/stop", {
      method: "POST",
    });
    return;
  }
  await readApi<RoundRecord>("rounds/" + action.round.round_id + "/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      proposal_id: action.proposal.proposal_id,
      decision: action.decision,
      reason: action.reason,
    }),
  });
}

function RoundControls({
  overview,
  active,
  senior,
  busy,
  onStart,
  onStop,
}: {
  readonly overview: RoundOverview;
  readonly active?: RoundRecord;
  readonly senior: boolean;
  readonly busy: boolean;
  readonly onStart: () => void;
  readonly onStop: (round: RoundRecord) => void;
}) {
  return (
    <section className="panel round-controls" aria-label="Round controls">
      <div>
        <h2>{active ? "Round in progress" : "No round is open"}</h2>
        <p className="muted">
          {active
            ? active.round_id +
              " is " +
              statusLabel(active.status).toLowerCase() +
              "."
            : "Start a round to evaluate version " +
              String(overview.current_version) +
              " and ask the improver for a change."}
        </p>
      </div>
      {active ? (
        <Button
          variant="danger"
          disabled={!senior || busy}
          onClick={() => {
            onStop(active);
          }}
        >
          Stop round
        </Button>
      ) : (
        <Button variant="primary" disabled={!senior || busy} onClick={onStart}>
          Start improvement round
        </Button>
      )}
      {!senior && (
        <p className="permission-note">
          Only a senior handler can start or stop an improvement round.
        </p>
      )}
    </section>
  );
}

function LoadState({
  error,
  onRetry,
}: {
  readonly error: ApiError | null;
  readonly onRetry: () => void;
}) {
  if (error)
    return (
      <ErrorState
        title="Unable to load improvement rounds"
        action={<Button onClick={onRetry}>Retry</Button>}
      >
        <p>
          Select Retry. If the agent service is stopped, start it with{" "}
          <code>npm run dev</code>.
        </p>
      </ErrorState>
    );
  return <LoadingState label="Loading improvement rounds…" />;
}

export function Improvement() {
  const { handler } = useAuth();
  const resource = useResource<RoundOverview>("rounds", 2000);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const senior = handler?.can_approve_over_limit ?? false;
  const overview = resource.value;

  async function execute(action: PendingAction) {
    setBusy(true);
    setActionError("");
    try {
      await sendAction(action);
      setPending(null);
      resource.refresh();
    } catch (cause) {
      setActionError(
        cause instanceof ApiError
          ? cause.message
          : "The action could not be completed. Try again.",
      );
      setPending(null);
    } finally {
      setBusy(false);
    }
  }

  if (!overview) {
    return (
      <main className="workspace improvement-page page-stack">
        <PageHeader
          title="Improvement"
          intro="An improvement round evaluates the current version, lets the improver propose a change, and waits for a senior handler before anything takes effect. Only one round can be open at a time."
        />
        <LoadState
          error={resource.error}
          onRetry={() => {
            resource.refresh();
          }}
        />
      </main>
    );
  }

  const active = overview.rounds.find(
    (round) => round.status === "running" || round.status === "waiting",
  );
  const featured = active ?? overview.rounds.at(0);
  const copy = pending ? actionCopy(pending) : null;

  return (
    <main className="workspace improvement-page page-stack">
      <PageHeader
        title="Improvement"
        intro="An improvement round evaluates the current version, lets the improver propose a change, and waits for a senior handler before anything takes effect. Only one round can be open at a time."
      />
      {resource.error && (
        <InlineNotice
          action={
            <Button
              onClick={() => {
                resource.refresh();
              }}
            >
              Retry
            </Button>
          }
        >
          Unable to refresh improvement rounds. Showing the last update.
        </InlineNotice>
      )}
      {actionError && <InlineNotice>{actionError}</InlineNotice>}
      <RoundControls
        overview={overview}
        active={active}
        senior={senior}
        busy={busy}
        onStart={() => {
          setPending({ kind: "start" });
        }}
        onStop={(round) => {
          setPending({ kind: "stop", round });
        }}
      />
      {featured ? (
        <RoundPanel
          round={featured}
          senior={senior}
          busy={busy}
          onReview={(decision, reason) => {
            const proposal = featured.proposals.find(
              (item) => item.status === "waiting",
            );
            if (proposal)
              setPending({
                kind: "review",
                round: featured,
                proposal,
                decision,
                reason,
              });
          }}
        />
      ) : (
        <EmptyState title="No improvement rounds yet" ariaLabel="No rounds">
          <p>
            Start an improvement round to check the current version and propose
            a change. The first round runs any missing whole-set baseline
            evaluations.
          </p>
          {!senior && (
            <p className="permission-note">
              Ask a senior handler to start the first round.
            </p>
          )}
        </EmptyState>
      )}
      <VersionChart versions={overview.versions} />
      {overview.rounds.length > 0 ? (
        <RoundHistory rounds={overview.rounds} />
      ) : (
        <EmptyState title="Round history" ariaLabel="Round history">
          <p className="muted">
            Finished and stopped rounds appear here, newest first.
          </p>
        </EmptyState>
      )}
      <Recipes recipes={overview.recipes} />
      {pending && copy && (
        <ConfirmDialog
          title={copy.title}
          confirmLabel={copy.confirmLabel}
          danger={copy.danger}
          busy={busy}
          onCancel={() => {
            if (!busy) setPending(null);
          }}
          onConfirm={() => {
            void execute(pending);
          }}
        >
          <p>{copy.description}</p>
        </ConfirmDialog>
      )}
    </main>
  );
}
