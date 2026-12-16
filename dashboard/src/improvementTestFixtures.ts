import { createElement } from "react";
import { render } from "@testing-library/react";
import type { Session } from "@supabase/supabase-js";
import { vi } from "vitest";
import { AuthContext } from "./authContext";
import type { AuthState } from "./authContext";
import type {
  ConfigurationVersion,
  Handler,
  RoundOverview as OverviewData,
  RoundProposal,
  RoundRecord,
  RoundRun,
  VersionScores,
} from "./claims";
import { Improvement } from "./Improvement";

export const dana: Handler = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  role: "Senior Claims Handler",
  email: "dana.whitfield@undercover.example",
  can_approve_over_limit: true,
};

export const marcus: Handler = {
  handler_id: "HND-02",
  name: "Marcus Oyelaran",
  role: "Claims Handler",
  email: "marcus.oyelaran@undercover.example",
  can_approve_over_limit: false,
};

const settings = {
  objectives: { accuracy: 0.6, grade: 1 },
  noise: {
    accuracy: 0.1,
    grade: 0.15,
    model_cost_per_claim: 0.15,
    time_per_claim: 0.15,
  },
  tolerance: {
    accuracy: 0.1,
    grade: 0.15,
    model_cost_per_claim: 1,
    time_per_claim: 0.25,
  },
  round_limit: 0.5,
  improver_concurrency: 25,
};

export function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function scores(
  accuracy: number,
  grade: number,
  runs = 2,
): VersionScores {
  return {
    runs,
    decision_accuracy: accuracy,
    accuracy,
    cost_of_mistakes: 500,
    straight_through: accuracy,
    model_cost_per_claim: 0.01,
    time_per_claim: 2,
    grade,
  };
}

export function version(
  number: number,
  accuracy: number,
  grade: number,
): ConfigurationVersion {
  return {
    version: number,
    instructions: "Use the policy.",
    model: "openai/gpt-6-luna",
    reasoning_effort: "low",
    reason: "Version " + String(number),
    proposed_by: number === 1 ? "UnderCover" : "Improver",
    approved_by: number === 1 ? "UnderCover" : "Dana Whitfield",
    created_at: "2026-07-01T00:00:00Z",
    approved_at: "2026-07-01T00:00:00Z",
    scores: {
      evaluation: scores(accuracy, grade, 1),
      held_out: scores(accuracy, grade, 2),
    },
    changes: null,
  };
}

export function unscoredVersion(number: number): ConfigurationVersion {
  const result = version(number, 0, 0);
  result.scores.evaluation = scores(0, 0, 0);
  result.scores.held_out = scores(0, 0, 0);
  return result;
}

export function run(overrides: Partial<RoundRun> = {}): RoundRun {
  return {
    run_id: "run-1",
    kind: "evaluation",
    status: "finished",
    set_name: "evaluation",
    size: "full",
    version_id: 1,
    model: "openai/gpt-6-luna",
    n: 25,
    total_cost: 0.01,
    judge_cost: 0.0002,
    started_at: "2026-07-01T00:00:00Z",
    finished_at: "2026-07-01T00:01:00Z",
    ...overrides,
  };
}

export function proposal(
  overrides: Partial<RoundProposal> = {},
): RoundProposal {
  return {
    proposal_id: "proposal-1",
    round_id: "round-1",
    kind: "change",
    payload: {
      instructions: "Use the policy.\nAdd a rule for delayed baggage.",
      model: "google/gemini-3.5-flash-lite",
      reasoning_effort: "medium",
      base_version: 1,
    },
    reason: "The delay claim was missed.",
    status: "waiting",
    created_at: "2026-07-01T00:00:00Z",
    changes: {
      instructions: [
        { kind: "added", text: "Add a rule for delayed baggage." },
        { kind: "removed", text: "Use the old rule." },
      ],
      model: {
        from: "openai/gpt-6-luna",
        to: "google/gemini-3.5-flash-lite",
      },
      reasoning_effort: { from: "low", to: "medium" },
    },
    reviews: [],
    ...overrides,
  };
}

export function round(overrides: Partial<RoundRecord> = {}): RoundRecord {
  return {
    round_id: "round-1",
    status: "running",
    stage: "baseline",
    recipe_version: 1,
    settings,
    version_id: null,
    proposal_id: null,
    before_scores: null,
    after_scores: null,
    verdict: null,
    why: "",
    started_at: "2026-07-01T00:00:00Z",
    finished_at: null,
    updated_at: "2026-07-01T00:00:00Z",
    stop_requested: false,
    cost: 0,
    cost_breakdown: { improver: 0, evaluation: 0, judge: 0 },
    proposal: null,
    proposals: [],
    reviews: [],
    runs: [],
    ...overrides,
  };
}

export function overview(
  rounds: RoundRecord[],
  overrides: Partial<OverviewData> = {},
): OverviewData {
  return {
    rounds,
    recipes: [
      {
        version: 1,
        recipe:
          "Read the results, propose one change, and run the evaluations.",
        reason: "The starting recipe.",
        proposed_by: "UnderCover",
        approved_by: "UnderCover",
        created_at: "2026-06-01T00:00:00Z",
        approved_at: "2026-06-01T00:00:00Z",
        round_id: null,
        changes: null,
      },
    ],
    current_version: 2,
    versions: [version(2, 0.8, 1.9), version(1, 0.7, 1.5)],
    ...overrides,
  };
}

export function renderImprovement(handler: Handler = dana) {
  const state: AuthState = {
    session: { access_token: "token" } as unknown as Session,
    handler,
    loading: false,
    configured: true,
    signIn: vi.fn().mockResolvedValue(undefined),
    signOut: vi.fn().mockResolvedValue(undefined),
  };
  return render(
    createElement(
      AuthContext.Provider,
      { value: state },
      createElement(Improvement),
    ),
  );
}

export function mockOverview(data: OverviewData) {
  const fetchMock = vi.fn(() => Promise.resolve(json(data)));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
