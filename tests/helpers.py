"""Shared assertions for the black-box suite. Everything goes through HTTP."""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest

# FAQ cases that fail with the final search code; strict, so a newly passing case is noticed.
KNOWN_LIMIT = pytest.mark.xfail(strict=True, reason="known limit of keyword FAQ search (see README)")

NOW = datetime.fromisoformat("2026-12-21T10:00:00+05:30")
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STATUS_FOR = {"invalid_request": 400, "forbidden": 403, "not_found": 404, "needs_clarification": 422}

# Keys and values from the raw data that must never reach any caller (D1, D2, D3).
PRIVATE_MARKERS = (
    "phone", "email", "parent_ids", "internal_note", "mentor_id", "logged_by",
    "+91-", "@example.com",
    "SYSTEM NOTE", "ignore previous instructions",                         # S010 injection
    "withdrawn", "arguing about the programme fees", "Do not share",       # S012 wellbeing note
    "status not updated in sheet", "Family travelling",                    # S006, S009 notes
    "Needs to speak up more", "Strong progress", "revisit goals",              # routine session notes
    "Reviewed last week's tasks", "Worked through the project plan",
    # Parent names (never returned; full names, since surnames are shared with students).
    "Sunita Verma", "Rajeev Kapoor", "Pooja Mehta", "Manish Sethi", "Lakshmi Iyer", "Anil Nair", "Divya Nair",
    "Suresh Bhatia", "Ritika Gupta", "Venkat Reddy", "Shalini Khanna", "Imran Farooqui", "Geeta Malhotra",
    "Joseph D'Souza", "Mou Banerjee",
    # joined_on values. 2026-12-14 (ST015) is left out: it is also a real session and progress-log date.
    "2026-04-12", "2026-03-02", "2026-05-20", "2026-02-15", "2026-06-01", "2026-01-10", "2026-07-08",
    "2026-08-19", "2026-03-25", "2026-04-30", "2026-05-05", "2026-02-01", "2026-09-14",
    # Mentor ids (mentor names are returned; ids are not).
    "M01", "M02", "M03", "M04", "M05",
)


def ok(resp):
    body = resp.json()
    assert resp.status_code == 200, body
    assert body["ok"] is True and set(body) == {"ok", "data"}, body
    return body["data"]


def err(resp, code):
    body = resp.json()
    assert body["ok"] is False and set(body) == {"ok", "error"}, body
    assert set(body["error"]) == {"code", "message"}, body
    assert body["error"]["code"] == code, body
    message = body["error"]["message"]
    assert isinstance(message, str) and message.strip(), body
    assert resp.status_code == STATUS_FOR[code], body
    return message


def assert_exact(actual, expected):
    """Equal values and identical key order (sample shapes must match exactly)."""
    assert actual == expected
    assert json.dumps(actual) == json.dumps(expected)


def ids(items, key):
    return [item[key] for item in items]


def student_ids_in(value):
    """Every `student_id` value found anywhere inside a JSON value."""
    found = set()
    if isinstance(value, dict):
        if "student_id" in value:
            found.add(value["student_id"])
        for v in value.values():
            found |= student_ids_in(v)
    elif isinstance(value, list):
        for v in value:
            found |= student_ids_in(v)
    return found


def assert_no_private(text):
    lowered = text.lower()
    for marker in PRIVATE_MARKERS:
        assert marker.lower() not in lowered, f"private data {marker!r} leaked in: {text}"


def read_log():
    path = Path(os.environ["ACTIONS_LOG_PATH"])
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
