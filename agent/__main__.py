"""Start a queue or single-claim run through the agent service."""

import argparse
import os

import httpx

from backend.notify import DEFAULT_AGENT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claim_id", nargs="?")
    parser.add_argument(
        "--limit", type=int, default=0, help="Cap the queue at this many claims"
    )
    args = parser.parse_args(argv)
    if args.limit < 0 or (args.claim_id and args.limit):
        parser.error("Use a nonnegative limit with a queue run.")
    url = os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT)
    timeout = httpx.Timeout(30.0, read=None)
    if args.claim_id:
        response = httpx.post(f"{url}/runs/claims/{args.claim_id}", timeout=timeout)
    else:
        response = httpx.post(
            f"{url}/runs/queue", json={"limit": args.limit}, timeout=timeout
        )
    if response.is_error:
        message = response.reason_phrase
        if "application/json" in response.headers.get("content-type", ""):
            message = response.json().get("detail", message)
        print(message)
        return 1
    result = response.json()
    if args.claim_id:
        print(f"{args.claim_id}: {result['status']}")
    else:
        print(
            f"Run {result['run_id']}: {len(result['claims'])} claims. "
            + ", ".join(result["claims"])
        )
    failures = result.get("errors") or result.get("error")
    if failures:
        print(failures)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
