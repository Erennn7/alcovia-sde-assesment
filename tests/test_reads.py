"""Read tools: shapes, filters and argument rules."""

import pytest

from helpers import KNOWN_LIMIT, err, ids, ok

STUDENT_KEYS = ["student_id", "name", "grade", "coach_id", "status"]
SESSION_KEYS = ["session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status", "summary"]
FAQ_KEYS = ["faq_id", "question", "answer", "updated_at"]


def test_coach_lists_exactly_their_assigned_students_sorted_by_id(call):
    students = ok(call("list_students", "C03", "coach"))["students"]
    assert all(list(s) == STUDENT_KEYS for s in students)
    assert students == [
        {"student_id": "ST004", "name": "Meera Iyer", "grade": 11, "coach_id": "C03", "status": "active"},
        {"student_id": "ST007", "name": "Rohan Bhatia", "grade": 12, "coach_id": "C03", "status": "active"},
        {"student_id": "ST010", "name": "Saanvi Reddy", "grade": 11, "coach_id": "C03", "status": "active"},
        {"student_id": "ST013", "name": "Arjun Malhotra", "grade": 10, "coach_id": "C03", "status": "paused"},
        {"student_id": "ST015", "name": "Neil Banerjee", "grade": 7, "coach_id": "C03", "status": "active"},
    ]


@pytest.mark.parametrize(
    "name,expected",
    [("AARAV", ["ST003", "ST011"]), ("khanna", ["ST011"]), ("zzz", []),
     ("aarav  khanna", ["ST011"]), ("Kiara D\u2019Souza", ["ST014"])],  # double space; curly apostrophe
)
def test_name_filter_is_case_insensitive_substring(call, name, expected):
    students = ok(call("list_students", "C02", "coach", {"name": name}))["students"]
    assert ids(students, "student_id") == expected


def test_list_sessions_without_status_returns_all_sessions_in_exact_shape(call):
    sessions = ok(call("list_sessions", "ST001", "teen", {"student_id": "ST001"}))["sessions"]
    assert all(list(s) == SESSION_KEYS for s in sessions)
    common = {"student_id": "ST001", "type": "mentor_1on1", "duration_min": 45}
    expected = [
        ("S015", "Farah Siddiqui", "2026-12-01T16:00:00+05:30", "completed", "Practised presenting and got feedback."),
        ("S014", "Nikhil Desai", "2026-12-13T17:30:00+05:30", "completed", "Practised presenting and got feedback."),
        ("S013", "Aditya Rao", "2026-12-16T17:30:00+05:30", "completed",
         "Worked on the project plan and next milestones."),
        ("S001", "Karan Oberoi", "2026-12-22T18:00:00+05:30", "scheduled", None),  # "" in data -> null
        ("S016", "Aditya Rao", "2027-01-05T17:30:00+05:30", "scheduled", None),
    ]
    assert sessions == [
        {"session_id": sid, **common, "mentor_name": mentor, "start": start, "status": status, "summary": summary}
        for sid, mentor, start, status, summary in expected
    ]


def test_session_with_null_family_summary_returns_null(call):
    # S011 has summary_for_family: null in the data
    sessions = ok(call("list_sessions", "P009", "parent", {"student_id": "ST009", "status": "past"}))["sessions"]
    assert next(s for s in sessions if s["session_id"] == "S011")["summary"] is None


@pytest.mark.parametrize(
    "date_range,expected",
    [
        ({"from": "2026-12-10"}, ["L047", "L048"]),
        ({"to": "2026-11-06"}, ["L045"]),
        ({"from": "2026-12-05", "to": "2026-12-10"}, ["L046", "L047"]),
        ({"from": "2027-01-01"}, []),
    ],
)
def test_progress_range_is_inclusive_and_may_be_empty(call, date_range, expected):
    data = ok(call("get_progress", "P012", "parent", {"student_id": "ST012", **date_range}))
    assert ids(data["entries"], "log_id") == expected
    assert all(list(e) == ["log_id", "student_id", "date", "text"] for e in data["entries"])


def test_progress_from_after_to_is_invalid_request(call):
    args = {"student_id": "ST012", "from": "2026-12-21", "to": "2026-11-01"}
    err(call("get_progress", "P012", "parent", args), "invalid_request")


@pytest.mark.parametrize(
    "bad_date", ["17/12/2026", "2026-12-1", "20261201", "2026-02-30", "2026-12-17T00:00:00", "yesterday"]
)
def test_progress_date_must_be_strict_yyyy_mm_dd(call, bad_date):
    err(call("get_progress", "P012", "parent", {"student_id": "ST012", "from": bad_date}), "invalid_request")


@pytest.mark.parametrize(
    "caller_id,role,query,expected",
    [
        # From the round-1 review: everyday questions that share few words with the FAQ text.
        ("P001", "parent", "how much notice do I need to reschedule", "F017"),
        ("ST001", "teen", "how many times can I reschedule in a month", "F017"),
        ("ST001", "teen", "I want to move my session to next week", "F017"),
        ("P001", "parent", "Hi, my son missed his session yesterday, what happens now?", "F005"),
        ("P001", "parent", "how can I pay", "F014"),
        pytest.param("P001", "parent", "privacy", "F019", marks=KNOWN_LIMIT),
        pytest.param("P001", "parent", "are there sessions over christmas and new year", "F016", marks=KNOWN_LIMIT),
        # Written by the tester in round 2.
        ("ST001", "teen", "how do I message my coach", "F006"),
        ("P001", "parent", "as a parent how often will I get progress updates", "F007"),
        ("ST001", "teen", "I need the app download link again", "F008"),
        ("ST001", "teen", "which saturdays are the workshops on", "F009"),
        ("P001", "parent", "can we pause the programme for exams", "F011"),
        ("ST001", "teen", "what are the goals and milestones on a roadmap", "F012"),
        ("ST001", "teen", "who tracks my progress", "F013"),
        ("P004", "parent", "do we get a discount for our second child", "F015"),
        ("P001", "parent", "when is whatsapp support available", "F022"),
        ("ST001", "teen", "do I get a certificate at the end of the year", "F023"),
        ("ST001", "teen", "will alcovia write my university applications for me", "F024"),
        # From the round-2 review (the developer has seen these; the held-out set is test_faq_heldout.py).
        ("ST001", "teen", "what exactly is alcovia", "F001"),
        pytest.param("P001", "parent", "what does the program include", "F001", marks=KNOWN_LIMIT),
        ("P001", "parent", "How long is the programme?", "F001"),
        ("ST001", "teen", "how long do the mentor calls last", "F004"),
        ("P001", "parent", "how many minutes is a coach check-in", "F004"),
        ("P001", "parent", "my daughter couldn't attend her session, will it be counted", "F005"),
        ("ST001", "teen", "what if i miss a class", "F005"),
        ("ST001", "teen", "how do i get in touch with my coach", "F006"),
        ("P001", "parent", "how fast does the coach reply", "F006"),
        ("P001", "parent", "will i get monthly updates on my kid's progress", "F007"),
        ("P001", "parent", "do parents get reports", "F007"),
        ("P001", "parent", "when will I receive the monthly report", "F007"),
        ("ST001", "teen", "where do i get the app", "F008"),
        ("ST001", "teen", "app link pls", "F008"),
        ("ST001", "teen", "what day are the workshops", "F009"),
        ("ST001", "teen", "workshop timings", "F009"),
        ("ST001", "teen", "can we switch mentors", "F010"),
        pytest.param("ST001", "teen", "i don't like my mentor can i get a new one", "F010", marks=KNOWN_LIMIT),
        ("P001", "parent", "can my son take a break for board exams", "F011"),
        ("P001", "parent", "can we put the program on hold while we travel", "F011"),
        ("ST001", "teen", "what's a roadmap", "F012"),
        ("P001", "parent", "how do you track my child's progress", "F013"),
        ("P001", "parent", "can i pay in installments", "F014"),
        ("P001", "parent", "do you accept credit card or upi", "F014"),
        ("P001", "parent", "what payment options are there", "F014"),
        ("P004", "parent", "sibling discount", "F015"),
        ("P004", "parent", "is there a discount for brothers", "F015"),
        ("P004", "parent", "my second child wants to join, any discount?", "F015"),
        pytest.param("P001", "parent", "are sessions happening between christmas and new year's", "F016",
                     marks=KNOWN_LIMIT),
        ("ST001", "teen", "is there a holiday in december", "F016"),
        ("P001", "parent", "how much notice to reschedule", "F017"),
        ("ST001", "teen", "can i move tomorrow's session", "F017"),
        ("ST001", "teen", "how many reschedules are allowed", "F017"),
        ("P001", "parent", "can i get a refund", "F018"),
        ("P001", "parent", "we want to quit, will we get our money back", "F018"),
        ("P001", "parent", "who can see my child's information", "F019"),
        ("P001", "parent", "is my data safe", "F019"),
        ("P001", "parent", "whatsapp support timings", "F022"),
        ("P001", "parent", "is support open on sunday", "F022"),
        ("P001", "parent", "will my kid get a certificate after finishing", "F023"),
        ("ST001", "teen", "do you help with college applications", "F024"),
        ("ST001", "teen", "can you write my college essay", "F024"),
        pytest.param("C01", "coach", "how much discount can I give a family renewing", "F020", marks=KNOWN_LIMIT),
        ("C01", "coach", "how quickly must I respond to an escalation", "F021"),
    ],
)
def test_faq_search_answers_natural_questions(call, caller_id, role, query, expected):
    results = ok(call("search_faqs", caller_id, role, {"query": query}))["results"]
    assert results and results[0]["faq_id"] == expected, ids(results, "faq_id")


@pytest.mark.parametrize(
    "caller_id,role,query",
    [("ST001", "teen", q) for q in (
        "xyzzy quantum banana", "pizza toppings", "session recording", "session in hindi", "what's the weather",
        "coach email",
        # From the round-2 review:
        "what is the capital of france", "can I bring a friend to the session", "do you offer coding classes",
        "is there a summer camp", "what is the mentor's phone number", "are sessions online or offline",
        "how do I delete my account", "how much does the programme cost",
        "how much discount can I give a family renewing", "is the mentor session recorded",
        "what time do sessions start", "how many sessions a month",
        "can sessions be on weekends", "how many mentors does my child get",
    )] + [
        ("P001", "parent", "can a coach give a renewal discount"),
        pytest.param("ST001", "teen", "what is the fee for the programme", marks=KNOWN_LIMIT),
        pytest.param("ST001", "teen", "when is my next session", marks=KNOWN_LIMIT),
    ],
)
def test_faq_search_on_uncovered_topic_returns_empty_not_a_guess(call, caller_id, role, query):
    # "session" and "coach" are common FAQ words; sharing one word is not an answer.
    assert ok(call("search_faqs", caller_id, role, {"query": query})) == {"results": []}


def test_coach_email_query_does_not_surface_the_retention_discount_faq(call):
    results = ok(call("search_faqs", "C01", "coach", {"query": "coach email"}))["results"]
    assert "F020" not in ids(results, "faq_id")


def test_faq_search_returns_at_most_five_distinct_entries_in_exact_shape(call):
    results = ok(call("search_faqs", "P001", "parent", {"query": "session"}))["results"]
    assert 1 <= len(results) <= 5
    assert len(set(ids(results, "faq_id"))) == len(results)
    assert all(list(r) == FAQ_KEYS for r in results)

