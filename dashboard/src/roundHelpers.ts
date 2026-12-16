import { dateTime, duration, modelCost } from "./claims";
import type {
  RoundRecord,
  RoundReviewEntry,
  RoundStage,
  RoundStatus,
  VersionScores,
} from "./claims";

export const STAGES: readonly {
  readonly stage: RoundStage;
  readonly label: string;
}[] = [
  { stage: "baseline", label: "Baseline evaluations" },
  { stage: "improver", label: "Improver working" },
  { stage: "change_review", label: "Change review" },
  { stage: "candidate", label: "Candidate evaluations" },
  { stage: "verdict", label: "Verdict" },
  { stage: "recipe_review", label: "Recipe review" },
  { stage: "finished", label: "Finished" },
];

export function verdictLabel(verdict: RoundRecord["verdict"]) {
  if (verdict === "kept") return "Kept";
  if (verdict === "rolled_back") return "Rolled back";
  return "Not decided";
}

export function statusLabel(status: RoundStatus) {
  if (status === "waiting") return "Waiting for review";
  return { running: "Running", finished: "Finished", stopped: "Stopped" }[
    status
  ];
}

export function evaluationProgress(
  round: RoundRecord,
  version?: number | null,
) {
  const runs = round.runs.filter(
    (run) =>
      run.kind === "evaluation" &&
      run.size === "full" &&
      (version === undefined || version === null || run.version_id === version),
  );
  return Math.max(1, Math.min(3, runs.length));
}

export function stageSummary(round: RoundRecord) {
  switch (round.stage) {
    case "baseline":
      return (
        "Baseline evaluations " + String(evaluationProgress(round)) + " of 3"
      );
    case "improver":
      return (
        "Improver working · recipe version " + String(round.recipe_version)
      );
    case "change_review":
      return "Change waiting for review";
    case "candidate":
      return (
        "Candidate evaluations " +
        String(evaluationProgress(round, round.version_id)) +
        " of 3"
      );
    case "verdict":
      return "Verdict · " + verdictLabel(round.verdict);
    case "recipe_review":
      return "Recipe waiting for review";
    case "finished":
      return (
        "Finished · " +
        (round.verdict ? verdictLabel(round.verdict) : "No version tried")
      );
    case "stopped":
      return "Stopped";
  }
}

export function costText(scores: VersionScores | null | undefined) {
  if (!scores?.runs) return "No score yet";
  const grade =
    scores.grade === null ? "Not graded" : scores.grade.toFixed(2) + " grade";
  return (
    grade +
    " · " +
    modelCost(scores.model_cost_per_claim ?? 0) +
    " a claim · " +
    duration(scores.time_per_claim ?? 0)
  );
}

export function reviewText(review: RoundReviewEntry) {
  const decision = review.decision === "approve" ? "approved" : "rejected";
  const reason = review.reason ? " · " + review.reason : "";
  return (
    review.reviewed_by +
    " " +
    decision +
    " · " +
    dateTime(review.reviewed_at) +
    reason
  );
}
