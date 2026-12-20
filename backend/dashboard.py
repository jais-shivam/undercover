"""Serve the built dashboard from the backend when it is present."""

from pathlib import Path

from fastapi.responses import FileResponse

DASHBOARD_DIR = Path(__file__).resolve().parents[1] / "dashboard" / "dist"


def response(path: str) -> FileResponse | None:
    """Return a built asset or the SPA page, when a dashboard build exists."""
    root = DASHBOARD_DIR.resolve()
    if not root.is_dir():
        return None
    requested = (root / path).resolve()
    if requested.is_relative_to(root) and requested.is_file():
        return FileResponse(requested)
    index = root / "index.html"
    if index.is_file():
        return FileResponse(index)
    return None
