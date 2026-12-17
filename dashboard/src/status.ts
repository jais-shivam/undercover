import type { Status } from "./claims";

export type StatusTone =
  "neutral" | "running" | "waiting" | "finished" | "stopped";

export function claimTone(status: Status): StatusTone {
  if (status === "in_progress") return "running";
  if (status === "waiting_for_sign_off") return "waiting";
  if (status === "decided") return "finished";
  return "neutral";
}
