"""Accept only predefined health examples in the public prototype."""

import re

from starlette.requests import Request

STARTS = {"2020-01-01", "2020-01-29", "2020-02-26", "2020-03-25"}
ENDS = {"2020-01-05", "2020-02-02", "2020-03-01", "2020-03-29"}
RECORD = re.compile(r"/api/v1/(periods|symptoms|bleeding)/[0-9a-fA-F-]{36}(/end)?")


def matches_fixture(kind, body):
    if kind == "end":
        return set(body) == {"date"} and body["date"] in ENDS
    if body.get("timezone") != "UTC":
        return False
    if kind == "periods":
        if "start_date" in body:
            return (
                set(body) == {"start_date", "end_date", "timezone"}
                and body["start_date"] in STARTS
                and (body["end_date"] is None or body["end_date"] in ENDS)
            )
        return set(body) == {"date", "timezone"} and body["date"] in STARTS
    day = body.get("date")
    if day not in STARTS:
        return False
    body = {k: v for k, v in body.items() if k not in {"date", "timezone", "period_id"}}
    if kind == "symptoms":
        return body in (
            {"kind": "cramps", "severity": 3},
            {"kind": "fatigue", "severity": 0},
        )
    return body == {"flow": "light"} or (
        body.get("window_start") == f"{day}T09:00:00Z"
        and body
        == {
            "flow": "moderate",
            "overflow": False,
            "leakage_count": 0,
            "product_type": "pad",
            "product_change_count": 1,
            "window_start": body.get("window_start"),
            "observation_minutes": 60,
            "window_complete": True,
        }
    )


async def allowed_prototype_write(request: Request) -> bool:
    method, path = request.method, request.url.path
    if method in {"GET", "HEAD", "OPTIONS"}:
        return True
    if method == "POST" and path in {"/api/v1/auth/register", "/api/v1/auth/login"}:
        return True
    if method == "DELETE" and path == "/api/v1/auth/session":
        return True
    record = RECORD.fullmatch(path)
    if record and method == "DELETE":
        return record[2] is None
    if method == "POST" and path in {
        "/api/v1/periods",
        "/api/v1/symptoms",
        "/api/v1/bleeding",
    }:
        kind = path.rsplit("/", 1)[1]
    elif record and method == "PUT":
        kind = "end" if record[2] and record[1] == "periods" else record[1]
    else:
        return False
    try:
        body = await request.json()
        if not isinstance(body, dict):
            return False
        if method == "PUT" and kind != "end":
            body = {k: v for k, v in body.items() if k != "expected_revision"}
        return matches_fixture(kind, body)
    except (ValueError, TypeError):
        return False
