"""SQLite storage: prospects, events and stage history."""
import sqlite3
from datetime import date, datetime
from pathlib import Path

STAGES = ["target", "accepted", "messaged", "followed_up", "replied", "call_booked", "call_held",
          "pilot_offered", "pilot_paid", "pilot_delivered", "retainer"]
TERMINAL = ["lost", "disqualified"]
ALL_STAGES = STAGES + TERMINAL
LISTS = ["warm", "complainer", "partner"]
LIST_ORDER = "CASE p.list WHEN 'warm' THEN 0 WHEN 'complainer' THEN 1 ELSE 2 END"

SCHEMA = """
CREATE TABLE IF NOT EXISTS prospects (
  id INTEGER PRIMARY KEY,
  first_name TEXT, last_name TEXT, company TEXT, position TEXT, email TEXT, profile_url TEXT,
  list TEXT NOT NULL CHECK (list IN ('warm','complainer','partner')),
  source TEXT, note TEXT,
  fit_score INTEGER, fit_reasons TEXT, flags TEXT,
  stage TEXT NOT NULL DEFAULT 'target',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  prospect_id INTEGER NOT NULL REFERENCES prospects(id),
  stage TEXT NOT NULL, note TEXT,
  occurred_on TEXT NOT NULL, next_action_on TEXT
);
CREATE INDEX IF NOT EXISTS events_prospect ON events(prospect_id);
"""

FIELDS = ["first_name", "last_name", "company", "position", "email", "profile_url", "list",
          "source", "note", "fit_score", "fit_reasons", "flags", "stage"]


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def add_prospect(conn, **fields) -> int:
    row = {k: fields.get(k) for k in FIELDS}
    row["stage"] = row["stage"] or "target"
    row["created_at"] = row["updated_at"] = _now()
    cols = ", ".join(row)
    cur = conn.execute(f"INSERT INTO prospects ({cols}) VALUES ({', '.join('?' * len(row))})",
                       list(row.values()))
    conn.commit()
    return cur.lastrowid


def find_duplicate(conn, profile_url, first_name, last_name, company):
    if profile_url:
        hit = conn.execute("SELECT id FROM prospects WHERE profile_url = ?", (profile_url,)).fetchone()
        if hit:
            return hit["id"]
    hit = conn.execute(
        "SELECT id FROM prospects WHERE lower(first_name) = lower(?) AND lower(last_name) = lower(?)"
        " AND lower(coalesce(company, '')) = lower(?)",
        (first_name or "", last_name or "", company or "")).fetchone()
    return hit["id"] if hit else None


def get(conn, pid: int):
    return conn.execute("SELECT * FROM prospects WHERE id = ?", (pid,)).fetchone()


def update(conn, pid: int, **fields) -> None:
    fields["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE prospects SET {sets} WHERE id = ?", [*fields.values(), pid])
    conn.commit()


def record_event(conn, pid: int, stage: str, note: str | None = None,
                 occurred_on: date | None = None, next_action_on: date | None = None) -> None:
    if stage not in ALL_STAGES:
        raise ValueError(f"unknown stage {stage!r}; use one of {', '.join(ALL_STAGES)}")
    conn.execute(
        "INSERT INTO events (prospect_id, stage, note, occurred_on, next_action_on) VALUES (?,?,?,?,?)",
        (pid, stage, note, (occurred_on or date.today()).isoformat(),
         next_action_on.isoformat() if next_action_on else None))
    update(conn, pid, stage=stage)


def with_last_event(conn, stage: str):
    """Prospects currently in `stage`, with the date and next-action date of their latest event."""
    return conn.execute(
        "SELECT p.*, e.occurred_on AS last_on, e.next_action_on AS next_on FROM prospects p"
        " JOIN events e ON e.id = (SELECT MAX(id) FROM events WHERE prospect_id = p.id)"
        f" WHERE p.stage = ? ORDER BY e.next_action_on, {LIST_ORDER}, p.id", (stage,)).fetchall()


def stage_counts(conn) -> dict[str, int]:
    rows = conn.execute("SELECT stage, COUNT(*) n FROM prospects GROUP BY stage").fetchall()
    found = {r["stage"]: r["n"] for r in rows}
    return {s: found[s] for s in ALL_STAGES if s in found}


def full_name(p) -> str:
    return f"{p['first_name'] or ''} {p['last_name'] or ''}".strip()
