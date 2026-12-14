import { dateTime, percent, useResource } from "./claims";
import type { ConfigurationHistory, VersionScores } from "./claims";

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
      <main className="workspace">
        <h1>Configuration</h1>
        <p role="alert">
          Unable to load the configuration.{" "}
          <button
            type="button"
            onClick={() => {
              refresh();
            }}
          >
            Retry
          </button>
        </p>
      </main>
    );
  if (!value)
    return (
      <main className="workspace">
        <h1>Configuration</h1>
        <p>Loading the configuration…</p>
      </main>
    );
  return (
    <main className="workspace configuration-page">
      <h1>Configuration</h1>
      <p className="page-intro">
        The claim agent's instructions, model and reasoning effort move together
        as one version. Version {value.current_version} is current.
      </p>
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
              <div className="diff">
                <h3>Changes from version {version.version - 1}</h3>
                <p>
                  Model {version.changes.model.from} to{" "}
                  {version.changes.model.to}; reasoning{" "}
                  {version.changes.reasoning_effort.from} to{" "}
                  {version.changes.reasoning_effort.to}.
                </p>
                <ul className="diff-lines" aria-label="Instruction changes">
                  {version.changes.instructions.map((line, index) => (
                    <li className={line.kind} key={line.kind + String(index)}>
                      <span aria-hidden="true">
                        {line.kind === "added" ? "+" : "−"}
                      </span>{" "}
                      {line.text}
                    </li>
                  ))}
                </ul>
              </div>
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
