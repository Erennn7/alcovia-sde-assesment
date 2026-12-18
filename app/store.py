"""Loads data/ once, normalises it, and holds the only mutable state: sessions and the action log."""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

Record = dict[str, Any]

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LOG_PATH = Path(os.environ.get("ACTIONS_LOG_PATH", ROOT / "actions_log.jsonl"))
RESCHEDULE_TOOL = "reschedule_session"  # name of tools.reschedule_session, the only action that changes data


def _read(name: str) -> Any:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


NOW = datetime.fromisoformat(_read("meta")["now"])  # never the system clock
IST = NOW.tzinfo  # +05:30; Asia/Kolkata has no DST, so the fixed offset is exact


def norm_id(value: str) -> str:
    """Record ids are compared trimmed and upper-cased (progress log L010 stores 'st003')."""
    return value.strip().upper()


def _clean_name(name: str) -> str:
    """' aarav khanna' -> 'Aarav Khanna': collapse whitespace, upper-case each word's first letter."""
    return " ".join(word[0].upper() + word[1:] for word in name.split())


def _iso_date(value: str) -> str:
    """Progress dates are YYYY-MM-DD or DD/MM/YYYY (day-first: L006 is 17/12/2026)."""
    return datetime.strptime(value, "%d/%m/%Y" if "/" in value else "%Y-%m-%d").date().isoformat()


def _current_faqs(faqs: list[Record]) -> list[Record]:
    """Keep only the newest entry per identical question (F002/F017 and F003/F018 conflict)."""
    latest: dict[str, Record] = {}
    for faq in faqs:
        key = faq["question"].strip().lower()
        if key not in latest or faq["updated_at"] > latest[key]["updated_at"]:
            latest[key] = faq
    return sorted(latest.values(), key=lambda faq: faq["faq_id"])


STUDENTS: dict[str, Record] = {
    norm_id(s["student_id"]): s | {"student_id": norm_id(s["student_id"]), "name": _clean_name(s["name"])}
    for s in _read("students")
}
PARENT_STUDENTS = {norm_id(p["parent_id"]): [norm_id(i) for i in p["student_ids"]] for p in _read("parents")}
COACH_STUDENTS = {norm_id(c["coach_id"]): [norm_id(i) for i in c["student_ids"]] for c in _read("coaches")}
ROADMAPS: dict[str, Record] = {
    norm_id(r["student_id"]): r | {"student_id": norm_id(r["student_id"])} for r in _read("roadmaps")
}
PROGRESS: list[Record] = sorted(
    (
        log | {"student_id": norm_id(log["student_id"]), "date": _iso_date(log["date"])}
        for log in _read("progress_logs")
    ),
    key=lambda log: (log["date"], log["log_id"]),
)
FAQS = _current_faqs(_read("faqs"))

sessions: dict[str, Record] = {}
actions: list[Record] = []


def _load_sessions() -> dict[str, Record]:
    loaded: dict[str, Record] = {}
    for s in _read("sessions"):
        session_id = norm_id(s["session_id"])
        # setdefault: S057 appears twice as an exact duplicate; the first copy wins.
        loaded.setdefault(session_id, s | {
            "session_id": session_id,
            "student_id": norm_id(s["student_id"]),
            "start": datetime.fromisoformat(s["start"]).astimezone(IST),  # S007/S008 are stored in UTC
            "summary": s.get("summary_for_family") or None,
        })
    return loaded


# The action log is the source of truth for changes: state = original data + every logged action, in order.


def load() -> None:
    """Original data plus a replay of the action log (the startup state)."""
    sessions.clear()
    sessions.update(_load_sessions())
    actions.clear()
    text = LOG_PATH.read_text(encoding="utf-8") if LOG_PATH.exists() else ""
    for number, line in enumerate(text.splitlines(), 1):
        try:
            _apply(json.loads(line))
        except (ValueError, KeyError, TypeError):  # e.g. a line cut short by a crash
            print(f"warning: {LOG_PATH} line {number} is unreadable; skipped.", file=sys.stderr)
    if text and not text.endswith("\n"):  # so the next action starts on its own line
        with LOG_PATH.open("a", encoding="utf-8") as log:
            log.write("\n")


def reset() -> None:
    """Clear the action log and restore the original data."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.write_text("", encoding="utf-8")
    load()


def record(tool: str, caller_id: str, role: str, args: Record, result: Record) -> None:
    """Log a successful action, then apply it: a failed write never leaves an unlogged change."""
    entry = {
        "timestamp": NOW.isoformat(), "tool": tool, "caller_id": caller_id, "role": role, "args": args, "result": result
    }
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")
    _apply(entry)


def _apply(entry: Record) -> None:
    """Only a reschedule changes data: its result carries the session with its new start."""
    if entry["tool"] == RESCHEDULE_TOOL:
        moved = entry["result"]["session"]
        sessions[moved["session_id"]]["start"] = datetime.fromisoformat(moved["start"]).astimezone(IST)
    actions.append(entry)
