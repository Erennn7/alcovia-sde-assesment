"""Reschedule rules (FAQ F017 notice and monthly limit, F016 winter break, student and session state).
Tool descriptions and messages are built from these same values."""

from calendar import month_abbr
from datetime import date, datetime, timedelta

from . import store
from .errors import ToolError
from .store import IST, NOW, Record

NOTICE_HOURS = 12
MAX_RESCHEDULES_PER_MONTH = 3
BREAK_FIRST_DAY, BREAK_LAST_DAY = (12, 30), (1, 3)  # (month, day) in IST, every year; spans the new year
WINTER_BREAK = (
    f"{BREAK_FIRST_DAY[1]} {month_abbr[BREAK_FIRST_DAY[0]]} - {BREAK_LAST_DAY[1]} {month_abbr[BREAK_LAST_DAY[0]]}"
)
NOTICE = timedelta(hours=NOTICE_HOURS)
ESCALATE = "It cannot be moved with this tool; offer escalate_to_coach (reason 'schedule_change')."


def in_winter_break(moment: datetime) -> bool:
    day = moment.astimezone(IST)
    return BREAK_FIRST_DAY <= (day.month, day.day) or (day.month, day.day) <= BREAK_LAST_DAY


def slot_in_winter_break(start: datetime, minutes: int) -> bool:
    """A slot is far shorter than the break, so it overlaps the break iff its first or last instant is inside.
    The `or` also keeps the end from being computed for a start at the very end of the calendar."""
    return in_winter_break(start) or in_winter_break(start + timedelta(minutes=minutes, microseconds=-1))


def session_refusal(session: Record) -> str | None:
    """Why this session cannot be moved at all, whatever the new time."""
    student = store.STUDENTS[session["student_id"]]
    sid, start = session["session_id"], session["start"].isoformat()
    if student["status"] == "paused":
        return f"{student['name']}'s programme is paused, so sessions cannot be rescheduled. {ESCALATE}"
    if session["status"] != "scheduled":
        return f"{sid} is {session['status']}; only scheduled sessions can be rescheduled. {ESCALATE}"
    if session["start"] <= NOW:
        return f"{sid} was due at {start}, which has already passed. {ESCALATE}"
    if session["start"] - NOW < NOTICE:
        return (f"{sid} starts at {start}, less than {NOTICE_HOURS} hours from now; rescheduling needs at least "
                f"{NOTICE_HOURS} hours' notice. {ESCALATE}")
    if reschedules_this_month(student["student_id"]) >= MAX_RESCHEDULES_PER_MONTH:
        return (f"{student['name']} has already rescheduled {MAX_RESCHEDULES_PER_MONTH} times this month, the "
                f"monthly limit. {ESCALATE}")
    return None


def reschedules_this_month(student_id: str) -> int:
    """Logged reschedules (actions, not distinct sessions) of this student in the IST calendar month of now."""
    return sum(
        a["tool"] == store.RESCHEDULE_TOOL
        and a["result"]["session"]["student_id"] == student_id
        and month_of(datetime.fromisoformat(a["timestamp"])) == month_of(NOW)
        for a in store.actions
    )


def month_of(moment: datetime) -> tuple[int, int]:
    moment = moment.astimezone(IST)
    return moment.year, moment.month


def parse_new_start(value: str) -> datetime:
    """ISO 8601, to the minute. No offset means meta.json's timezone (IST); a date alone needs a time."""
    text, example = value.strip(), "Use e.g. '2026-12-28T17:30:00+05:30'."
    try:
        date.fromisoformat(text)
    except ValueError:
        pass
    else:
        raise ToolError("needs_clarification", f"new_datetime has a date but no time; ask the user. {example}")
    invalid = ToolError("invalid_request", f"new_datetime is not a valid ISO 8601 date-time. {example}")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise invalid from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    if parsed.second or parsed.microsecond or parsed.utcoffset() % timedelta(minutes=1):
        raise ToolError("invalid_request", f"new_datetime must be a whole minute (no seconds). {example}")
    try:
        return parsed.astimezone(IST)
    except OverflowError:  # e.g. 9999-12-31T23:59-23:59
        raise invalid from None


def slot_refusal(session: Record, new_start: datetime) -> str | None:
    """Why the new time is not allowed."""
    minutes = session["duration_min"]
    if new_start - NOW < NOTICE:
        return (f"The new time must be at least {NOTICE_HOURS} hours from now, i.e. at or after "
                f"{(NOW + NOTICE).isoformat()}. Ask for a later time.")
    if new_start == session["start"]:
        return f"{session['session_id']} is already at {new_start.isoformat()}; nothing to change."
    if slot_in_winter_break(new_start, minutes):
        return (f"A {minutes}-minute session at {new_start.isoformat()} would fall in the winter break (no "
                f"sessions {WINTER_BREAK}). Ask for another date.")
    new_end = new_start + timedelta(minutes=minutes)
    for other in store.sessions.values():
        if other is session or other["status"] == "cancelled":
            continue
        if other["start"] < new_end and new_start < other["start"] + timedelta(minutes=other["duration_min"]):
            if other["student_id"] == session["student_id"]:
                return (f"The new time overlaps the student's session {other['session_id']} at "
                        f"{other['start'].isoformat()}. Ask for another time.")
            if other["mentor_id"] == session["mentor_id"]:
                return f"The mentor, {session['mentor_name']}, is not available then. Ask for another time."
    return None
