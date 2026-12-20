from datetime import date, timedelta

import pytest

from conftest import make
from sq_desk import db, pipeline

TODAY = date(2026, 12, 16)  # a Wednesday; week starts Mon 2026-12-14


def last_event(conn, pid):
    return conn.execute("SELECT * FROM events WHERE prospect_id=? ORDER BY id DESC", (pid,)).fetchone()


# --- sent -------------------------------------------------------------------

def test_sent_first_time_then_follow_up(conn, cfg):
    pid = make(conn, stage="accepted")
    pipeline.mark_sent(conn, pid, TODAY, cfg)
    e = last_event(conn, pid)
    assert db.get(conn, pid)["stage"] == "messaged"
    assert (e["occurred_on"], e["next_action_on"]) == ("2026-12-16", "2026-12-20")

    later = TODAY + timedelta(days=4)
    pipeline.mark_sent(conn, pid, later, cfg)
    e = last_event(conn, pid)
    assert db.get(conn, pid)["stage"] == "followed_up"
    assert (e["occurred_on"], e["next_action_on"]) == ("2026-12-20", "2026-12-27")


def test_sent_leaves_later_stages_alone(conn, cfg):
    pid = make(conn, stage="replied")
    assert "not changed" in pipeline.mark_sent(conn, pid, TODAY, cfg)
    assert db.get(conn, pid)["stage"] == "replied"


def test_log_requires_note_for_terminal(conn):
    pid = make(conn)
    with pytest.raises(ValueError):
        pipeline.log_stage(conn, pid, "lost", None, None, None)
    pipeline.log_stage(conn, pid, "lost", "no response", TODAY, None)
    assert db.get(conn, pid)["stage"] == "lost"


# --- tonight ----------------------------------------------------------------

def new_section(report):
    return report.split("## 4.")[1].split("## 5.")[0]


def test_tonight_nightly_cap_and_warm_first(home, conn, cfg):
    for i in range(6):
        make(conn, list_="partner", stage="accepted", first=f"Partner{i}", fit_score=99)
    for i in range(8):
        make(conn, list_="warm", stage="accepted", first=f"Warm{i}", fit_score=10)
    report = pipeline.tonight(conn, home, cfg, TODAY)
    section = new_section(report)
    assert section.count("### #") == 10
    assert section.count("· warm\n") == 8 and section.count("· partner\n") == 2
    assert section.index("Warm7") < section.index("Partner")


def test_tonight_weekly_cap(home, conn, cfg):
    for i in range(5):
        make(conn, stage="accepted", first=f"New{i}")
    sent = [make(conn, stage="accepted", first=f"Old{i}") for i in range(37)]
    for pid in sent:  # 37 sent Monday of this week
        db.record_event(conn, pid, "messaged", occurred_on=date(2026, 12, 14),
                        next_action_on=date(2026, 12, 30))
    section = new_section(pipeline.tonight(conn, home, cfg, TODAY))
    assert section.count("### #") == 3  # 40 - 37

    for pid in sent[:3]:
        db.record_event(conn, pid, "followed_up", occurred_on=date(2026, 12, 15))
    section = new_section(pipeline.tonight(conn, home, cfg, TODAY))
    assert section.count("### #") == 0 and "Weekly cap" in section


def test_last_week_does_not_count(home, conn, cfg):
    old = [make(conn, stage="accepted", first=f"Old{i}") for i in range(40)]
    for pid in old:
        db.record_event(conn, pid, "messaged", occurred_on=date(2026, 12, 11), next_action_on=date(2026, 12, 30))
    make(conn, stage="accepted", first="Fresh")
    assert new_section(pipeline.tonight(conn, home, cfg, TODAY)).count("### #") == 1


def test_tonight_follow_ups_and_seven_day_rule(home, conn, cfg):
    due = make(conn, first="Due")
    db.record_event(conn, due, "messaged", occurred_on=TODAY - timedelta(days=5), next_action_on=TODAY - timedelta(days=1))
    notyet = make(conn, first="Notyet")
    db.record_event(conn, notyet, "messaged", occurred_on=TODAY - timedelta(days=1), next_action_on=TODAY + timedelta(days=3))
    stale = make(conn, first="Stale")
    db.record_event(conn, stale, "followed_up", occurred_on=TODAY - timedelta(days=7))
    fresh = make(conn, first="Fresh")
    db.record_event(conn, fresh, "followed_up", occurred_on=TODAY - timedelta(days=6))
    call = make(conn, first="Caller")
    db.record_event(conn, call, "call_booked", occurred_on=TODAY, next_action_on=TODAY + timedelta(days=2))
    far = make(conn, first="Faraway")
    db.record_event(conn, far, "call_booked", occurred_on=TODAY, next_action_on=TODAY + timedelta(days=3))

    report = pipeline.tonight(conn, home, cfg, TODAY)
    calls, rest = report.split("## 2.")
    follow, rest = rest.split("## 3.")
    nore = rest.split("## 4.")[0]
    assert "Caller" in calls and "Faraway" not in calls
    assert "PDue" in follow and "Following up once." in follow and "Notyet" not in follow
    assert "PStale" in nore and f'desk log {stale} lost --note "no response"' in nore
    assert "Fresh" not in nore


# --- stats ------------------------------------------------------------------

def journey(conn, list_, stages, start=date(2026, 11, 2)):
    pid = make(conn, list_=list_, first=f"{list_}{conn.execute('SELECT COUNT(*) FROM prospects').fetchone()[0]}")
    for i, s in enumerate(stages):
        db.record_event(conn, pid, s, note="x" if s in db.TERMINAL else None, occurred_on=start + timedelta(days=i))
    return pid


def test_stats_rates_and_mrr(conn, cfg):
    # warm: 10 messaged, 3 replied; one of those reached call_held -> pilot_paid -> retainer
    journey(conn, "warm", ["messaged", "replied", "call_booked", "call_held", "pilot_paid", "retainer"])
    journey(conn, "warm", ["messaged", "replied", "call_booked", "call_held", "lost"])
    journey(conn, "warm", ["messaged", "replied"])
    for _ in range(7):
        journey(conn, "warm", ["messaged", "followed_up", "lost"])
    # complainer: 4 messaged, 1 replied, and it skipped straight to call_booked
    journey(conn, "complainer", ["messaged", "call_booked"])
    for _ in range(3):
        journey(conn, "complainer", ["messaged"])

    s = pipeline.stats(conn, cfg)
    rows = {r["label"]: r for r in s["rows"]}
    assert (rows["Reply rate · warm"]["num"], rows["Reply rate · warm"]["den"]) == (3, 10)
    assert rows["Reply rate · warm"]["rate"] == pytest.approx(0.30)
    assert (rows["Reply rate · complainer"]["num"], rows["Reply rate · complainer"]["den"]) == (1, 4)
    assert rows["Reply rate · partner"]["rate"] is None
    assert (rows["Messages → calls"]["num"], rows["Messages → calls"]["den"]) == (3, 14)
    assert (rows["Calls held → paid pilots"]["num"], rows["Calls held → paid pilots"]["den"]) == (1, 2)
    assert rows["Paid pilots → retainers"]["rate"] == 1.0
    assert s["mrr"] == 1250 and s["retainers"] == 1
    assert not s["kill"] and s["warnings"] == []


def test_stats_since_filters_cohort(conn, cfg):
    journey(conn, "warm", ["messaged", "replied"], start=date(2026, 10, 1))
    journey(conn, "warm", ["messaged"], start=date(2026, 12, 1))
    s = pipeline.stats(conn, cfg, since=date(2026, 11, 1))
    warm = next(r for r in s["rows"] if r["label"] == "Reply rate · warm")
    assert (warm["num"], warm["den"]) == (0, 1)


def test_kill_flag(conn, cfg):
    for _ in range(30):
        journey(conn, "warm", ["messaged", "replied", "call_booked", "call_held", "lost"])
    s = pipeline.stats(conn, cfg)
    assert s["kill"] and s["calls_held"] == 30 and s["pilots_paid"] == 0


def test_warning_flags(conn, cfg):
    for _ in range(15):
        journey(conn, "warm", ["messaged", "replied", "call_booked", "call_held", "lost"])
    s = pipeline.stats(conn, cfg)
    assert not s["kill"]
    assert any("15 calls held and zero paid pilots" in w for w in s["warnings"])


def test_rate_warning_needs_minimum_sample(conn, cfg):
    for _ in range(9):
        journey(conn, "warm", ["messaged"])
    assert pipeline.stats(conn, cfg)["warnings"] == []  # 0/9: too few to judge
    journey(conn, "warm", ["messaged"])
    warns = pipeline.stats(conn, cfg)["warnings"]
    assert any("Reply rate · warm" in w for w in warns)
    assert any("Messages → calls" in w for w in warns)
