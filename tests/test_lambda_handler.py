import json
import random
import urllib.error

import handler
import pytest


def call(mode=None, **params):
    query = {k: str(v) for k, v in params.items()}
    if mode:
        query["mode"] = mode
    resp = handler.lambda_handler({"queryStringParameters": query}, None)
    return resp["statusCode"], json.loads(resp["body"])


# ---- pure model functions ------------------------------------------------------
@pytest.mark.parametrize("hour", [0, 3, 5.9, 18.1, 23])
def test_no_solar_at_night(hour):
    assert handler.solar_power(hour) == 0.0


def test_solar_peaks_at_noon():
    rng = random.Random(0)
    noon = handler.solar_power(12, rng=random.Random(0))
    morning = handler.solar_power(8, rng=rng)
    assert noon > morning


def test_wind_is_clamped_to_capacity():
    rng = random.Random(1)
    for hour in range(24):
        assert 0.0 <= handler.wind_power(hour, capacity_kw=50, speed_factor=5, rng=rng) <= 50


def test_carbon_has_evening_peak():
    assert handler.carbon_intensity(19) > handler.carbon_intensity(3)


# ---- guardrail policy ------------------------------------------------------------
@pytest.mark.parametrize(
    "carbon, solar, queue, battery, expected",
    [
        (600, 10, 100, 50, handler.DEFER),  # dirty grid, no sun
        (300, 30, 480, 10, handler.BOOST),  # critical backlog with some sun
        (300, 400, 10, 10, handler.BOOST),  # abundant solar
        (600, 10, 480, 90, handler.DEFER),  # dirty-grid rule is checked first
    ],
)
def test_decide_action(carbon, solar, queue, battery, expected):
    assert handler.decide_action(carbon, solar, queue, battery) == expected


# ---- HTTP contract ---------------------------------------------------------------
def test_default_mode_is_forecast():
    status, body = call(hour=14)
    assert status == 200
    assert body["source"] == "simulation"
    assert set(body) >= {"solar_kw", "wind_kw", "carbon_g_per_kwh"}


def test_allocate_returns_action_label():
    status, body = call("allocate", carbon=600, solar=5)
    assert status == 200
    assert body["action"] == "defer"


def test_json_body_is_accepted():
    event = {"body": json.dumps({"mode": "allocate", "solar": 500})}
    resp = handler.lambda_handler(event, None)
    assert json.loads(resp["body"])["action"] == "boost"


@pytest.mark.parametrize(
    "params",
    [{"hour": "abc"}, {"hour": 25}, {"mode": "nope"}],
)
def test_bad_input_returns_400(params):
    status, body = call(**params)
    assert status == 400
    assert "error" in body


def test_invalid_json_body_returns_400():
    resp = handler.lambda_handler({"body": "{not json"}, None)
    assert resp["statusCode"] == 400


def test_upstream_failure_returns_502(monkeypatch):
    def boom(*_a, **_kw):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(handler.urllib.request, "urlopen", boom)
    status, body = call("weather")
    assert status == 502
