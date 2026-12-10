import { useEffect, useState } from "react";

export const statuses = {
  waiting: "Waiting",
  in_progress: "In progress",
  waiting_for_sign_off: "Waiting for sign-off",
  decided: "Decided",
} as const;
export type Status = keyof typeof statuses;

export interface Summary {
  claim_id: string;
  summary: string;
  claim_type: string;
  status: Status;
  amount_claimed: number;
  attempts: number;
}
interface Approval {
  handler_id: string;
  handler: string;
  signed_at: string;
}
export interface Handler {
  handler_id: string;
  name: string;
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
    outcome: "approve" | "decline" | "refer";
    payout: number;
    rationale: string;
    policy_section: string;
  } | null;
  sign_off: Approval | null;
  payment: {
    amount: number;
    paid_at: string;
    sign_off: Approval | null;
  } | null;
  steps: { thread_id: string; message: string; at: string }[];
}
export const money = (amount: number) =>
  amount.toLocaleString("en-US", { style: "currency", currency: "USD" });
export const words = (value: string) => value.replaceAll("_", " ");
export const dateTime = (value: string) =>
  new Date(value).toLocaleString("en-US", {
    dateStyle: "medium",
    timeStyle: "medium",
  });

export async function readApi<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const reply = await fetch("/api/" + path, options);
  if (!reply.ok) throw new Error("The request could not be completed.");
  return (await reply.json()) as T;
}

export function useResource<T>(path: string, interval = 0) {
  const [value, setValue] = useState<T>();
  const [error, setError] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      try {
        const next = await readApi<T>(path, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setValue(next);
          setError(false);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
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
