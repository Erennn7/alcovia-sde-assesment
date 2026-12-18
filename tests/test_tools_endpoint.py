"""GET /tools: what a model reads to pick a tool and build its arguments."""

import json
import re

import jsonschema
import pytest

from helpers import DATA_DIR, assert_no_private

# tool: (documented args, required args). student_id is never required: it has defaulting rules.
DOCUMENTED = {
    "list_students": ({"name"}, set()),
    "get_roadmap": ({"student_id"}, set()),
    "list_sessions": ({"student_id", "status"}, set()),
    "get_progress": ({"student_id", "from", "to"}, set()),
    "search_faqs": ({"query"}, {"query"}),
    "reschedule_session": ({"session_id", "new_datetime"}, {"session_id", "new_datetime"}),
    "escalate_to_coach": ({"student_id", "reason", "summary"}, {"reason", "summary"}),
    "log_feedback": ({"student_id", "text"}, {"text"}),
}


def get_tools(client):
    resp = client.get("/tools")
    assert resp.status_code == 200
    return resp


@pytest.fixture
def tools(client):
    return {t["name"]: t for t in get_tools(client).json()["tools"]}


def test_lists_exactly_the_eight_tools_without_envelope(client):
    body = get_tools(client).json()
    assert list(body) == ["tools"]
    assert sorted(t["name"] for t in body["tools"]) == sorted(DOCUMENTED)
    assert all(set(t) == {"name", "description", "input_schema"} for t in body["tools"])


def test_tool_text_carries_no_private_data(client):
    assert_no_private(get_tools(client).text)


def test_reschedule_description_states_the_enforced_rule_values(tools):
    # F017: 12 h notice, 3 per month. F016: no sessions 30 Dec - 3 Jan.
    text = tools["reschedule_session"]["description"]
    assert re.search(r"\b12\s*(h|hours?)\b", text, re.IGNORECASE)
    assert re.search(r"\b3\b[^.]*\bmonth", text, re.IGNORECASE)
    assert "30 Dec" in text and "3 Jan" in text


def test_descriptions_state_now_with_its_weekday(client):
    # meta.json now = 2026-12-21T10:00+05:30, a Monday
    assert "Monday 21 Dec 2026" in get_tools(client).text


@pytest.mark.parametrize("name", sorted(DOCUMENTED))
def test_tool_has_description_and_strict_schema_for_documented_args(tools, name):
    tool = tools[name]
    assert isinstance(tool["description"], str) and tool["description"].strip()
    schema = tool["input_schema"]
    jsonschema.validators.validator_for(schema).check_schema(schema)
    properties, required = DOCUMENTED[name]
    assert schema["type"] == "object"
    assert set(schema["properties"]) == properties
    assert set(schema.get("required", [])) == required
    assert schema["additionalProperties"] is False


def test_session_status_schema_allows_only_upcoming_or_past(tools):
    assert set(tools["list_sessions"]["input_schema"]["properties"]["status"]["enum"]) == {"upcoming", "past"}


SAMPLES = json.loads((DATA_DIR / "sample_calls.json").read_text())


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_sample_args_validate_against_the_published_schema(tools, sample):
    jsonschema.validate(sample["request"]["args"], tools[sample["tool"]]["input_schema"])
