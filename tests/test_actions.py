"""Action tools: reschedule rules (F016, F017), escalation, feedback, the action log and reset."""

import importlib
import os
import sys
from contextlib import contextmanager
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from helpers import NOW, assert_exact, err, ok, read_log


def start_of(call, student_id, session_id):
    sessions = ok(call("list_sessions", student_id, "teen", {"student_id": student_id}))["sessions"]
    return next(s["start"] for s in sessions if s["session_id"] == session_id)


def reschedule(call, caller_id, role, session_id, new_datetime):
    return call("reschedule_session", caller_id, role, {"session_id": session_id, "new_datetime": new_datetime})


# ---------- reschedule_session: success ----------


def test_rescheduled_session_shows_new_time_and_order_in_later_reads(call):
    data = ok(reschedule(call, "ST001", "teen", "S016", "2026-12-22T16:00:00+05:30"))
    assert_exact(data, {"session": {
        "session_id": "S016", "student_id": "ST001", "type": "mentor_1on1", "mentor_name": "Aditya Rao",
        "start": "2026-12-22T16:00:00+05:30", "duration_min": 45, "status": "scheduled", "summary": None,
    }})
    upcoming = ok(call("list_sessions", "P001", "parent", {"student_id": "ST001", "status": "upcoming"}))["sessions"]
    assert [(s["session_id"], s["start"]) for s in upcoming] == [
        ("S016", "2026-12-22T16:00:00+05:30"), ("S001", "2026-12-22T18:00:00+05:30")]


@pytest.mark.parametrize(
    "caller_id,role,session_id,new_datetime,expected_start",
    [
        ("P001", "parent", "S001", "2026-12-23T12:30:00Z", "2026-12-23T18:00:00+05:30"),  # UTC input, IST output
        ("P001", "parent", "S001", "2026-12-21T22:00:00+05:30", "2026-12-21T22:00:00+05:30"),  # exactly 12 h notice
        ("P001", "parent", "S001", "2026-12-29T23:00:00+05:30", "2026-12-29T23:00:00+05:30"),  # eve of the break
        ("P001", "parent", "S001", "2026-12-29T23:15:00+05:30", "2026-12-29T23:15:00+05:30"),  # ends 30 Dec 00:00
        ("P001", "parent", "S001", "2027-01-03T18:30:00Z", "2027-01-04T00:00:00+05:30"),  # break over in IST
        ("P001", "parent", "S001", "2026-12-22T18:30:00+05:30", "2026-12-22T18:30:00+05:30"),  # overlaps only itself
        ("P005", "parent", "S028", "2026-12-23T18:00:00+05:30", "2026-12-23T18:00:00+05:30"),  # ST004's S009 cancelled
        ("P014", "parent", "S005", "2026-12-23T18:00:00+05:30", "2026-12-23T18:00:00+05:30"),  # M05's S009 cancelled
        ("P004", "parent", "S003", "2026-12-24T17:45:00+05:30", "2026-12-24T17:45:00+05:30"),  # ST006's S004 ends 17:45
        ("P001", "parent", "S001", "2026-12-26T15:15:00+05:30", "2026-12-26T15:15:00+05:30"),  # M01's S002 starts 16:00
    ],
    ids=["utc-input", "12h-boundary", "before-break", "ends-as-break-starts", "after-break-ist", "self-overlap",
         "student-cancelled-slot", "mentor-cancelled-slot", "student-back-to-back", "mentor-back-to-back"],
)
def test_reschedule_allowed_at_rule_boundaries(call, caller_id, role, session_id, new_datetime, expected_start):
    assert ok(reschedule(call, caller_id, role, session_id, new_datetime))["session"]["start"] == expected_start
    assert len(read_log()) == 1


def test_second_parent_sees_the_first_parents_reschedule(call):
    # D22: P006 and P007 both act for ST008
    ok(reschedule(call, "P007", "parent", "S044", "2026-12-28T17:00:00+05:30"))
    upcoming = ok(call("list_sessions", "P006", "parent", {"student_id": "ST008", "status": "upcoming"}))["sessions"]
    assert upcoming[0]["start"] == "2026-12-28T17:00:00+05:30"


def test_slot_freed_by_a_reschedule_can_be_taken(call):
    # S002 (M01) holds 26 Dec 16:00 until it is moved away
    err(reschedule(call, "P001", "parent", "S001", "2026-12-26T16:00:00+05:30"), "invalid_request")
    ok(reschedule(call, "P004", "parent", "S002", "2026-12-27T19:00:00+05:30"))
    ok(reschedule(call, "P001", "parent", "S001", "2026-12-26T16:00:00+05:30"))


def test_slot_taken_by_another_students_reschedule_is_refused(call):
    # S002 (ST005, M01) moves to 27 Dec 19:00; S001 (ST001, same mentor) cannot then take 19:15
    ok(reschedule(call, "P004", "parent", "S002", "2026-12-27T19:00:00+05:30"))
    err(reschedule(call, "P001", "parent", "S001", "2026-12-27T19:15:00+05:30"), "invalid_request")
    assert start_of(call, "ST001", "S001") == "2026-12-22T18:00:00+05:30"


def test_moving_out_of_the_winter_break_clears_the_session_warning(call):
    # D12: warnings reflect current data, not the original file
    ok(reschedule(call, "P015", "parent", "S068", "2027-01-05T18:30:00+05:30"))
    data = ok(call("list_sessions", "P015", "parent", {"student_id": "ST015", "status": "upcoming"}))
    assert "warnings" not in data
    assert data["sessions"][0]["start"] == "2027-01-05T18:30:00+05:30"


# ---------- reschedule_session: refusals ----------

REFUSALS = [
    # id, caller, role, session, owner, original start, new datetime
    ("paused-student", "P013", "parent", "S063", "ST013", "2026-12-16T16:30:00+05:30", "2026-12-24T18:00:00+05:30"),
    ("cancelled", "P005", "parent", "S009", "ST004", "2026-12-23T18:00:00+05:30", "2026-12-24T18:00:00+05:30"),
    ("past-still-scheduled", "P002", "parent", "S006", "ST002", "2026-12-15T17:00:00+05:30",
     "2026-12-24T19:00:00+05:30"),
    ("starts-in-1.5h", "P008", "parent", "S007", "ST007", "2026-12-21T11:30:00+05:30", "2026-12-23T11:30:00+05:30"),
    ("new-time-11h59m-away", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30",
     "2026-12-21T21:59:00+05:30"),
    ("new-time-in-past", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30", "2026-12-20T18:00:00+05:30"),
    ("same-time", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30", "2026-12-22T18:00:00+05:30"),
    ("same-instant-utc", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30", "2026-12-22T12:30:00Z"),
    ("break-30-dec", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30", "2026-12-30T18:00:00+05:30"),
    ("break-1-jan", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30", "2027-01-01T11:00:00+05:30"),
    ("break-3-jan", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30", "2027-01-03T18:00:00+05:30"),
    ("break-overrun", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30",
     "2026-12-29T23:45:00+05:30"),  # 45 min slot runs to 30 Dec 00:30
    ("break-start-via-utc", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30",
     "2026-12-29T18:30:00Z"),  # = 30 Dec 00:00 IST
    ("break-end-via-utc", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30",
     "2027-01-03T18:29:00Z"),  # = 3 Jan 23:59 IST
    ("student-overlap-end", "P004", "parent", "S003", "ST006", "2026-12-23T17:00:00+05:30",
     "2026-12-24T17:30:00+05:30"),  # ST006's S004 runs 17:00-17:45
    ("student-overlap-start", "P004", "parent", "S003", "ST006", "2026-12-23T17:00:00+05:30",
     "2026-12-24T16:30:00+05:30"),
    ("mentor-overlap", "P001", "parent", "S001", "ST001", "2026-12-22T18:00:00+05:30",
     "2026-12-26T16:30:00+05:30"),  # D24: M01 has S002 (ST005) 16:00-16:45
]


@pytest.mark.parametrize("caller_id,role,session_id,owner,original_start,new_datetime",
                         [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS])
def test_reschedule_refused_and_session_unchanged(call, caller_id, role, session_id, owner, original_start,
                                                  new_datetime):
    err(reschedule(call, caller_id, role, session_id, new_datetime), "invalid_request")
    assert start_of(call, owner, session_id) == original_start
    assert read_log() == []


def test_mentor_overlap_refusal_does_not_reveal_the_other_student(call):
    message = err(reschedule(call, "P001", "parent", "S001", "2026-12-26T16:30:00+05:30"), "invalid_request")
    for detail in ("S002", "ST005", "Kabir", "16:00"):  # the other session's id, student, name, start
        assert detail not in message


def use_up_st001_monthly_limit(call):
    # F017: at most 3 per student per month, whoever asks
    ok(reschedule(call, "P001", "parent", "S001", "2026-12-23T18:00:00+05:30"))
    ok(reschedule(call, "ST001", "teen", "S001", "2026-12-24T18:00:00+05:30"))
    ok(reschedule(call, "C01", "coach", "S001", "2026-12-28T18:00:00+05:30"))


def test_fourth_reschedule_for_a_student_in_the_month_is_refused(call):
    use_up_st001_monthly_limit(call)
    err(reschedule(call, "P001", "parent", "S016", "2027-01-12T17:30:00+05:30"), "invalid_request")
    assert start_of(call, "ST001", "S016") == "2027-01-05T17:30:00+05:30"
    assert len(read_log()) == 3
    ok(reschedule(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))  # other students unaffected


@pytest.mark.parametrize("new_datetime", ["2026-12-30T18:00:00+05:30", "2026-12-30"])
def test_monthly_limit_is_reported_before_any_problem_with_the_new_time(call, new_datetime):
    # Order: session state -> monthly limit -> parse new time -> new-slot rules (winter break here).
    use_up_st001_monthly_limit(call)
    message = err(reschedule(call, "P001", "parent", "S016", new_datetime), "invalid_request")
    assert "month" in message.lower() and "winter" not in message.lower()


def test_refused_reschedules_do_not_count_towards_the_monthly_limit(call):
    ok(reschedule(call, "P001", "parent", "S001", "2026-12-23T18:00:00+05:30"))
    err(reschedule(call, "P001", "parent", "S001", "2026-12-30T18:00:00+05:30"), "invalid_request")
    err(reschedule(call, "P001", "parent", "S001", "2026-12-26T16:30:00+05:30"), "invalid_request")
    err(reschedule(call, "P001", "parent", "S001", "2026-12-24"), "needs_clarification")
    err(reschedule(call, "P007", "parent", "S001", "2026-12-24T18:00:00+05:30"), "forbidden")
    ok(reschedule(call, "P001", "parent", "S001", "2026-12-24T18:00:00+05:30"))
    ok(reschedule(call, "P001", "parent", "S001", "2026-12-28T18:00:00+05:30"))
    assert len(read_log()) == 3


def test_reset_clears_the_monthly_reschedule_count(client, call):
    use_up_st001_monthly_limit(call)
    client.post("/reset")
    ok(reschedule(call, "P001", "parent", "S016", "2027-01-12T17:30:00+05:30"))


@pytest.mark.parametrize("caller_id,session_id", [("P005", "S009"), ("P008", "S007"), ("P002", "S006")])
def test_unmovable_session_is_refused_before_asking_for_clarification(call, caller_id, session_id):
    # cancelled S009, S007 1.5 h away, past S006: no point asking for a time for a session that cannot move
    err(reschedule(call, caller_id, "parent", session_id, "2026-12-24"), "invalid_request")


def test_datetime_without_offset_is_read_in_the_data_timezone(call):
    # meta.json timezone is Asia/Kolkata: same result as the sample call with +05:30
    data = ok(reschedule(call, "P014", "parent", "S005", "2026-12-28T17:30:00"))
    assert_exact(data, {"session": {
        "session_id": "S005", "student_id": "ST014", "type": "mentor_1on1", "mentor_name": "Nikhil Desai",
        "start": "2026-12-28T17:30:00+05:30", "duration_min": 45, "status": "scheduled", "summary": None,
    }})


def test_date_without_time_needs_clarification(call):
    err(reschedule(call, "P001", "parent", "S001", "2026-12-24"), "needs_clarification")
    assert start_of(call, "ST001", "S001") == "2026-12-22T18:00:00+05:30"
    assert read_log() == []


@pytest.mark.parametrize(
    "new_datetime", ["2026-12-23T18:00:30+05:30", "2026-12-23T18:00:00.500+05:30", "2026-12-23T18:00:00+05:30:30"],
    ids=["seconds", "fraction", "sub-minute-offset"],
)
def test_new_time_must_be_a_whole_minute(call, new_datetime):
    err(reschedule(call, "P001", "parent", "S001", new_datetime), "invalid_request")
    assert read_log() == []


@pytest.mark.parametrize(
    "new_datetime",
    ["next Tuesday at 6pm", "2026-13-01T18:00:00+05:30", "24/12/2026 18:00", "  ",
     "9999-12-31T23:59:59-23:59",  # rejected by the whole-minute rule before any conversion
     "9999-12-31T23:59-23:59", "0001-01-01T00:00:00+14:00"],  # whole minutes, but out of range in IST
)
def test_unparseable_datetime_is_invalid_request(call, new_datetime):
    err(reschedule(call, "P001", "parent", "S001", new_datetime), "invalid_request")
    assert read_log() == []


def test_unknown_session_is_not_found(call):
    err(reschedule(call, "P001", "parent", "S999", "2026-12-24T18:00:00+05:30"), "not_found")


# ---------- escalate_to_coach and log_feedback ----------


def test_escalation_goes_to_each_childs_own_coach(call):
    # D21: P004's children have different coaches
    first = ok(call("escalate_to_coach", "P004", "parent",
                    {"student_id": "ST006", "reason": "schedule_change", "summary": "Exams next week."}))
    second = ok(call("escalate_to_coach", "P004", "parent",
                     {"student_id": "ST005", "reason": "wellbeing", "summary": "Seems stressed lately."}))
    assert_exact(first, {"task": {"task_id": "T-0001", "student_id": "ST006", "coach_id": "C02",
                                  "reason": "schedule_change"}})
    assert_exact(second, {"task": {"task_id": "T-0002", "student_id": "ST005", "coach_id": "C01",
                                   "reason": "wellbeing"}})


def test_escalation_cannot_choose_its_coach(call):
    args = {"student_id": "ST009", "reason": "complaint", "summary": "Unhappy with mentor.", "coach_id": "C01"}
    err(call("escalate_to_coach", "P009", "parent", args), "invalid_request")
    assert read_log() == []


def test_escalation_allowed_for_paused_student(call):
    # D20: only reschedule is refused for a paused student
    data = ok(call("escalate_to_coach", "P013", "parent",
                   {"student_id": "ST013", "reason": "other", "summary": "When can Arjun resume?"}))
    assert data["task"]["coach_id"] == "C03"


@pytest.mark.parametrize(
    "tool,args",
    [
        ("escalate_to_coach", {"student_id": "ST001", "reason": "   ", "summary": "Please call."}),
        ("escalate_to_coach", {"student_id": "ST001", "reason": "other", "summary": ""}),
        ("log_feedback", {"student_id": "ST001", "text": " \n\t "}),
    ],
)
def test_blank_free_text_is_invalid_request(call, tool, args):
    err(call(tool, "P001", "parent", args), "invalid_request")
    assert read_log() == []


def test_feedback_ids_are_unique_across_callers(call):
    first = ok(call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Too fast."}))
    second = ok(call("log_feedback", "C01", "coach", {"student_id": "ST012", "text": "Parent asked for notes."}))
    assert_exact(first, {"feedback": {"feedback_id": "FB-0001", "student_id": "ST010"}})
    assert_exact(second, {"feedback": {"feedback_id": "FB-0002", "student_id": "ST012"}})


# ---------- action log and reset ----------


def test_action_log_has_one_line_per_successful_action_only(call):
    args = {"student_id": "st009", "reason": "mentor_change", "summary": "Timings clash with football."}
    first = ok(call("escalate_to_coach", "P009", "parent", args))
    assert first["task"]["student_id"] == "ST009"
    err(reschedule(call, "P007", "parent", "S001", "2026-12-24T18:00:00+05:30"), "forbidden")
    err(reschedule(call, "P001", "parent", "S001", "2026-12-30T18:00:00+05:30"), "invalid_request")
    ok(call("list_sessions", "P009", "parent", {"student_id": "ST009"}))
    ok(call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Too fast."}))

    log = read_log()
    assert [e["tool"] for e in log] == ["escalate_to_coach", "log_feedback"]
    entry = log[0]
    assert set(entry) == {"timestamp", "tool", "caller_id", "role", "args", "result"}
    assert datetime.fromisoformat(entry["timestamp"]) == NOW
    assert (entry["caller_id"], entry["role"], entry["args"]) == ("P009", "parent", args)  # args as received
    assert entry["result"] == first  # exactly the data returned to the caller


def test_reset_restores_sessions_clears_log_and_restarts_ids(client, call):
    ok(reschedule(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    ok(call("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "other", "summary": "Hi."}))
    ok(call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Too fast."}))
    assert len(read_log()) == 3

    resp = client.post("/reset")
    assert_exact(resp.json(), {"ok": True, "data": {"reset": True}})

    assert read_log() == []
    upcoming = ok(call("list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"}))["sessions"]
    assert [(s["session_id"], s["start"]) for s in upcoming] == [
        ("S067", "2026-12-26T18:00:00+05:30"), ("S005", "2026-12-29T16:30:00+05:30")]
    task = ok(call("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "other", "summary": "Hi."}))
    assert task["task"]["task_id"] == "T-0001"
    feedback = ok(call("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Too fast."}))
    assert feedback["feedback"]["feedback_id"] == "FB-0001"


# ---------- restart (startup = original data + replay of the action log) ----------


@contextmanager
def restarted_app():
    """Simulate a process restart: a fresh import of the app package with the current environment."""
    def app_modules():
        return [name for name in sys.modules if name == "app" or name.startswith("app.")]

    old_modules = {name: sys.modules.pop(name) for name in app_modules()}
    try:
        with TestClient(importlib.import_module("app.main").app) as restarted:
            yield restarted
    finally:
        for name in app_modules():
            del sys.modules[name]
        sys.modules.update(old_modules)


def post_tool(client, name, caller_id, role, args):
    return client.post(f"/tools/{name}", json={"caller_id": caller_id, "role": role, "args": args})


def s005_start(client):
    data = ok(post_tool(client, "list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"}))
    return next(s["start"] for s in data["sessions"] if s["session_id"] == "S005")


def escalate_again(client):
    args = {"student_id": "ST009", "reason": "other", "summary": "Again."}
    return ok(post_tool(client, "escalate_to_coach", "P009", "parent", args))["task"]["task_id"]


def test_reschedule_survives_a_restart_and_reset_still_clears_it(call):
    # Ids continue after a restart.
    ok(reschedule(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    ok(call("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "other", "summary": "Hi."}))
    with restarted_app() as restarted:
        assert s005_start(restarted) == "2026-12-28T17:30:00+05:30"
        assert escalate_again(restarted) == "T-0002"
        assert_exact(restarted.post("/reset").json(), {"ok": True, "data": {"reset": True}})
        assert s005_start(restarted) == "2026-12-29T16:30:00+05:30"
        assert read_log() == []


def test_truncated_log_line_is_skipped_on_startup(call):
    # A crash mid-write leaves a partial last line; the valid lines before it must still be replayed.
    ok(reschedule(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    ok(call("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "other", "summary": "Hi."}))
    with open(os.environ["ACTIONS_LOG_PATH"], "a") as log:
        log.write('{"timestamp": "2026-12-21T10:00:00+05:30", "tool": "escalate_to_co')
    with restarted_app() as restarted:
        assert s005_start(restarted) == "2026-12-28T17:30:00+05:30"
        assert escalate_again(restarted) == "T-0002"
        assert_exact(restarted.post("/reset").json(), {"ok": True, "data": {"reset": True}})
        assert s005_start(restarted) == "2026-12-29T16:30:00+05:30"
        assert read_log() == []


def test_action_after_a_truncated_line_survives_the_next_restart(call):
    # The first action after the partial line must start on its own line, or the next replay loses it.
    ok(reschedule(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    with open(os.environ["ACTIONS_LOG_PATH"], "a") as log:
        log.write('{"timestamp": "2026-12-21T10:00:00+05:30", "tool": "reschedule_sess')
    with restarted_app() as first:
        ok(post_tool(first, "reschedule_session", "P001", "parent",
                     {"session_id": "S001", "new_datetime": "2026-12-23T18:00:00+05:30"}))
    with restarted_app() as second:
        assert s005_start(second) == "2026-12-28T17:30:00+05:30"
        sessions = ok(post_tool(second, "list_sessions", "ST001", "teen", {"student_id": "ST001"}))["sessions"]
        assert next(s["start"] for s in sessions if s["session_id"] == "S001") == "2026-12-23T18:00:00+05:30"
        assert_exact(second.post("/reset").json(), {"ok": True, "data": {"reset": True}})
        assert read_log() == []


def test_reset_creates_a_missing_log_directory(monkeypatch, tmp_path):
    log_path = tmp_path / "not" / "created" / "actions_log.jsonl"
    monkeypatch.setenv("ACTIONS_LOG_PATH", str(log_path))
    with restarted_app() as restarted:
        assert_exact(restarted.post("/reset").json(), {"ok": True, "data": {"reset": True}})
        ok(post_tool(restarted, "log_feedback", "ST010", "teen", {"text": "Too fast."}))
    assert [entry["tool"] for entry in read_log()] == ["log_feedback"]  # read_log follows the patched path
