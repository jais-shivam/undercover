import { useEffect, useState } from "react";
import { accessToken } from "./session";

export const statuses = {
  waiting: "Waiting",
  in_progress: "In progress",
  waiting_for_sign_off: "Waiting for sign-off",
  decided: "Decided",
} as const;
export type Status = keyof typeof statuses;
export type Outcome = "approve" | "decline" | "refer";

export interface Summary {
  claim_id: string;
  summary: string;
  claim_type: string;
  status: Status;
  amount_claimed: number;
  attempts: number;
  run_id?: string | null;
  source_claim_id?: string | null;
}
interface Approval {
  handler_id: string;
  handler: string;
  signed_at: string;
}
export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  email: string;
  can_approve_over_limit: boolean;
}
export interface Claim extends Summary {
  story: string;
  submitted_on: string;
  incident_date: string;
  incident_location: string;
  items: { description: string; amount: number }[];
  documents: { name: string; content: string }[];
  customer: {
    name: string;
    previous_claims: { claim_id: string; summary: string; outcome: string }[];
  };
  policy: {
    policy_id: string;
    plan: string;
    add_ons: string[];
    travelers: string[];
    trip: {
      destination: string;
      departs_on: string;
      returns_on: string;
      trip_cost: number;
    };
  };
  decision: {
    outcome: Outcome;
    payout: number;
    rationale: string;
    policy_section: string;
    payout_approval_limit?: number;
  } | null;
  sign_off: Approval | null;
  payment: {
    amount: number;
    paid_at: string;
    sign_off: Approval | null;
  } | null;
  steps: { thread_id: string; message: string; at: string }[];
}
export interface RunSummary {
  claims: number;
  approved: number;
  declined: number;
  referred: number;
  waiting_for_sign_off: string[];
  left_for_handler: string[];
  still_in_progress: string[];
  total_cost: number;
  total_seconds: number;
}
export interface RunClaim {
  claim_id: string;
  source_claim_id: string | null;
  summary: string;
  status: Status;
  attempts: number;
  thread_id: string | null;
  decision: Claim["decision"];
  cost: number;
  seconds: number;
  handler?: { decision: Outcome; payout: number };
  agent?: { outcome: Outcome; payout: number };
  right?: boolean;
  mistake_cost?: number;
  grade?: number | null;
  letter?: string | null;
  same_grounds?: number | null;
  same_section?: number | null;
  judge_cost?: number;
}
export interface RunDetail {
  run_id: string;
  kind: "dispatch" | "evaluation";
  status: "running" | "finished" | "stopped";
  n: number;
  model: string;
  reasoning_effort: string;
  version_id: number | null;
  round_id: string | null;
  set_name: string | null;
  size: string | null;
  started_at: string;
  finished_at: string | null;
  summary: RunSummary | null;
  claims: RunClaim[];
  total_cost: number;
  total_seconds: number;
  decision_accuracy?: number;
  accuracy?: number;
  cost_of_mistakes?: number;
  straight_through?: number;
  model_cost_per_claim?: number;
  time_per_claim?: number;
  run_seconds?: number;
  grade?: number | null;
  judge_cost?: number;
}
export interface VersionScores {
  runs: number;
  decision_accuracy: number | null;
  accuracy: number | null;
  cost_of_mistakes: number | null;
  straight_through: number | null;
  model_cost_per_claim: number | null;
  time_per_claim: number | null;
  grade: number | null;
}
export interface ConfigurationVersion {
  version: number;
  instructions: string;
  model: string;
  reasoning_effort: string;
  reason: string;
  proposed_by: string;
  approved_by: string | null;
  created_at: string;
  approved_at: string | null;
  scores: { evaluation: VersionScores; held_out: VersionScores };
  changes: ConfigurationChanges | null;
}
export interface ConfigurationHistory {
  current_version: number;
  versions: ConfigurationVersion[];
}
export interface BusinessSettings {
  payout_approval_limit: number;
  objectives: { accuracy: number; grade: number };
  noise: {
    accuracy: number;
    grade: number;
    model_cost_per_claim: number;
    time_per_claim: number;
  };
  tolerance: {
    accuracy: number;
    grade: number;
    model_cost_per_claim: number;
    time_per_claim: number;
  };
  round_limit: number;
  improver_concurrency: number;
}
export interface ModelAllowance {
  model: string;
  reasoning_efforts: string[];
  input_price_per_million: number;
  output_price_per_million: number;
}
export interface SettingsHistoryEntry {
  id: number;
  key: string;
  old_value: unknown;
  new_value: unknown;
  changed_by: string;
  changed_at: string;
}
export interface SettingsResponse {
  values: BusinessSettings;
  models: ModelAllowance[];
  history: SettingsHistoryEntry[];
}
export interface DiffLine {
  kind: "added" | "removed";
  text: string;
}
export interface ConfigurationChanges {
  instructions: DiffLine[];
  model: { from: string; to: string };
  reasoning_effort: { from: string; to: string };
}
export interface RecipeChanges {
  instructions: DiffLine[];
}
export type DiffChanges = ConfigurationChanges | RecipeChanges;
export type RoundStatus = "running" | "waiting" | "finished" | "stopped";
export type RoundStage =
  | "baseline"
  | "improver"
  | "change_review"
  | "candidate"
  | "verdict"
  | "recipe_review"
  | "finished"
  | "stopped";
export type RoundVerdict = "kept" | "rolled_back";
export interface VersionScoreSets {
  evaluation: VersionScores;
  held_out: VersionScores;
}
export interface RoundSettings {
  objectives: BusinessSettings["objectives"];
  noise: BusinessSettings["noise"];
  tolerance: BusinessSettings["tolerance"];
  round_limit: number;
  improver_concurrency: number;
}
export interface RoundProposalPayload {
  instructions?: string;
  model?: string;
  reasoning_effort?: string;
  recipe?: string;
  base_version?: number;
}
export interface RoundReviewEntry {
  id: number;
  proposal_id: string;
  decision: "approve" | "reject";
  reason: string | null;
  reviewed_by: string;
  reviewed_at: string;
}
export interface RoundProposal {
  proposal_id: string;
  round_id: string;
  kind: "change" | "recipe";
  payload: RoundProposalPayload;
  reason: string;
  status: "waiting" | "approved" | "rejected";
  created_at: string;
  changes: DiffChanges | null;
  reviews: RoundReviewEntry[];
}
export interface RoundRun {
  run_id: string;
  kind: "dispatch" | "evaluation";
  status: "running" | "finished" | "stopped";
  set_name: string;
  size: string;
  version_id: number | null;
  model: string;
  n: number;
  total_cost: number;
  judge_cost: number;
  started_at: string;
  finished_at: string | null;
}
export interface RoundCostBreakdown {
  improver: number;
  evaluation: number;
  judge: number;
}
export interface RoundRecord {
  round_id: string;
  status: RoundStatus;
  stage: RoundStage;
  recipe_version: number;
  settings: RoundSettings;
  version_id: number | null;
  proposal_id: string | null;
  before_scores: VersionScoreSets | null;
  after_scores: VersionScoreSets | null;
  verdict: RoundVerdict | null;
  why: string;
  started_at: string;
  finished_at: string | null;
  updated_at: string;
  stop_requested: boolean;
  cost: number;
  cost_breakdown: RoundCostBreakdown;
  proposal: RoundProposal | null;
  proposals: RoundProposal[];
  reviews: RoundReviewEntry[];
  runs: RoundRun[];
}
export interface RecipeVersion {
  version: number;
  recipe: string;
  reason: string;
  proposed_by: string;
  approved_by: string | null;
  created_at: string;
  approved_at: string | null;
  round_id: string | null;
  changes: RecipeChanges | null;
}
export interface RoundOverview {
  rounds: RoundRecord[];
  recipes: RecipeVersion[];
  current_version: number;
  versions: ConfigurationVersion[];
}
export const money = (amount: number) =>
  amount.toLocaleString("en-US", { style: "currency", currency: "USD" });
export const modelCost = (amount: number) => "$" + amount.toFixed(4);
export const duration = (seconds: number) => seconds.toFixed(1) + "s";
export const percent = (value: number) => (value * 100).toFixed(1) + "%";
export const effortFor = (model: string) =>
  model === "openrouter/free" ? "none" : "low";
export const words = (value: string) => value.replaceAll("_", " ");
export const dateTime = (value: string) =>
  new Date(value).toLocaleString("en-US", {
    dateStyle: "medium",
    timeStyle: "medium",
  });

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function readApi<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  const token = accessToken();
  if (token) headers.set("Authorization", "Bearer " + token);
  const reply = await fetch("/api/" + path, { ...options, headers });
  if (!reply.ok) {
    let message = "The request could not be completed.";
    try {
      const body = (await reply.json()) as { detail?: string };
      message = body.detail ?? message;
    } catch {
      // Keep the generic message when the response has no JSON body.
    }
    throw new ApiError(message, reply.status);
  }
  return (await reply.json()) as T;
}

export function useResource<T>(path: string, interval = 0) {
  const [value, setValue] = useState<T>();
  const [error, setError] = useState<ApiError | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      try {
        const next = await readApi<T>(path, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setValue(next);
          setError(null);
        }
      } catch (cause) {
        if (!controller.signal.aborted)
          setError(
            cause instanceof ApiError
              ? cause
              : new ApiError("The request could not be completed.", 0),
          );
      } finally {
        if (interval && !controller.signal.aborted)
          timer = setTimeout(() => {
            void load();
          }, interval);
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, interval, revision]);
  function refresh(next?: T) {
    if (next !== undefined) setValue(next);
    setRevision((n) => n + 1);
  }
  return { value, error, refresh };
}
