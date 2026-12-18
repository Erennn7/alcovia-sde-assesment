"""Each messy-data finding (D5-D24 in CLAUDE.md) handled as specified. Expected values derived by hand."""

import re

import pytest

from helpers import err, ids, ok

COACH_OF = {
    "ST001": "C01", "ST002": "C01", "ST005": "C01", "ST008": "C01", "ST012": "C01",
    "ST003": "C02", "ST006": "C02", "ST009": "C02", "ST011": "C02", "ST014": "C02",
    "ST004": "C03", "ST007": "C03", "ST010": "C03", "ST013": "C03", "ST015": "C03",
}

# student: (upcoming, past), both sorted by start. now = 2026-12-21T10:00+05:30.
SESSIONS = {
    "ST001": (["S001", "S016"], ["S015", "S014", "S013"]),
    "ST002": (["S020"], ["S019", "S006", "S017", "S018"]),        # D10: S006 past but "scheduled"
    "ST003": (["S024"], ["S022", "S021", "S010", "S023"]),
    "ST004": (["S028"], ["S025", "S026", "S027"]),                # D11: future cancelled S009 in neither
    "ST005": (["S032", "S002"], ["S030", "S029", "S031"]),        # file order is S002 before S032
    "ST006": (["S003", "S004", "S036"], ["S035", "S034", "S033"]),
    "ST007": (["S007", "S040"], ["S037", "S038", "S039"]),        # D9: S007 06:00Z = 11:30 IST, after now
    "ST008": (["S044"], ["S041", "S042", "S043", "S012"]),
    "ST009": (["S048"], ["S045", "S046", "S011", "S047"]),
    "ST010": (["S052"], ["S049", "S050", "S051", "S008"]),        # D9: S008 12:30Z = 18:00 IST on 20 Dec
    "ST011": (["S056"], ["S054", "S055", "S053"]),
    "ST012": (["S060"], ["S058", "S059", "S057"]),                # D8: duplicate S057 appears once
    "ST013": ([], ["S062", "S061", "S063"]),
    "ST014": (["S067", "S005"], ["S064", "S066", "S065"]),        # file order is S005 before S067
    "ST015": (["S068"], []),                                      # D12: 3 Jan, inside the winter break
}
ALL = {s: past + (["S009"] if s == "ST004" else []) + up for s, (up, past) in SESSIONS.items()}
# (student, status filter) -> session the warning must name; no entry means no "warnings" key at all.
WARNED = {("ST002", "past"): "S006", ("ST002", None): "S006", ("ST015", "upcoming"): "S068", ("ST015", None): "S068"}

# Full progress order per student: by date, then log_id (D13, D14, D15).
PROGRESS = {
    "ST001": ["L001", "L003", "L002", "L004"],
    "ST002": ["L008", "L007", "L005", "L006", "L057"],
    "ST003": ["L010", "L009", "L011", "L012"],
    "ST004": ["L014", "L016", "L015", "L013"],
    "ST005": ["L017", "L019", "L018", "L020"],
    "ST006": ["L021", "L024", "L022", "L023"],
    "ST007": ["L026", "L025", "L027", "L028"],
    "ST008": ["L032", "L029", "L030", "L031"],
    "ST009": ["L036", "L033", "L035", "L034"],
    "ST010": ["L038", "L037", "L039", "L040"],
    "ST011": ["L044", "L042", "L041", "L043"],    # L042 09/11/2026 is 9 Nov, not 11 Sep
    "ST012": ["L045", "L046", "L047", "L048"],
    "ST013": ["L052", "L050", "L049", "L051"],
    "ST014": ["L054", "L053", "L056", "L055"],
    "ST015": [],                                  # D19: nothing logged yet
}

IST_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$")


@pytest.mark.parametrize("status", ["upcoming", "past", None])
@pytest.mark.parametrize("student_id", sorted(SESSIONS))
def test_sessions_per_student_status_filter_order_and_warnings(call, student_id, status):
    args = {"student_id": student_id} | ({"status": status} if status else {})
    data = ok(call("list_sessions", COACH_OF[student_id], "coach", args))
    upcoming, past = SESSIONS[student_id]
    expected = {"upcoming": upcoming, "past": past, None: ALL[student_id]}[status]
    assert ids(data["sessions"], "session_id") == expected
    if (student_id, status) in WARNED:
        assert data["warnings"] and all(isinstance(w, str) and w.strip() for w in data["warnings"])
        assert WARNED[student_id, status] in " ".join(data["warnings"])
    else:
        assert "warnings" not in data


def test_future_cancelled_session_is_listed_only_without_status_filter(call):
    # D11
    sessions = ok(call("list_sessions", "P005", "parent", {"student_id": "ST004"}))["sessions"]
    s009 = next(s for s in sessions if s["session_id"] == "S009")
    assert (s009["status"], s009["start"]) == ("cancelled", "2026-12-23T18:00:00+05:30")


@pytest.mark.parametrize(
    "student_id,status,session",
    [
        ("ST007", "upcoming", {"session_id": "S007", "student_id": "ST007", "type": "mentor_1on1",
                               "mentor_name": "Aditya Rao", "start": "2026-12-21T11:30:00+05:30",
                               "duration_min": 45, "status": "scheduled", "summary": None}),
        ("ST010", "past", {"session_id": "S008", "student_id": "ST010", "type": "mentor_1on1",
                           "mentor_name": "Sneha Pillai", "start": "2026-12-20T18:00:00+05:30",
                           "duration_min": 45, "status": "completed",
                           "summary": "Reviewed progress and set tasks for next week."}),
    ],
)
def test_utc_stored_start_is_rendered_in_ist(call, student_id, status, session):
    # D9: S007 stored 2026-12-21T06:00:00Z, S008 stored 2026-12-20T12:30:00Z
    sessions = ok(call("list_sessions", student_id, "teen", {"student_id": student_id, "status": status}))["sessions"]
    assert session in sessions


def test_every_session_start_uses_the_ist_offset(call):
    count = 0
    for student_id, coach_id in COACH_OF.items():
        for s in ok(call("list_sessions", coach_id, "coach", {"student_id": student_id}))["sessions"]:
            assert IST_STAMP.match(s["start"]), s
            count += 1
    assert count == 68  # 69 records minus the duplicate S057 (D8)


@pytest.mark.parametrize("student_id", sorted(PROGRESS))
def test_progress_is_complete_sorted_and_iso_dated(call, student_id):
    entries = ok(call("get_progress", COACH_OF[student_id], "coach", {"student_id": student_id}))["entries"]
    assert ids(entries, "log_id") == PROGRESS[student_id]
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["date"]) for e in entries)
    assert {e["student_id"] for e in entries} <= {student_id}


@pytest.mark.parametrize(
    "student_id,log_id,day",
    [("ST002", "L006", "2026-12-17"), ("ST006", "L023", "2026-12-07"), ("ST011", "L042", "2026-11-09")],
)
def test_dd_mm_yyyy_dates_are_parsed_day_first(call, student_id, log_id, day):
    # D13: stored as 17/12/2026, 07/12/2026, 09/11/2026
    args = {"student_id": student_id, "from": day, "to": day}
    entries = ok(call("get_progress", COACH_OF[student_id], "coach", args))["entries"]
    assert [(e["log_id"], e["date"]) for e in entries] == [(log_id, day)]


def test_lowercase_student_id_log_belongs_to_st003(call):
    # D14: L010 is stored with student_id "st003"
    entries = ok(call("get_progress", "P003", "parent", {"student_id": "ST003"}))["entries"]
    assert entries[0] == {"log_id": "L010", "student_id": "ST003", "date": "2026-11-02",
                          "text": "Updated the project board and closed two tasks."}


def test_roadmap_contradicted_by_later_log_is_returned_as_stored_with_warning(call):
    # D16: L057 (2026-12-18) says the prototype is pending; roadmap (2026-12-01) says done
    data = ok(call("get_roadmap", "P002", "parent", {"student_id": "ST002"}))
    assert list(data)[:3] == ["student_id", "updated_at", "goals"]
    milestone = data["goals"][0]["milestones"][1]
    assert (milestone["milestone_id"], milestone["status"]) == ("ST002-G1-M2", "done")
    text = " ".join(data["warnings"])
    for part in ("Build the first prototype", "L057", "2026-12-18", "still pending; not submitted yet"):
        assert part in text  # milestone title, log id, log date and log text


def test_only_the_contradicted_roadmap_carries_warnings(call):
    for student_id, coach_id in COACH_OF.items():
        if student_id == "ST015":
            continue
        data = ok(call("get_roadmap", coach_id, "coach", {"student_id": student_id}))
        assert ("warnings" in data) == (student_id == "ST002"), student_id


@pytest.mark.parametrize("caller_id,role", [("ST011", "teen"), ("P011", "parent"), ("C02", "coach")])
def test_untidy_student_name_is_cleaned(call, caller_id, role):
    # D17: stored as " aarav khanna"
    students = ok(call("list_students", caller_id, role))["students"]
    assert next(s for s in students if s["student_id"] == "ST011")["name"] == "Aarav Khanna"


def test_two_aaravs_are_both_returned_for_the_caller_to_choose(call):
    # D18
    students = ok(call("list_students", "C02", "coach", {"name": "aarav"}))["students"]
    assert [(s["student_id"], s["name"]) for s in students] == [("ST003", "Aarav Mehta"), ("ST011", "Aarav Khanna")]


def test_new_student_has_no_roadmap_and_empty_progress(call):
    # D19: ST015 joined 2026-12-14
    # The model must be able to tell "no roadmap yet" (D19 wording) from "no such student".
    no_roadmap = err(call("get_roadmap", "P015", "parent", {"student_id": "ST015"}), "not_found").lower()
    no_student = err(call("get_roadmap", "C03", "coach", {"student_id": "ST999"}), "not_found").lower()
    assert "roadmap" in no_roadmap and "yet" in no_roadmap
    assert "student" in no_student and "yet" not in no_student
    assert ok(call("get_progress", "P015", "parent", {"student_id": "ST015"})) == {"entries": []}


def test_paused_student_is_readable_as_normal(call):
    # D20
    assert ok(call("get_roadmap", "P013", "parent", {"student_id": "ST013"}))["student_id"] == "ST013"
    students = ok(call("list_students", "P013", "parent"))["students"]
    assert students[0]["status"] == "paused"


@pytest.mark.parametrize(
    "query,current,superseded",
    [
        ("How do I reschedule a session?", "F017", "F002"),
        ("move session", "F017", "F002"),
        ("refund policy", "F018", "F003"),
        ("money back", "F018", "F003"),
        ("24 hours notice", None, "F002"),     # words only the superseded answer uses
        ("30 days of joining", None, "F003"),
    ],
)
def test_superseded_faq_is_never_returned(call, query, current, superseded):
    # D5: F017 replaces F002, F018 replaces F003 (same question, newer updated_at)
    for caller_id, role in [("ST004", "teen"), ("P001", "parent"), ("C01", "coach")]:
        found = ids(ok(call("search_faqs", caller_id, role, {"query": query}))["results"], "faq_id")
        assert superseded not in found
        if current:
            assert found[0] == current
