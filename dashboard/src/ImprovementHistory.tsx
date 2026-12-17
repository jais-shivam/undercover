import { dateTime, modelCost, percent, words } from "./claims";
import type {
  ConfigurationVersion,
  RoundOverview as RoundOverviewData,
  RoundRecord,
} from "./claims";
import { ChangesDiff } from "./Diff";
import {
  costText,
  reviewText,
  stageSummary,
  statusLabel,
  verdictLabel,
} from "./roundHelpers";
import { StatusLabel } from "./ui";

function chartPoints(versions: ConfigurationVersion[]) {
  const points: { version: number; accuracy: number; grade: number | null }[] =
    [];
  for (const version of [...versions].sort((a, b) => a.version - b.version)) {
    const held = version.scores.held_out;
    if (held.runs > 0 && held.accuracy !== null) {
      points.push({
        version: version.version,
        accuracy: held.accuracy,
        grade: held.grade,
      });
    }
  }
  return points;
}

export function VersionChart({
  versions,
}: {
  readonly versions: ConfigurationVersion[];
}) {
  const points = chartPoints(versions);
  if (!points.length) {
    return (
      <section className="panel chart-panel" aria-label="Version chart">
        <h2>Held-out trend</h2>
        <div className="chart-empty">
          No held-out scores yet. Start a round to evaluate version 1.
        </div>
      </section>
    );
  }
  const width = 720;
  const height = 280;
  const left = 52;
  const right = 54;
  const top = 28;
  const bottom = 44;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const x = (index: number) =>
    points.length === 1
      ? left + plotWidth / 2
      : left + (index / (points.length - 1)) * plotWidth;
  const yAccuracy = (value: number) => top + (1 - value) * plotHeight;
  const yGrade = (value: number) =>
    top + (1 - Math.max(0, Math.min(3, value)) / 3) * plotHeight;
  const accuracyLine = points
    .map(
      (point, index) =>
        String(x(index)) + "," + String(yAccuracy(point.accuracy)),
    )
    .join(" ");
  const gradePoints = points.flatMap((point, index) =>
    point.grade === null
      ? []
      : [{ x: x(index), y: yGrade(point.grade), point }],
  );
  const gradeLine = gradePoints
    .map((item) => String(item.x) + "," + String(item.y))
    .join(" ");
  return (
    <section className="panel chart-panel" aria-label="Version chart">
      <div className="section-top">
        <h2>Held-out trend</h2>
        <div className="chart-legend" aria-label="Chart legend">
          <span>
            <i className="chart-key accuracy" aria-hidden="true" />
            Accuracy · left
          </span>
          <span>
            <i className="chart-key grade" aria-hidden="true" />
            Grade · right
          </span>
        </div>
      </div>
      <svg
        className="version-chart"
        viewBox={"0 0 " + String(width) + " " + String(height)}
        role="img"
        aria-label="Held-out accuracy and grade by version"
      >
        <title>Held-out accuracy and grade by version</title>
        {[0, 0.5, 1].map((tick) => (
          <g key={tick}>
            <line
              className="chart-grid"
              x1={left}
              x2={left + plotWidth}
              y1={yAccuracy(tick)}
              y2={yAccuracy(tick)}
            />
            <text
              className="chart-label"
              x={left - 10}
              y={yAccuracy(tick) + 4}
              textAnchor="end"
            >
              {tick * 100}%
            </text>
            <text
              className="chart-label"
              x={left + plotWidth + 10}
              y={yAccuracy(tick) + 4}
              textAnchor="start"
            >
              {(tick * 3).toFixed(0)}
            </text>
          </g>
        ))}
        {points.length > 1 && (
          <polyline
            className="chart-line accuracy"
            data-series="accuracy"
            points={accuracyLine}
          />
        )}
        {gradePoints.length > 1 && (
          <polyline
            className="chart-line grade"
            data-series="grade"
            points={gradeLine}
          />
        )}
        {points.map((point, index) => (
          <circle
            className="chart-point accuracy"
            data-series="accuracy"
            key={"accuracy-" + String(point.version)}
            cx={x(index)}
            cy={yAccuracy(point.accuracy)}
            r={5}
          >
            <title>
              Version {point.version}: {percent(point.accuracy)} accuracy
            </title>
          </circle>
        ))}
        {gradePoints.map((item) => (
          <circle
            className="chart-point grade"
            data-series="grade"
            key={"grade-" + String(item.point.version)}
            cx={item.x}
            cy={item.y}
            r={5}
          >
            <title>
              Version {item.point.version}: {item.point.grade?.toFixed(2)} grade
            </title>
          </circle>
        ))}
        {points.map((point, index) => (
          <text
            className="chart-label"
            key={"label-" + String(point.version)}
            x={x(index)}
            y={height - 14}
            textAnchor="middle"
          >
            v{point.version}
          </text>
        ))}
      </svg>
    </section>
  );
}

export function RoundHistory({ rounds }: { readonly rounds: RoundRecord[] }) {
  return (
    <section className="panel history-panel" aria-label="Round history">
      <h2>Round history</h2>
      <div className="round-history">
        {rounds.map((round) => (
          <article className="history-item" key={round.round_id}>
            <div className="section-top">
              <div>
                <h3>{round.round_id}</h3>
                <p className="muted">
                  {dateTime(round.started_at)} · recipe version{" "}
                  {round.recipe_version}
                </p>
              </div>
              <StatusLabel
                label={statusLabel(round.status)}
                tone={round.status}
              />
            </div>
            <p>{round.why || stageSummary(round)}</p>
            <div className="history-facts">
              <span>
                Verdict <strong>{verdictLabel(round.verdict)}</strong>
              </span>
              <span>
                Version{" "}
                <strong>
                  {round.version_id
                    ? "Version " + String(round.version_id)
                    : "None tried"}
                </strong>
              </span>
              <span>
                Cost <strong>{modelCost(round.cost)}</strong>
              </span>
            </div>
            <p className="history-scores">
              Held out before: {costText(round.before_scores?.held_out)} ·
              after: {costText(round.after_scores?.held_out)}
            </p>
            {round.proposals.map((proposal) => (
              <div className="history-proposal" key={proposal.proposal_id}>
                <p>
                  <strong>
                    {proposal.kind === "change" ? "Change" : "Recipe"} ·{" "}
                    {words(proposal.status)}
                  </strong>{" "}
                  {proposal.reason}
                </p>
                {proposal.reviews.map((review) => (
                  <p className="review-line" key={review.id}>
                    {reviewText(review)}
                  </p>
                ))}
              </div>
            ))}
          </article>
        ))}
      </div>
    </section>
  );
}

export function Recipes({
  recipes,
}: {
  readonly recipes: RoundOverviewData["recipes"];
}) {
  return (
    <section className="panel recipes-panel" aria-label="Recipe versions">
      <h2>Recipe versions</h2>
      {recipes.length ? (
        <div className="recipe-list">
          {recipes.map((recipe) => (
            <article className="recipe-version" key={recipe.version}>
              <div className="section-top">
                <div>
                  <h3>Recipe version {recipe.version}</h3>
                  <p className="muted">
                    {recipe.approved_by ?? recipe.proposed_by} ·{" "}
                    {dateTime(recipe.created_at)}
                  </p>
                </div>
                {recipe.version === 1 && (
                  <span className="badge">Starting recipe</span>
                )}
              </div>
              <p>{recipe.reason}</p>
              {recipe.changes ? (
                <ChangesDiff
                  title={"Changes from recipe " + String(recipe.version - 1)}
                  changes={recipe.changes}
                />
              ) : (
                <p className="muted">This is the starting recipe.</p>
              )}
              <details>
                <summary>Recipe</summary>
                <div className="prose">{recipe.recipe}</div>
              </details>
            </article>
          ))}
        </div>
      ) : (
        <p className="muted">No recipes are available.</p>
      )}
    </section>
  );
}
