"""Carbon-aware scheduling API (AWS Lambda behind an API Gateway HTTP API).

Routes are selected with the ``mode`` parameter (query string or JSON body):

* ``forecast`` (default) - simulated solar / wind / grid-carbon forecast for an hour
* ``weather``            - real observations from the Open-Meteo archive API
* ``allocate``           - scheduling decision (Boost / Eco / Defer) for the current state

The function is dependency-free (standard library only) so the deployment
package stays a few KB and cold starts stay fast.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

OPEN_METEO_URL = "https://archive-api.open-meteo.com/v1/archive"
DEFAULT_LAT, DEFAULT_LON = 39.0438, -77.4874  # Northern Virginia data-centre region
HTTP_TIMEOUT_S = float(os.environ.get("HTTP_TIMEOUT_S", "5"))

# Scheduling actions (same ids as the RL environment in simulation/environment.py)
BOOST, ECO, DEFER = 0, 1, 2
ACTION_LABELS = {BOOST: "boost", ECO: "eco", DEFER: "defer"}


class BadRequest(ValueError):
    """Raised for invalid client input; mapped to HTTP 400."""


# --------------------------------------------------------------------------- model
def solar_power(
    hour: float, capacity_kw: float = 100.0, cloud_cover: float = 0.0, rng: random.Random | None = None
) -> float:
    """Gaussian solar curve peaking at 12:00, zero outside 06:00-18:00."""
    if hour < 6 or hour > 18:
        return 0.0
    intensity = math.exp(-0.5 * ((hour - 12.0) / 2.5) ** 2)
    noise = (rng or random).gauss(0, 2)
    return max(0.0, capacity_kw * intensity * (1.0 - cloud_cover) + noise)


def wind_power(
    hour: float, capacity_kw: float = 100.0, speed_factor: float = 0.5, rng: random.Random | None = None
) -> float:
    """Slow sine-wave base load plus random gusts, clamped to capacity."""
    base = math.sin(hour / 4.0) * 0.2 + 0.5
    gust = (rng or random).gauss(0, 0.1)
    return capacity_kw * max(0.0, min(1.0, base + speed_factor + gust))


def carbon_intensity(hour: float) -> float:
    """Grid carbon intensity (gCO2/kWh) with morning and evening peaks."""
    morning = 100 * math.exp(-0.5 * ((hour - 9) / 1.5) ** 2)
    evening = 150 * math.exp(-0.5 * ((hour - 19) / 2.0) ** 2)
    return 400.0 + morning + evening


def decide_action(carbon: float, solar: float, queue: float, battery: float) -> int:
    """Deterministic guardrails (same rules as the original cloud allocator).

    Rules are checked in order; with no rule firing the default is BOOST,
    matching the behaviour when no trained policy is available.
    """
    if carbon > 500 and solar < 50:
        return DEFER  # dirty grid and no sun: hold non-urgent work
    if queue > 450 and (solar > 20 or battery > 40):
        return BOOST  # backlog is critical and there is some clean energy
    if solar > 350:
        return BOOST  # abundant free energy
    return BOOST


# --------------------------------------------------------------------------- input
def _params(event: dict) -> dict:
    params: dict = dict(event.get("queryStringParameters") or {})
    body = event.get("body")
    if body:
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise BadRequest("body must be valid JSON") from exc
        if isinstance(data, dict):
            params.update(data)
    return params


def _number(params: dict, name: str, default: float, lo: float, hi: float) -> float:
    raw = params.get(name, default)
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"'{name}' must be a number") from exc
    if not lo <= value <= hi:
        raise BadRequest(f"'{name}' must be between {lo} and {hi}")
    return value


# --------------------------------------------------------------------------- routes
def _forecast(params: dict) -> dict:
    hour = _number(params, "hour", 12, 0, 23)
    return {
        "source": "simulation",
        "hour": hour,
        "solar_kw": round(solar_power(hour), 2),
        "wind_kw": round(wind_power(hour), 2),
        "carbon_g_per_kwh": round(carbon_intensity(hour), 2),
    }


def _weather(params: dict) -> dict:
    lat = _number(params, "lat", DEFAULT_LAT, -90, 90)
    lon = _number(params, "lon", DEFAULT_LON, -180, 180)
    end = datetime.now(UTC).date()
    query = urllib.parse.urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "start_date": (end - timedelta(days=1)).isoformat(),
            "end_date": end.isoformat(),
            "hourly": "temperature_2m,direct_radiation,wind_speed_10m",
            "timezone": "UTC",
        }
    )
    with urllib.request.urlopen(f"{OPEN_METEO_URL}?{query}", timeout=HTTP_TIMEOUT_S) as resp:
        return {"source": "open-meteo", "data": json.loads(resp.read().decode())}


def _allocate(params: dict) -> dict:
    carbon = _number(params, "carbon", 200, 0, 2000)
    solar = _number(params, "solar", 0, 0, 100_000)
    queue = _number(params, "queue", 10, 0, 1_000_000)
    battery = _number(params, "battery", 50, 0, 100_000)
    action = decide_action(carbon, solar, queue, battery)
    return {
        "source": "guardrail-policy",
        "action_id": action,
        "action": ACTION_LABELS[action],
        "inputs": {"carbon": carbon, "solar": solar, "queue": queue, "battery": battery},
    }


ROUTES = {"forecast": _forecast, "weather": _weather, "allocate": _allocate}


def _response(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def lambda_handler(event: dict, context: object) -> dict:
    try:
        params = _params(event or {})
        mode = str(params.get("mode", "forecast"))
        route = ROUTES.get(mode)
        if route is None:
            raise BadRequest(f"unknown mode '{mode}', expected one of {sorted(ROUTES)}")
        return _response(200, route(params))
    except BadRequest as exc:
        return _response(400, {"error": str(exc)})
    except urllib.error.URLError as exc:
        logger.warning("upstream weather API failed: %s", exc)
        return _response(502, {"error": "weather provider unavailable"})
    except Exception:  # noqa: BLE001 - last-resort guard, details go to CloudWatch only
        logger.exception("unhandled error")
        return _response(500, {"error": "internal error"})
