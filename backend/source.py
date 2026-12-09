"""Read the insurer's explicit seed inputs."""

import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"


def read_json(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))
