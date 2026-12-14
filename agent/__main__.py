"""Start a single-claim run through the agent service."""

import argparse
import os

import httpx

from backend.notify import DEFAULT_AGENT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claim_id")
    args = parser.parse_args(argv)
    url = os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT)
    timeout = httpx.Timeout(30.0, read=None)
    response = httpx.post(f"{url}/runs/claims/{args.claim_id}", timeout=timeout)
    if response.is_error:
        message = response.reason_phrase
        if "application/json" in response.headers.get("content-type", ""):
            message = response.json().get("detail", message)
        print(message)
        return 1
    result = response.json()
    print(f"{args.claim_id}: {result['status']}")
    failures = result.get("error")
    if failures:
        print(failures)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
