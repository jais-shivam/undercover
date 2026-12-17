import { dateTime, percent, useResource } from "./claims";
import type { ConfigurationHistory, VersionScores } from "./claims";
import { ChangesDiff } from "./Diff";
import { Button, ErrorState, LoadingState, PageHeader } from "./ui";

function ScoreSummary({
  label,
  scores,
}: {
  readonly label: string;
  readonly scores: VersionScores;
}) {
  if (!scores.runs)
    return (
      <p className="muted">
        {label}: no whole-set evaluations from a round yet.
        {label === "Evaluation"
          ? " Start an improvement round to evaluate this version."
          : ""}
      </p>
    );
  return (
    <p className="version-scores">
      <strong>{label}</strong> {percent(scores.accuracy ?? 0)} accuracy ·{" "}
      {scores.grade === null
        ? "not graded"
        : scores.grade.toFixed(2) + " grade"}
      {" · "}${(scores.model_cost_per_claim ?? 0).toFixed(4)} a claim ·{" "}
      {(scores.time_per_claim ?? 0).toFixed(1)}s
    </p>
  );
}

export function Configuration() {
  const { value, error, refresh } =
    useResource<ConfigurationHistory>("configurations");
  if (error)
    return (
      <main className="workspace page-stack">
        <PageHeader title="Configuration" />
        <ErrorState
          title="Unable to load the configuration."
          action={
            <Button
              onClick={() => {
                refresh();
              }}
            >
              Retry
            </Button>
          }
        />
      </main>
    );
  if (!value)
    return (
      <main className="workspace page-stack">
        <PageHeader title="Configuration" />
        <LoadingState label="Loading the configuration…" />
      </main>
    );
  return (
    <main className="workspace configuration-page page-stack">
      <PageHeader
        title="Configuration"
        intro={
          <>
            The claim agent's instructions, model and reasoning effort move
            together as one version. Version {value.current_version} is current.
          </>
        }
      />
      <div className="version-list">
        {value.versions.map((version) => (
          <section className="panel version" key={version.version}>
            <div className="section-top">
              <div>
                <h2>Version {version.version}</h2>
                <p className="muted">
                  {version.model} · {version.reasoning_effort} reasoning ·{" "}
                  {version.approved_by ?? version.proposed_by}
                </p>
              </div>
              {version.version === value.current_version && (
                <span className="badge">Current</span>
              )}
            </div>
            <p>{version.reason}</p>
            <p className="muted">Created {dateTime(version.created_at)}</p>
            <div className="version-score-grid">
              <ScoreSummary
                label="Evaluation"
                scores={version.scores.evaluation}
              />
              <ScoreSummary label="Held out" scores={version.scores.held_out} />
            </div>
            {version.changes ? (
              <ChangesDiff
                title={"Changes from version " + String(version.version - 1)}
                changes={version.changes}
              />
            ) : (
              <p className="muted">This is the starting configuration.</p>
            )}
            <details>
              <summary>Instructions</summary>
              <div className="prose">{version.instructions}</div>
            </details>
          </section>
        ))}
      </div>
    </main>
  );
}
