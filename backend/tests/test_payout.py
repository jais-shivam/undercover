import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.payout import Calculation, calculate
from backend.source import read_json


def line(kind="expense", amount: float = 1000, quantity=1, nights=0, hours=0):
    return dict(
        description=kind,
        kind=kind,
        amount=amount,
        quantity=quantity,
        nights=nights,
        hours=hours,
    )


def test_suitcase():
    body = {
        "policy_id": "POL-2007",
        "benefit": "baggage",
        "paid_by_others": 100,
        "lines": [line("item", 239.99), line("item", 74.97, 3)],
    }
    response = TestClient(app).post("/api/payouts/calculate", json=body)
    assert response.status_code == 200
    result = response.json()
    assert result["payout"] == 24.97
    assert result["needs_sign_off"] is False
    assert len(result["calculation"]) == 4


@pytest.mark.parametrize(
    ("benefit", "lines", "refund", "expected"),
    [
        ("emergency_medical", [line(amount=1000.01)], 0, 1000.01),
        ("emergency_medical", [line()], 0, 1000),
        ("baggage", [line("cash", 80), line("cash", 90)], 0, 100),
        ("baggage", [line("electronics", 2000)], 0, 1200),
        ("trip_delay", [line("hotel", 900, nights=1)], 0, 350),
        ("trip_delay", [line("meals_without_receipts", 900, hours=25)], 0, 70),
        ("trip_interruption", [line(amount=9000)], 0, 1400),
        ("passport", [line()], 0, 400),
        ("passport", [line(amount=25)], 30, 0),
        ("passport", [line(amount=9.999)], 0, 10),
    ],
)
def test_rules(benefit, lines, refund, expected):
    policy = {
        "plan": "first",
        "travelers": ["A"],
        "add_ons": ["electronics_plus"],
        "trip": {"trip_cost": 1400},
    }
    request = Calculation.model_validate(
        dict(policy_id="P", benefit=benefit, lines=lines, paid_by_others=refund)
    )
    plans = read_json("plans.json")
    result = calculate(request, policy, plans, 1000)
    assert result["payout"] == expected
    assert result["needs_sign_off"] == (expected > 1000)
    assert calculate(request, policy, plans, expected)["needs_sign_off"] is False
