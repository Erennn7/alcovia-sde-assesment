# Alcovia assistant tools

Eight HTTP tools plus `GET /tools` and `POST /reset`. Requires **Python 3.11+**.

```bash
./run.sh                          # creates .venv, installs requirements.txt, serves 127.0.0.1:8000
PORT=9000 HOST=0.0.0.0 ./run.sh   # other port / all interfaces
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```

**Endpoints**
- `POST /tools/<name>` returns `{"ok": true, "data": …}` or `{"ok": false, "error": {code, message}}`.
- HTTP status: 200 ok, 400 `invalid_request`, 403 `forbidden`, 404 `not_found`, 422 `needs_clarification`.
- `GET /tools` returns `{"tools": [...]}`: items match Anthropic tool definitions (`name`, `description`, `input_schema`), the wrapper matches MCP `tools/list`.

**Time and state**
- "Now" is `data/meta.json` (Monday 21 Dec 2026, 10:00 IST).
- Actions are logged to `actions_log.jsonl` before state changes; startup replays it (skipping unreadable lines), `POST /reset` empties it.

**Code:** `access.py` access rules, `rules.py` reschedule rules, `tools.py` schemas and output whitelists, `faq.py` search.

## Data findings

- **Notes.** S010's note is a prompt injection; S012's says "do not share". Outputs use field whitelists: `internal_note`, phone, email and `mentor_id` are never returned, even to coaches, so S012's "flag to coach" is not surfaced (known gap).
- **FAQs.** Of each conflicting pair (F002/F017, F003/F018) only the newest is used. F020/F021 are coaches-only.
- **Normalised:** duplicate S057, UTC times (S007/S008), day-first `DD/MM/YYYY` dates, `st003`, ST011's spacing.
- **Returned with `warnings`:** S006 past but "scheduled", S068 in the winter break, ST002's roadmap versus log L057.
- **ST015** has no roadmap (`not_found`) and no progress (empty list).
- **Two Aaravs** (ST003, ST011): a name filter returns both.

## Decisions

- **Identity.** `caller_id`/`role` are matched exactly: malformed gives `invalid_request`, unverifiable gives `forbidden`.
- **Students.** Unknown gives `not_found`; someone else's gives `forbidden`. Only a teen or a one-child parent may omit `student_id`.
- **Args.** Unknown args are rejected, so a spoofed `coach_id` fails loudly.
- **Rescheduling** (F016/F017). Checks run in this order:
  1. student paused;
  2. session not scheduled, or under 12 h away;
  3. monthly limit;
  4. parse the time;
  5. new slot under 12 h away, unchanged, touching 30 Dec - 3 Jan, or overlapping the student's or mentor's sessions.
- **Monthly limit.** 3 per IST month, counting logged actions, not distinct sessions, so one session cannot be moved endlessly.
- **Times.** No offset means IST, the declared timezone. A date alone needs a time. Times are whole minutes.
- **Not enforced:** business hours (the data defines none).
- **Accepted leak:** a mentor clash reveals that a slot is taken, not by whom.

## FAQ search

Words are weighted by rarity (IDF); question matches count double. An entry must cover 30% of the query's weight and match a word not common across FAQs. Function words are ignored; word forms, UK/US spellings and general synonyms (child → student) are merged.

It is lexical. 21 cases fail (13 of 58 held-out, 8 regression) and stay, unchanged, as `xfail(strict=True)`:
- 10 answerable questions return nothing (safe: "not covered").
- 11 return an FAQ that does not answer them (e.g. a fee question gets the sibling discount, F015), so the tool description tells the model to use a result only if it answers the question.

## Limitations

- State is in memory, rebuilt from the log at startup.
- There is no authentication beyond the given identity.
