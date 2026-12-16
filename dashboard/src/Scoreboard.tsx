import { useState } from "react";
import {
  ApiError,
  dateTime,
  duration,
  modelCost,
  money,
  percent,
  readApi,
  useResource,
  words,
} from "./claims";
import type { RunDetail } from "./claims";

function grade(letter?: string | null, value?: number | null) {
  if (!letter) return "Not graded";
  return value === null || value === undefined
    ? letter
    : letter + " · " + value.toFixed(2);
}

function check(value?: number | null) {
  if (value === null || value === undefined) return "—";
  return (value >= 0.5 ? "Yes" : "No") + " · " + percent(value);
}

function Measures({ run }: { readonly run: RunDetail }) {
  const measures = [
    ["Decision accuracy", percent(run.decision_accuracy ?? 0)],
    ["Accuracy", percent(run.accuracy ?? 0)],
    [
      "Grade",
      run.grade === null || run.grade === undefined
        ? "Not graded"
        : run.grade.toFixed(2),
    ],
    ["Judge cost", modelCost(run.judge_cost ?? 0)],
    ["Cost of mistakes", money(run.cost_of_mistakes ?? 0)],
    ["Straight through", percent(run.straight_through ?? 0)],
    ["Model cost / claim", modelCost(run.model_cost_per_claim ?? 0)],
    ["Time / claim", duration(run.time_per_claim ?? 0)],
    ["Whole run", duration(run.run_seconds ?? 0)],
  ];
  return (
    <dl className="measures" aria-label="Evaluation measures">
      {measures.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Evaluation({
  run,
  onOpen,
}: {
  readonly run: RunDetail;
  readonly onOpen: (claimId: string) => void;
}) {
  return (
    <section
      className="panel evaluation"
      aria-label={"Evaluation " + run.run_id}
    >
      <div className="section-top">
        <div>
          <h2>
            {words(run.set_name ?? "")} · {run.size}
          </h2>
          <p className="muted">
            {dateTime(run.started_at)} · {run.n} agents · {run.model}
          </p>
        </div>
        <span className={"run-status " + run.status}>{words(run.status)}</span>
      </div>
      <Measures run={run} />
      <div className="score-table-wrap">
        <table className="score-table">
          <thead>
            <tr>
              <th>Claim</th>
              <th>Handler</th>
              <th>Agent</th>
              <th>Result</th>
              <th>Grade</th>
              <th>Grounds</th>
              <th>Section</th>
              <th>Cost</th>
              <th>Time</th>
            </tr>
          </thead>
          <tbody>
            {run.claims.map((claim) => {
              const handler = claim.handler;
              const agent = claim.agent;
              return (
                <tr className={claim.right ? "" : "miss"} key={claim.claim_id}>
                  <td>
                    <button
                      type="button"
                      className="claim-link"
                      onClick={() => {
                        onOpen(claim.claim_id);
                      }}
                    >
                      {claim.claim_id}
                    </button>
                  </td>
                  <td>
                    {words(handler?.decision ?? "refer")}
                    {handler?.decision === "approve" &&
                      " · " + money(handler.payout)}
                  </td>
                  <td>
                    {words(agent?.outcome ?? "refer")}
                    {agent?.outcome === "approve" &&
                      " · " + money(agent.payout)}
                  </td>
                  <td>{claim.right ? "Right" : "Miss"}</td>
                  <td>{grade(claim.letter, claim.grade)}</td>
                  <td>{check(claim.same_grounds)}</td>
                  <td>{check(claim.same_section)}</td>
                  <td>{modelCost(claim.cost)}</td>
                  <td>{duration(claim.seconds)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function Scoreboard({
  onOpen,
}: {
  readonly onOpen: (claimId: string) => void;
}) {
  const evaluations = useResource<RunDetail[]>("evaluations", 2000);
  const [n, setN] = useState(5);
  const [setName, setSetName] = useState("evaluation");
  const [size, setSize] = useState("full");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function start() {
    setBusy(true);
    setError("");
    try {
      await readApi("evaluations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          n,
          set_name: setName,
          size,
        }),
      });
      evaluations.refresh();
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "The evaluation could not be started.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="workspace scoreboard">
      <h1>Scoreboard</h1>
      <section
        className="panel start-controls"
        aria-label="Start an evaluation"
      >
        <label>
          Claim agents at once
          <input
            aria-label="Evaluation agents at once"
            type="number"
            min={1}
            max={25}
            value={n}
            onChange={(event) => {
              setN(Number(event.target.value));
            }}
          />
        </label>
        <label>
          Set
          <select
            aria-label="Evaluation set"
            value={setName}
            onChange={(event) => {
              setSetName(event.target.value);
            }}
          >
            <option value="evaluation">Evaluation</option>
            <option value="held_out">Held out</option>
          </select>
        </label>
        <label>
          Size
          <select
            aria-label="Evaluation size"
            value={size}
            onChange={(event) => {
              setSize(event.target.value);
            }}
          >
            <option value="full">Whole set</option>
            <option value="tiny">Tiny · five claims</option>
          </select>
        </label>
        <button
          type="button"
          className="primary"
          disabled={busy || n < 1 || n > 25}
          onClick={() => {
            void start();
          }}
        >
          {busy ? "Starting…" : "Start evaluation"}
        </button>
        {error && <p role="alert">{error}</p>}
      </section>
      {evaluations.error && evaluations.error.status !== 404 && (
        <p role="alert">Unable to load evaluations.</p>
      )}
      {!evaluations.value && !evaluations.error && <p>Loading evaluations…</p>}
      {evaluations.value?.length === 0 && (
        <p className="muted">No evaluations have been run yet.</p>
      )}
      <div className="evaluation-list">
        {evaluations.value?.map((run) => (
          <Evaluation run={run} onOpen={onOpen} key={run.run_id} />
        ))}
      </div>
    </main>
  );
}
