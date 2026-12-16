import { useState } from "react";
import { dateTime, modelCost, percent, words } from "./claims";
import type {
  RoundProposal,
  RoundRecord,
  RoundRun,
  VersionScores,
} from "./claims";
import { ChangesDiff } from "./Diff";
import {
  STAGES,
  costText,
  reviewText,
  stageSummary,
  statusLabel,
  verdictLabel,
} from "./roundHelpers";

function StageList({ round }: { readonly round: RoundRecord }) {
  const current = STAGES.findIndex((item) => item.stage === round.stage);
  return (
    <ol className="stage-list" aria-label="Round stages">
      {STAGES.map((item, index) => {
        const active = item.stage === round.stage;
        const complete = current > index;
        let className = "";
        if (complete) className = "complete";
        else if (active) className = "current";
        return (
          <li
            className={className}
            aria-current={active ? "step" : undefined}
            key={item.stage}
          >
            <span className="stage-number" aria-hidden="true">
              {index + 1}
            </span>
            <span>{item.label}</span>
          </li>
        );
      })}
      {round.stage === "stopped" && (
        <li className="current stopped" aria-current="step">
          <span className="stage-number" aria-hidden="true">
            –
          </span>
          <span>Stopped</span>
        </li>
      )}
    </ol>
  );
}

function ScoreCell({
  label,
  scores,
}: {
  readonly label: string;
  readonly scores: VersionScores | null | undefined;
}) {
  if (!scores?.runs)
    return (
      <div className="held-score">
        <span>{label}</span>
        <strong>No score yet</strong>
        <small>Waiting for the held-out evaluations.</small>
      </div>
    );
  return (
    <div className="held-score">
      <span>{label}</span>
      <strong>{percent(scores.accuracy ?? 0)}</strong>
      <small>{costText(scores)}</small>
    </div>
  );
}

function HeldOutComparison({ round }: { readonly round: RoundRecord }) {
  return (
    <div className="held-out-block">
      <h3>Held-out scores</h3>
      <div className="held-out-comparison">
        <ScoreCell label="Before" scores={round.before_scores?.held_out} />
        <ScoreCell label="After" scores={round.after_scores?.held_out} />
      </div>
      <p className="verdict-copy">
        <strong>Verdict · {verdictLabel(round.verdict)}</strong>
        {round.why && <span> {round.why}</span>}
      </p>
    </div>
  );
}

function RoundCost({ round }: { readonly round: RoundRecord }) {
  return (
    <dl className="round-cost" aria-label="Round cost">
      <div>
        <dt>Round cost</dt>
        <dd>{modelCost(round.cost)}</dd>
      </div>
      <div>
        <dt>Improver</dt>
        <dd>{modelCost(round.cost_breakdown.improver)}</dd>
      </div>
      <div>
        <dt>Evaluations</dt>
        <dd>{modelCost(round.cost_breakdown.evaluation)}</dd>
      </div>
      <div>
        <dt>Judge</dt>
        <dd>{modelCost(round.cost_breakdown.judge)}</dd>
      </div>
    </dl>
  );
}

function RunList({ runs }: { readonly runs: RoundRun[] }) {
  return (
    <div className="round-runs">
      <h3>Round evaluations</h3>
      {runs.length ? (
        <ul className="round-run-list">
          {runs.map((run) => (
            <li key={run.run_id}>
              <span>
                <strong>
                  {run.set_name ? words(run.set_name) : words(run.kind)}
                </strong>{" "}
                <span className="muted">
                  Version {run.version_id ?? "—"} · {run.model}
                </span>
              </span>
              <span className={"run-status " + run.status}>
                {words(run.status)}
              </span>
              <span className="run-number">
                {modelCost(run.total_cost)} model · {modelCost(run.judge_cost)}{" "}
                judge
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No evaluations have started in this round yet.</p>
      )}
    </div>
  );
}

function ProposalTrail({ proposals }: { readonly proposals: RoundProposal[] }) {
  return (
    <div className="proposal-trail">
      <h3>Proposals and reviews</h3>
      {proposals.length ? (
        <ul>
          {proposals.map((proposal) => (
            <li key={proposal.proposal_id}>
              <p>
                <strong>
                  {proposal.kind === "change" ? "Change" : "Recipe"} ·{" "}
                  {words(proposal.status)}
                </strong>{" "}
                <span className="muted">{proposal.reason}</span>
              </p>
              {proposal.reviews.map((review) => (
                <p className="review-line" key={review.id}>
                  {reviewText(review)}
                </p>
              ))}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No proposal has been made in this round yet.</p>
      )}
    </div>
  );
}

function ProposalCard({
  proposal,
  senior,
  busy,
  onReview,
}: {
  readonly proposal: RoundProposal;
  readonly senior: boolean;
  readonly busy: boolean;
  readonly onReview: (decision: "approve" | "reject", reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const change = proposal.kind === "change";
  return (
    <section className="panel proposal-card" aria-label="Waiting proposal">
      <div className="section-top">
        <div>
          <p className="eyebrow">
            {change ? "Change proposal" : "Recipe proposal"}
          </p>
          <h2>
            {change
              ? "Review the configuration change"
              : "Review the recipe change"}
          </h2>
        </div>
        <span className="badge">Waiting for review</span>
      </div>
      <p className="proposal-reason">{proposal.reason}</p>
      {proposal.changes ? (
        <ChangesDiff
          title={change ? "Proposed configuration" : "Proposed recipe"}
          changes={proposal.changes}
        />
      ) : (
        <p className="muted">No diff is available for this proposal.</p>
      )}
      <label className="rejection-field">
        Rejection reason (optional)
        <textarea
          rows={2}
          value={reason}
          disabled={!senior || busy}
          onChange={(event) => {
            setReason(event.target.value);
          }}
        />
      </label>
      {!senior && (
        <p className="permission-note">
          Only a senior handler can approve or reject proposals.
        </p>
      )}
      <div className="action-row">
        <button
          type="button"
          className="primary"
          disabled={!senior || busy}
          onClick={() => {
            onReview("approve", reason);
          }}
        >
          Approve proposal
        </button>
        <button
          type="button"
          className="danger-button"
          disabled={!senior || busy}
          onClick={() => {
            onReview("reject", reason);
          }}
        >
          Reject proposal
        </button>
      </div>
    </section>
  );
}

export function RoundOverview({
  round,
  senior,
  busy,
  onReview,
}: {
  readonly round: RoundRecord;
  readonly senior: boolean;
  readonly busy: boolean;
  readonly onReview: (decision: "approve" | "reject", reason: string) => void;
}) {
  const waiting = round.proposals.find((item) => item.status === "waiting");
  return (
    <>
      <section className="panel round-overview" aria-label="Current round">
        <div className="section-top">
          <div>
            <p className="eyebrow">Improvement round</p>
            <h2>{round.round_id}</h2>
            <p className="muted">
              Started {dateTime(round.started_at)} · recipe version{" "}
              {round.recipe_version}
            </p>
          </div>
          <span className={"round-status " + round.status}>
            {statusLabel(round.status)}
          </span>
        </div>
        <p className="stage-summary" aria-live="polite">
          {stageSummary(round)}
        </p>
        <StageList round={round} />
        {round.why && <p className="round-why">{round.why}</p>}
        <div className="round-detail-grid">
          <RoundCost round={round} />
          <HeldOutComparison round={round} />
        </div>
        <ProposalTrail proposals={round.proposals} />
        <RunList runs={round.runs} />
      </section>
      {waiting && (
        <ProposalCard
          key={waiting.proposal_id}
          proposal={waiting}
          senior={senior}
          busy={busy}
          onReview={onReview}
        />
      )}
    </>
  );
}
