"""Held-out FAQ evaluation (CLAUDE.md, "Decisions after review round 2").

Written by the tester without seeing the search code. No query is taken from the review files or other tests.
Cases are never edited or removed to make them pass; a failing case is reported as a limitation.
Expected answers were worked out by hand from data/faqs.json (F002, F003 are superseded; F020, F021 internal).
"""

import pytest

from helpers import KNOWN_LIMIT, ids, ok

HIDDEN_FROM_FAMILIES = {"F002", "F003", "F020", "F021"}

# (caller_id, role, query, the one FAQ that answers it)
ANSWERABLE = [
    ("P001", "parent", "what kind of program is alcovia", "F001"),
    ("P001", "parent", "what age group is alcovia for?", "F001"),
    ("ST004", "teen", "how long dose each mentoring session go on for", "F004"),
    ("P001", "parent", "is the coach check-in 30 mins or an hour?", "F004"),
    ("P001", "parent", "what happens if my kid skips a mentor session without telling anyone", "F005"),
    ("ST004", "teen", "if i miss a session without notice do i lose it", "F005"),
    ("ST004", "teen", "where in the app do i message my coach", "F006"),
    pytest.param("P001", "parent", "my coach hasnt replied in 2 days, is that normal?", "F006", marks=KNOWN_LIMIT),
    ("P001", "parent", "do i get a written report about my daughter", "F007"),
    ("P001", "parent", "when does the end-of-month report come out", "F007"),
    ("ST004", "teen", "lost the download link for the alcovia app", "F008"),
    pytest.param("ST004", "teen", "how do i install the app on my new phone", "F008", marks=KNOWN_LIMIT),
    ("ST004", "teen", "are workshops every saturday?", "F009"),
    ("ST004", "teen", "what time does the saturday workshop finish", "F009"),
    ("P001", "parent", "how long does it take to change mentors", "F010"),
    ("ST004", "teen", "mentor isnt a good fit for me, can i swap?", "F010"),
    pytest.param("P001", "parent", "we are travelling abroad for a month, can we freeze the programme", "F011",
                 marks=KNOWN_LIMIT),
    ("ST004", "teen", "how long can i pause for", "F011"),
    pytest.param("ST004", "teen", "what does roadmap mean in alcovia", "F012", marks=KNOWN_LIMIT),
    ("P001", "parent", "explain the personal plan with goals and milestones", "F012"),
    ("P001", "parent", "who updates the milestones on the roadmap", "F013"),
    ("P001", "parent", "how do you keep track of what my kid has done", "F013"),
    ("P001", "parent", "can we pay quarterly", "F014"),
    ("P001", "parent", "do you take net banking", "F014"),
    pytest.param("P004", "parent", "is there a discount if both my kids enrol", "F015", marks=KNOWN_LIMIT),
    ("P004", "parent", "how much off for the second sibling", "F015"),
    ("P001", "parent", "is alcovia closed during the winter holidays", "F016"),
    ("ST004", "teen", "will there be a session on 31st december", "F016"),
    ("ST004", "teen", "whats the limit on rescheduling sessions", "F017"),
    ("P001", "parent", "how last minute can we move a session", "F017"),
    pytest.param("P001", "parent", "is the fee refundable", "F018", marks=KNOWN_LIMIT),
    ("P001", "parent", "how many days do we have to ask for a refund", "F018"),
    pytest.param("P001", "parent", "can other parents see my son's progress", "F019", marks=KNOWN_LIMIT),
    ("P001", "parent", "do you share student data with anyone", "F019"),
    ("P001", "parent", "till what time can i whatsapp you", "F022"),
    ("P001", "parent", "is there customer support on saturdays", "F022"),
    ("P001", "parent", "will we get a portfolio of my child's work", "F023"),
    ("ST004", "teen", "is there a completion certificate", "F023"),
    ("ST004", "teen", "will the coach submit my uni applications for me", "F024"),
    ("P001", "parent", "can alcovia help my son get into a good university abroad", "F024"),
]

# Questions no FAQ answers. Many share common FAQ words (session, coach, time, app, workshop, alcovia) or a
# number/limit that would tempt a wrong entry (e.g. F017's "3 a month" is about reschedules, not sessions).
UNANSWERABLE = [
    ("P001", "parent", "how many mentor sessions are included each week"),
    pytest.param("ST004", "teen", "can i change my coach", marks=KNOWN_LIMIT),
    ("ST004", "teen", "what time is my session tomorrow"),
    pytest.param("ST004", "teen", "how many students are in a workshop", marks=KNOWN_LIMIT),
    ("P001", "parent", "is there a late fee if we pay after the due date"),
    ("ST004", "teen", "how many hours of homework per week"),
    ("P001", "parent", "what qualifications do the mentors have"),
    pytest.param("P001", "parent", "do sessions happen at school or at home", marks=KNOWN_LIMIT),
    pytest.param("P001", "parent", "what is the age limit for mentors", marks=KNOWN_LIMIT),
    pytest.param("P001", "parent", "how many coaches does alcovia have", marks=KNOWN_LIMIT),
    ("ST004", "teen", "whats the pass mark for the certificate"),
    ("ST004", "teen", "can i message other students in the app"),
    ("P001", "parent", "can parents sit in on the mentor session"),
    pytest.param("ST004", "teen", "are there exams in the programme", marks=KNOWN_LIMIT),
    ("ST004", "teen", "how do i reset my password"),
    ("P001", "parent", "what time zone are the sessions in"),
]

# Internal FAQs: answered for coaches, nothing for families.
INTERNAL = [
    ("max discount i can offer a family without the founder signing off", "F020", "C02", "P001", "parent"),
    ("how fast do i need to acknowledge an escalation", "F021", "C03", "ST002", "teen"),
]


def row(case):
    return case.values if hasattr(case, "marks") else case  # unwrap pytest.param


def search(call, caller_id, role, query):
    return ids(ok(call("search_faqs", caller_id, role, {"query": query}))["results"], "faq_id")


@pytest.mark.parametrize("caller_id,role,query,expected", ANSWERABLE, ids=[row(c)[2] for c in ANSWERABLE])
def test_heldout_question_gets_the_answering_faq_first(call, caller_id, role, query, expected):
    found = search(call, caller_id, role, query)
    assert found[:1] == [expected], found
    assert not HIDDEN_FROM_FAMILIES & set(found), found


@pytest.mark.parametrize("caller_id,role,query", UNANSWERABLE, ids=[row(c)[2] for c in UNANSWERABLE])
def test_heldout_question_no_faq_answers_returns_nothing(call, caller_id, role, query):
    assert search(call, caller_id, role, query) == []


@pytest.mark.parametrize("query,expected,coach_id,family_id,family_role", INTERNAL, ids=[i[0] for i in INTERNAL])
def test_heldout_internal_question_answers_coach_and_returns_nothing_to_family(call, query, expected, coach_id,
                                                                               family_id, family_role):
    assert search(call, coach_id, "coach", query)[:1] == [expected]
    assert search(call, family_id, family_role, query) == []
