"""Caller identity and authorisation: the one place that decides who may see or act for which student."""

from dataclasses import dataclass

from . import store
from .errors import ToolError
from .store import Record

# role -> caller id -> the students that caller may act for
LINKS: dict[str, dict[str, list[str]]] = {
    "teen": {student_id: [student_id] for student_id in store.STUDENTS},
    "parent": store.PARENT_STUDENTS,
    "coach": store.COACH_STUDENTS,
}


@dataclass(frozen=True)
class Caller:
    id: str
    role: str
    student_ids: tuple[str, ...]

    def roster(self) -> str:
        """The caller's own students, the only names an error message may mention."""
        return ", ".join(f"{sid} ({store.STUDENTS[sid]['name']})" for sid in self.student_ids)


def identify(caller_id: str, role: str) -> Caller:
    """caller_id and role are the authenticated identity, so they are matched exactly."""
    if caller_id not in LINKS.get(role, {}):
        raise ToolError(
            "forbidden",
            "Caller identity rejected: this caller_id is not registered for this role. No data can be returned.",
        )
    return Caller(caller_id, role, tuple(sorted(LINKS[role][caller_id])))


def student(caller: Caller, student_id: str | None) -> Record:
    """The student a call is about. Omitted id: a teen or one-child parent means their own student."""
    if student_id is None:
        if caller.role != "coach" and len(caller.student_ids) == 1:
            return store.STUDENTS[caller.student_ids[0]]
        raise ToolError(
            "needs_clarification",
            f"Which student? Ask the user, then retry with student_id. You can act for: {caller.roster()}.",
        )
    sid = store.norm_id(student_id)
    if sid not in store.STUDENTS:
        raise ToolError("not_found", f"There is no student '{sid}'. Call list_students to see who you can act for.")
    _authorise(caller, sid, f"student {sid}")
    return store.STUDENTS[sid]


def session(caller: Caller, session_id: str) -> Record:
    sid = store.norm_id(session_id)
    if sid not in store.sessions:
        raise ToolError("not_found", f"There is no session '{sid}'. Call list_sessions to find the right session_id.")
    found = store.sessions[sid]
    _authorise(caller, found["student_id"], f"session {sid}")
    return found


def _authorise(caller: Caller, student_id: str, what: str) -> None:
    if student_id not in caller.student_ids:
        raise ToolError(
            "forbidden",
            f"You cannot access {what}: it is not linked to your account. You can act only for: {caller.roster()}. "
            "Tell the user this is not available to them; do not try other ids.",
        )


def visible_faqs(caller: Caller) -> list[Record]:
    """Internal FAQs (F020, F021) are for coaches only."""
    return [faq for faq in store.FAQS if caller.role == "coach" or faq["audience"] == "all"]
