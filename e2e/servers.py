"""Isolated Playwright backend and recording sign-off receiver."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import uvicorn
from fastapi import FastAPI

from backend.seed import seed

receiver = FastAPI()
notifications = []


@receiver.get("/notifications")
def received():
    return notifications


@receiver.post("/claims/{claim_id}/resume", status_code=202)
def resume(claim_id: str):
    response = httpx.get(f"http://127.0.0.1:8010/api/claims/{claim_id}", timeout=5)
    response.raise_for_status()
    claim = response.json()
    notifications.append(
        {
            "claim_id": claim_id,
            "status": claim["status"],
            "sign_off": claim["sign_off"],
            "payment": claim["payment"],
        }
    )
    return {"claim_id": claim_id}


if __name__ == "__main__":
    if sys.argv[1] == "receiver":
        uvicorn.run(receiver, host="127.0.0.1", port=8003)
    else:
        with TemporaryDirectory() as folder:
            os.environ.pop("DATABASE_URL", None)
            os.environ["UNDERCOVER_SQLITE"] = str(Path(folder) / "claims.sqlite3")
            os.environ["UNDERCOVER_AGENT"] = "http://127.0.0.1:8003"
            seed()
            uvicorn.run("backend.main:app", host="127.0.0.1", port=8010)
