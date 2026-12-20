"""Stage moves, the nightly list and the funnel stats."""
from datetime import date, timedelta
from pathlib import Path

from . import db, messages


def mark_sent(conn, pid: int, today: date, cfg: dict) -> str:
    p = db.get(conn, pid)
    if not p:
        return f"#{pid}: no such prospect"
    cad = cfg["cadence"]
    if p["stage"] in ("target", "accepted"):
        db.record_event(conn, pid, "messaged", occurred_on=today,
                        next_action_on=today + timedelta(days=cad["followup_after_days"]))
        return f"#{pid} {db.full_name(p)}: messaged, follow up {today + timedelta(days=cad['followup_after_days'])}"
    if p["stage"] == "messaged":
        db.record_event(conn, pid, "followed_up", occurred_on=today,
                        next_action_on=today + timedelta(days=cad["no_reply_after_days"]))
        return f"#{pid} {db.full_name(p)}: followed_up, close out {today + timedelta(days=cad['no_reply_after_days'])}"
    return f"#{pid} {db.full_name(p)}: stage is {p['stage']}; not changed (use desk log)"


def log_stage(conn, pid: int, stage: str, note: str | None, on: date | None, next_on: date | None) -> None:
    if not db.get(conn, pid):
        raise ValueError(f"no prospect #{pid}")
    if stage in db.TERMINAL and not note:
        raise ValueError(f"{stage} needs --note with a reason")
    db.record_event(conn, pid, stage, note=note, occurred_on=on, next_action_on=next_on)


def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())


def sent_this_week(conn, today: date) -> int:
    return conn.execute("SELECT COUNT(*) FROM events WHERE stage IN ('messaged','followed_up')"
                        " AND occurred_on >= ? AND occurred_on <= ?",
                        (week_start(today).isoformat(), today.isoformat())).fetchone()[0]


def tonight(conn, root: Path, cfg: dict, today: date, client=None) -> str:
    cad, caps, model = cfg["cadence"], cfg["caps"], cfg.get("model", "")
    out = [f"# Tonight · {today.isoformat()}\n"]

    horizon = today + timedelta(days=cad["call_window_days"])
    calls = [p for p in db.with_last_event(conn, "call_booked") if p["next_on"] and p["next_on"] <= horizon.isoformat()]
    out.append(f"## 1. Calls in the next {cad['call_window_days']} days ({len(calls)})\n")
    for p in calls:
        late = "  ← past; log call_held or lost" if p["next_on"] < today.isoformat() else ""
        out.append(f"- {p['next_on']} · #{p['id']} {db.full_name(p)} · {p['company'] or '?'}{late}")
    out.append("" if calls else "_None._\n")

    due = [p for p in db.with_last_event(conn, "messaged") if p["next_on"] and p["next_on"] <= today.isoformat()]
    out.append(f"## 2. Follow-ups due ({len(due)})\n")
    for p in due:
        subject, body = messages.render(root, p, template="followup")
        out.append(f"_due {p['next_on']}_\n\n" + messages.block(p, subject, body))
    out.append("" if due else "_None._\n")

    cutoff = (today - timedelta(days=cad["no_reply_after_days"])).isoformat()
    stale = [p for p in db.with_last_event(conn, "followed_up") if p["last_on"] <= cutoff]
    out.append(f"## 3. No reply {cad['no_reply_after_days']}+ days after follow-up ({len(stale)})\n")
    for p in stale:
        out.append(f"- #{p['id']} {db.full_name(p)} · followed up {p['last_on']} → "
                   f"`desk log {p['id']} lost --note \"no response\"`")
    out.append("" if stale else "_None._\n")

    week = sent_this_week(conn, today)
    room = max(0, min(caps["per_night"], caps["per_week"] - week - len(due)))
    new = messages.next_accepted(conn, room) if room else []
    out.append(f"## 4. New messages ({len(new)}) · {week}/{caps['per_week']} sent this week, "
               f"{len(due)} follow-ups due tonight\n")
    if not room:
        out.append(f"_Weekly cap of {caps['per_week']} reached. No new messages tonight._\n")
    for p in new:
        subject, body = messages.render(root, p, client=client, model=model)
        out.append(messages.block(p, subject, body))
    if room and not new:
        out.append("_No accepted prospects. Run `desk score` and `desk review`._\n")
    if new:
        out.append(f"After sending: `desk sent {' '.join(str(p['id']) for p in new)}`\n")

    counts = db.stage_counts(conn)
    out.append("## 5. Pipeline\n\n" + (" · ".join(f"{s} {n}" for s, n in counts.items()) or "empty") + "\n")
    return "\n".join(out)


def _journeys(conn) -> dict[int, dict]:
    """Per prospect: list, furthest stage index reached, and the first date each index was reached."""
    out: dict[int, dict] = {}
    for e in conn.execute("SELECT e.prospect_id pid, e.stage, e.occurred_on, p.list FROM events e"
                          " JOIN prospects p ON p.id = e.prospect_id ORDER BY e.occurred_on, e.id"):
        if e["stage"] not in db.STAGES:
            continue
        j = out.setdefault(e["pid"], {"list": e["list"], "max": -1, "dates": []})
        j["max"] = max(j["max"], db.STAGES.index(e["stage"]))
        j["dates"].append((db.STAGES.index(e["stage"]), e["occurred_on"]))
    return out


def _rate(journeys, frm: str, to: str, since: date | None, lst: str | None = None) -> tuple[int, int]:
    """Of people who reached `frm` (on/after `since`), how many went on to reach `to`."""
    fi, ti = db.STAGES.index(frm), db.STAGES.index(to)
    num = den = 0
    for j in journeys.values():
        if lst and j["list"] != lst:
            continue
        entered = min((d for i, d in j["dates"] if i >= fi), default=None)
        if not entered or (since and entered < since.isoformat()):
            continue
        den += 1
        num += j["max"] >= ti
    return num, den


def stats(conn, cfg: dict, since: date | None = None) -> dict:
    j = _journeys(conn)
    t, w = cfg["targets"], cfg["warnings"]
    min_n = cfg.get("min_sample_for_rate_warnings", 0)
    rows = []

    def add(label, frm, to, target, warn=None, lst=None):
        num, den = _rate(j, frm, to, since, lst)
        rate = num / den if den else None
        low = target[0] if isinstance(target, list) else target
        warned = warn is not None and rate is not None and den >= min_n and rate < warn
        rows.append({"label": label, "num": num, "den": den, "rate": rate, "target": target,
                     "warn_below": warn, "below_target": rate is not None and rate < low, "warning": warned})

    for lst in db.LISTS:
        add(f"Reply rate · {lst}", "messaged", "replied", t["reply_rate"][lst], w["reply_rate"].get(lst), lst)
    add("Messages → calls", "messaged", "call_booked", t["message_to_call"], w["message_to_call"])
    add("Calls held → paid pilots", "call_held", "pilot_paid", t["call_to_pilot"])
    add("Paid pilots → retainers", "pilot_paid", "retainer", t["pilot_to_retainer"], w["pilot_to_retainer"])

    calls_held = _rate(j, "call_held", "call_held", since)[1]
    pilots = _rate(j, "pilot_paid", "pilot_paid", since)[1]
    retainers = conn.execute("SELECT COUNT(*) FROM prospects WHERE stage = 'retainer'").fetchone()[0]
    kill = calls_held >= cfg["kill"]["calls_held_without_pilot"] and pilots == 0
    warnings = [f"{r['label']} is {r['rate']:.0%} ({r['num']}/{r['den']}), under the {r['warn_below']:.0%} warning line"
                for r in rows if r["warning"]]
    if not kill and calls_held >= w["calls_held_without_pilot"] and pilots == 0:
        warnings.insert(0, f"{calls_held} calls held and zero paid pilots")
    return {"rows": rows, "calls_held": calls_held, "pilots_paid": pilots, "retainers": retainers,
            "mrr": retainers * cfg["prices"]["retainer"], "kill": kill, "warnings": warnings,
            "funnel": db.stage_counts(conn)}
