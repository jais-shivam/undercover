from pathlib import Path
from typing import Any, cast

from fastapi.testclient import TestClient

from backend import dashboard
from backend.main import app, handler

client = TestClient(app)


def invoke(path: str) -> dict:
    return handler(function_url_event(path), cast(Any, None))


def function_url_event(path: str) -> dict:
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "example.lambda-url.us-east-1.on.aws"},
        "requestContext": {
            "accountId": "123456789012",
            "apiId": "example",
            "domainName": "example.lambda-url.us-east-1.on.aws",
            "domainPrefix": "example",
            "http": {
                "method": "GET",
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "test",
            },
            "requestId": "request-id",
            "routeKey": "$default",
            "stage": "$default",
            "time": "20/Dec/2026:00:00:00 +0000",
            "timeEpoch": 1,
        },
        "isBase64Encoded": False,
    }


def stand_in_build(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>dashboard</html>", encoding="utf-8")
    (root / "assets" / "app.js").write_text("console.log('ok')", encoding="utf-8")
    return root


def test_lambda_handler_answers_health():
    response = invoke("/api/health")
    assert response["statusCode"] == 200
    assert response["body"] == '{"status":"ok"}'


def test_lambda_handler_serves_the_dashboard_build(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard, "DASHBOARD_DIR", stand_in_build(tmp_path))
    root = invoke("/")
    assert root["statusCode"] == 200
    assert "<html>dashboard</html>" in root["body"]
    page = invoke("/claims/CLM-1001")
    assert page["statusCode"] == 200
    assert "<html>dashboard</html>" in page["body"]
    asset = invoke("/assets/app.js")
    assert asset["statusCode"] == 200
    assert asset["body"] == "console.log('ok')"


def test_static_dashboard_serves_assets_and_spa_fallbacks(monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard, "DASHBOARD_DIR", stand_in_build(tmp_path))
    root = client.get("/")
    assert root.status_code == 200
    assert root.text == "<html>dashboard</html>"
    page = client.get("/claims/CLM-1001")
    assert page.status_code == 200
    assert page.text == "<html>dashboard</html>"
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert asset.text == "console.log('ok')"
    missing = client.get("/api/not-a-route")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/json")


def test_without_a_dashboard_build_the_backend_behavior_is_unchanged(monkeypatch):
    monkeypatch.setattr(dashboard, "DASHBOARD_DIR", Path("/does-not-exist/undercover"))
    assert client.get("/").status_code == 404
    assert client.get("/claims/CLM-1001").status_code == 404
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/not-a-route").status_code == 404
