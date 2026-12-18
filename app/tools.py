"""The eight tools: argument schemas, descriptions for the model, and output field whitelists."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import cached_property

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from jsonschema.exceptions import best_match

from . import access, faq, rules, store
from .access import Caller
from .errors import ToolError
from .rules import MAX_RESCHEDULES_PER_MONTH, NOTICE_HOURS, WINTER_BREAK
from .store import NOW, Record

# Output whitelists: the only fields any tool returns (never phone, email, internal_note, mentor_id, ...).
STUDENT_FIELDS = ("student_id", "name", "grade", "coach_id", "status")
ROADMAP_FIELDS = ("student_id", "updated_at", "goals")
GOAL_FIELDS = ("goal_id", "title", "milestones")
MILESTONE_FIELDS = ("milestone_id", "title", "status", "due_date")
SESSION_FIELDS = ("session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status", "summary")
LOG_FIELDS = ("log_id", "student_id", "date", "text")
FAQ_FIELDS = ("faq_id", "question", "answer", "updated_at")

NOT_BLANK = r"\S"
ID_PATTERN = r"^\s*[A-Za-z]+[0-9]+\s*$"
NOW_TEXT = f"{NOW:%A} {NOW.day} {NOW:%b %Y, %H:%M} IST"
SERVER_ERROR = (
    "An error whose message starts 'Internal error' is a fault in this service, not in the request; try again later."
)

Run = Callable[[Caller, Record], Record]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: Record
    run: Run
    action: bool  # a successful call is recorded in the action log (which applies any change)

    @cached_property
    def validator(self) -> Draft202012Validator:
        return Draft202012Validator(self.input_schema, format_checker=FormatChecker())

    def call(self, caller: Caller, args: Record) -> Record:
        if error := best_match(self.validator.iter_errors(args)):
            message = f"Invalid args for {self.name}: {problem(error)}. See its input_schema in GET /tools."
            raise ToolError("invalid_request", message)
        data = self.run(caller, args)
        if self.action:
            store.record(self.name, caller.id, caller.role, args, data)
        return data


def problem(error: ValidationError) -> str:
    """What is wrong, without echoing the rejected value (it may be huge or carry injected text)."""
    where, rule = error.json_path, error.validator_value
    match error.validator:
        case "additionalProperties":
            return f"unknown argument; allowed: {', '.join(error.schema['properties'])}"
        case "required":
            return error.message  # names the missing property from the schema
        case "type":
            return f"{where} must be of type {rule}"
        case "pattern":
            return f"{where} must not be blank" if rule == NOT_BLANK else f"{where} must be an id such as 'ST001'"
        case "maxLength":
            return f"{where} must be at most {rule} characters"
        case "enum":
            return f"{where} must be one of {', '.join(rule)}"
        case "format":
            return f"{where} must be a valid {rule}"
        case _:
            return f"{where} is invalid"


TOOLS: dict[str, Tool] = {}


def tool(
    description: str, properties: Record, required: tuple[str, ...] = (), action: bool = False
) -> Callable[[Run], Run]:
    """Register a tool; its JSON schema is both served by GET /tools and used to validate args."""

    def register(run: Run) -> Run:
        schema = {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}
        TOOLS[run.__name__] = Tool(run.__name__, f"{description} {SERVER_ERROR}", schema, run, action)
        return run

    return register


def pick(record: Record, fields: tuple[str, ...]) -> Record:
    return {field: record[field] for field in fields}


def roadmap_view(roadmap: Record) -> Record:
    goals = [
        pick(goal, GOAL_FIELDS) | {"milestones": [pick(m, MILESTONE_FIELDS) for m in goal["milestones"]]}
        for goal in roadmap["goals"]
    ]
    return pick(roadmap, ROADMAP_FIELDS) | {"goals": goals}


def session_view(session: Record) -> Record:
    return pick(session, SESSION_FIELDS) | {"start": session["start"].isoformat()}


def with_warnings(data: Record, warnings: list[str]) -> Record:
    """`warnings` is added only when non-empty, so normal responses keep the documented shape."""
    return (data | {"warnings": warnings}) if warnings else data


def fold(text: str) -> str:
    """For name matching: collapse whitespace, ignore case, treat a curly apostrophe as straight."""
    return " ".join(faq.plain(text).split())


def text_arg(description: str, max_length: int) -> Record:
    return {"type": "string", "pattern": NOT_BLANK, "maxLength": max_length, "description": description}


def id_arg(description: str) -> Record:
    return {"type": "string", "pattern": ID_PATTERN, "maxLength": 20, "description": description}


STUDENT_ID = id_arg(
    "Student id, e.g. 'ST001' (get it from list_students). May be omitted when the caller is a teen (means "
    "themselves) or a parent with one child; otherwise required."
)


def student_errors(not_found: str = "no such student_id; call list_students") -> str:
    return (
        "Errors: needs_clarification = student_id omitted but the caller has several students; ask the user which "
        "one (the message lists them), then retry. forbidden = that student is not linked to the caller; tell the "
        f"user you cannot access it and do not try other ids. not_found = {not_found}. invalid_request = an arg is "
        "missing, blank, too long, of the wrong type or unknown; fix it and retry."
    )


@tool(
    "List the students the caller can act for (a teen: themselves; a parent: their children; a coach: their "
    "assigned students), optionally filtered by name, sorted by student_id. Use it to turn a name into a student_id "
    "before calling other tools. Returns {students: [{student_id, name, grade, coach_id, status}]}; status is "
    "'active' or 'paused'. Several students can share a first name: if more than one matches, ask the user which "
    "one. An empty list means no student the caller can access matches; say so and never guess.",
    {"name": text_arg("Optional. Part of the student's name, case-insensitive, e.g. 'aarav'. Omit to list all.", 100)},
)
def list_students(caller: Caller, args: Record) -> Record:
    name = fold(args.get("name", ""))
    students = (store.STUDENTS[sid] for sid in caller.student_ids)
    return {"students": [pick(s, STUDENT_FIELDS) for s in students if name in fold(s["name"])]}


@tool(
    "Get a student's roadmap: goals broken into milestones, each with status ('done', 'in_progress', "
    "'not_started') and due_date (YYYY-MM-DD). Use for questions about goals, milestones, what is done or what is "
    "left. Returns {student_id, updated_at, goals: [{goal_id, title, milestones: [{milestone_id, title, status, "
    "due_date}]}]}. If data.warnings is present, a newer progress note mentions a milestone marked done: do not "
    "state that milestone is done; say it needs checking with the coach. "
    + student_errors(
        "either no such student_id (message: 'There is no student'; call list_students) or the student has no "
        "roadmap yet (message: 'has no roadmap yet'; tell the user and do not invent goals)"
    ),
    {"student_id": STUDENT_ID},
)
def get_roadmap(caller: Caller, args: Record) -> Record:
    student = access.student(caller, args.get("student_id"))
    roadmap = store.ROADMAPS.get(student["student_id"])
    if roadmap is None:
        raise ToolError(
            "not_found",
            f"{student['name']} ({student['student_id']}) has no roadmap yet. Tell the user it has not been set up; "
            "do not invent goals.",
        )
    return with_warnings(roadmap_view(roadmap), roadmap_warnings(roadmap))


def roadmap_warnings(roadmap: Record) -> list[str]:
    """D16: a progress log dated after the roadmap's update mentions a milestone the roadmap marks done."""
    done = [m["title"] for goal in roadmap["goals"] for m in goal["milestones"] if m["status"] == "done"]
    return [
        f"Milestone '{title}' is marked done, but progress log {log['log_id']} dated {log['date']} (after this "
        f"roadmap was updated on {roadmap['updated_at']}) mentions it: \"{log['text']}\". Check with the coach "
        "before telling the user it is done."
        for log in store.PROGRESS
        if log["student_id"] == roadmap["student_id"] and log["date"] > roadmap["updated_at"]
        for title in done
        if title.lower() in log["text"].lower()
    ]


@tool(
    f"List a student's mentor sessions, earliest first. Now is {NOW_TEXT}. Use for 'when is my next session?', "
    "past sessions, or to find the session_id to reschedule. Returns {sessions: [{session_id, student_id, type, "
    "mentor_name, start (ISO 8601, IST), duration_min, status ('scheduled', 'completed', 'cancelled'), summary "
    "(family-facing note or null)}]}. An empty list means there are none: say so. If data.warnings is present, "
    "relay it: a past session still marked scheduled has an unknown outcome, and a session in the winter break "
    f"({WINTER_BREAK}) may not go ahead. " + student_errors(),
    {
        "student_id": STUDENT_ID,
        "status": {
            "type": "string",
            "enum": ["upcoming", "past"],
            "description": "Optional. 'upcoming' = scheduled sessions starting after now; 'past' = sessions that "
            "started at or before now, any status. Omit for all sessions.",
        },
    },
)
def list_sessions(caller: Caller, args: Record) -> Record:
    student = access.student(caller, args.get("student_id"))
    status = args.get("status")
    sessions = sorted(
        (s for s in store.sessions.values() if s["student_id"] == student["student_id"] and matches(s, status)),
        key=lambda s: (s["start"], s["session_id"]),
    )
    return with_warnings({"sessions": [session_view(s) for s in sessions]}, session_warnings(sessions))


def matches(session: Record, status: str | None) -> bool:
    if status == "upcoming":
        return session["status"] == "scheduled" and session["start"] > NOW
    if status == "past":
        return session["start"] <= NOW
    return True


def session_warnings(sessions: list[Record]) -> list[str]:
    warnings = []
    for s in sessions:
        if s["status"] != "scheduled":
            continue
        when = f"Session {s['session_id']} ({s['start'].isoformat()})"
        if s["start"] <= NOW:
            warnings.append(f"{when} is in the past but still marked scheduled; do not say whether it took place.")
        if rules.slot_in_winter_break(s["start"], s["duration_min"]):
            warnings.append(
                f"{when} falls in the winter break (no sessions {WINTER_BREAK}); it may not go ahead, so suggest "
                "confirming with the coach."
            )
    return warnings


@tool(
    "Get a student's dated progress notes (written by their coach), earliest first. Use for 'how is my child "
    "doing?' or 'what happened last month?'. Returns {entries: [{log_id, student_id, date (YYYY-MM-DD), text}]}. "
    "An empty list means nothing was logged in that range: say so and do not infer progress. invalid_request also "
    "covers a malformed date or from after to. " + student_errors(),
    {
        "student_id": STUDENT_ID,
        "from": {"type": "string", "format": "date", "description": "Optional first day, inclusive, YYYY-MM-DD."},
        "to": {"type": "string", "format": "date", "description": "Optional last day, inclusive, YYYY-MM-DD."},
    },
)
def get_progress(caller: Caller, args: Record) -> Record:
    student = access.student(caller, args.get("student_id"))
    first, last = args.get("from", date.min.isoformat()), args.get("to", date.max.isoformat())
    if first > last:
        raise ToolError("invalid_request", f"'from' ({first}) is after 'to' ({last}). Swap or fix the dates.")
    entries = [
        pick(log, LOG_FIELDS)
        for log in store.PROGRESS
        if log["student_id"] == student["student_id"] and first <= log["date"] <= last
    ]
    return {"entries": entries}


@tool(
    "Search the programme FAQ (policies and how the programme works). Use it for any such question instead of "
    "answering from memory; pass the user's question or its key words. Returns {results: [{faq_id, question, "
    f"answer, updated_at}}]}}, best match first, at most {faq.MAX_RESULTS}; superseded versions of a policy are "
    "never returned. Results are keyword matches, not verdicts: read each answer and use it only if it actually "
    "answers the user's question. An empty list, or no result that answers it, means the FAQs do not cover it: "
    "say so (never guess a policy) and offer escalate_to_coach. invalid_request = blank or over-long query.",
    {"query": text_arg("The user's question or its key words, e.g. 'how long is a mentor session?'.", 500)},
    required=("query",),
)
def search_faqs(caller: Caller, args: Record) -> Record:
    return {"results": [pick(entry, FAQ_FIELDS) for entry in faq.search(args["query"], access.visible_faqs(caller))]}


@tool(
    "Move one scheduled session to a new start time. This changes a real family's calendar: call it only after "
    f"the user has confirmed the exact new date and time. Now is {NOW_TEXT}. Rules: the student must not be "
    f"paused; the session must be scheduled and start at least {NOTICE_HOURS} hours from now; at most "
    f"{MAX_RESCHEDULES_PER_MONTH} reschedules per student per calendar month; the new time must be at least "
    f"{NOTICE_HOURS} hours from now, differ from the current time, and the session must not run into the winter "
    f"break ({WINTER_BREAK}) or overlap another session of the same student or mentor. The duration stays the "
    "same. Returns {session: {...same fields as list_sessions}}. Errors: invalid_request = a rule blocks the move "
    "or new_datetime is invalid; explain the rule to the user, ask for another time if that would help, otherwise "
    "offer escalate_to_coach (reason 'schedule_change'). needs_clarification = new_datetime is a date without a "
    "time; ask the user for the time. not_found = unknown session_id; call list_sessions. forbidden = the session "
    "belongs to a student the caller cannot access; do not retry.",
    {
        "session_id": id_arg("Session id from list_sessions, e.g. 'S005'."),
        "new_datetime": {
            "type": "string",
            "pattern": NOT_BLANK,
            "description": "New start, ISO 8601 to the minute, e.g. '2026-12-28T17:30' (taken as IST) or "
            "'2026-12-28T12:00:00Z'.",
        },
    },
    required=("session_id", "new_datetime"),
    action=True,
)
def reschedule_session(caller: Caller, args: Record) -> Record:
    session = access.session(caller, args["session_id"])
    if refusal := rules.session_refusal(session):
        raise ToolError("invalid_request", refusal)
    new_start = rules.parse_new_start(args["new_datetime"])
    if refusal := rules.slot_refusal(session, new_start):
        raise ToolError("invalid_request", refusal)
    return {"session": session_view(session | {"start": new_start})}  # applied when recorded in the log


def next_id(prefix: str, tool: Run) -> str:
    """Sequential ids per action tool: T-0001, T-0002, ... counted from the action log."""
    return f"{prefix}-{sum(a['tool'] == tool.__name__ for a in store.actions) + 1:04d}"


@tool(
    "Create a follow-up task for the student's coach (the coach is taken from the student's record). Use when a "
    "person must act: requests the tools cannot do (e.g. change mentor, a reschedule the rules refuse), wellbeing or "
    "safety concerns, complaints needing follow-up, or questions the FAQ does not answer. Nothing is sent to anyone "
    "now; tell the user the coach will follow up. Returns {task: {task_id, student_id, coach_id, reason}}. "
    + student_errors(),
    {
        "student_id": STUDENT_ID,
        "reason": text_arg(
            "Short category: 'mentor_change', 'schedule_change', 'wellbeing', 'complaint' or 'other'.", 100
        ),
        "summary": text_arg(
            "What the user needs, in one or two sentences, with the details the coach needs to act.", 2000
        ),
    },
    required=("reason", "summary"),
    action=True,
)
def escalate_to_coach(caller: Caller, args: Record) -> Record:
    student = access.student(caller, args.get("student_id"))
    task_id = next_id("T", escalate_to_coach)
    return {"task": {"task_id": task_id, "student_id": student["student_id"], "coach_id": student["coach_id"],
                     "reason": args["reason"].strip()}}


@tool(
    "Record feedback or a complaint about the programme (sessions, workshops, mentors, the app) for a student. "
    "Nothing is sent to anyone: it is only recorded. Use when the user wants to share an opinion; if someone needs "
    "to act on it, use escalate_to_coach instead. Returns {feedback: {feedback_id, student_id}}. "
    + student_errors(),
    {"student_id": STUDENT_ID, "text": text_arg("The feedback, in the user's words.", 2000)},
    required=("text",),
    action=True,
)
def log_feedback(caller: Caller, args: Record) -> Record:
    student = access.student(caller, args.get("student_id"))
    return {"feedback": {"feedback_id": next_id("FB", log_feedback), "student_id": student["student_id"]}}
