from conftest import make
from sq_desk import ai, config, db, scoring


def test_keyword_score_roles():
    assert scoring.keyword_score("Co-Founder & CEO")[0] == 70
    assert scoring.keyword_score("VP of Sales")[0] == 60
    assert scoring.keyword_score("Head of Engineering")[0] == 60
    assert scoring.keyword_score("Senior DevOps Engineer")[0] == 55
    # "Director" contains the letters c-t-o; must not count as CTO
    assert scoring.keyword_score("Director of Marketing")[0] == scoring.NO_MATCH_SCORE


def test_exclusions_disqualify_regardless_of_score(conn, monkeypatch):
    pid = make(conn, company="Fakeco Analytics, Inc.", position="Founder & CEO")
    other = make(conn, first="Other", company="Fine Co", position="CTO")
    excluded = {config.normalize_company("fakeco analytics")}
    # Even a perfect AI score cannot beat an exclusion.
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {
        "fit_score": 100, "reasons": "perfect", "flags": [], "confidence": "high"})
    counts = scoring.score_all(conn, excluded, client=object(), model="m")
    p = db.get(conn, pid)
    assert p["stage"] == "disqualified"
    assert "excluded_company" in p["flags"]
    assert counts["excluded"] == 1
    assert db.get(conn, other)["fit_score"] == 100


def test_exclusion_added_later_still_wins(conn):
    pid = make(conn, company="Latecomer LLC", stage="accepted", fit_score=90)
    scoring.apply_exclusions(conn, {"latecomer"})
    assert db.get(conn, pid)["stage"] == "disqualified"


def test_ai_low_confidence_is_middling_and_flagged(conn, monkeypatch):
    pid = make(conn, company="Unknownco", position="CTO")
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {
        "fit_score": 95, "reasons": "unknown company", "flags": [], "confidence": "low"})
    scoring.score_all(conn, set(), client=object(), model="m")
    p = db.get(conn, pid)
    assert p["fit_score"] == 65 and "low_confidence" in p["flags"]


def test_ai_gov_flag_caps_score(conn, monkeypatch):
    pid = make(conn, company="Govco", position="CEO")
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {
        "fit_score": 80, "reasons": "sells to agencies", "flags": ["gov"], "confidence": "high"})
    scoring.score_all(conn, set(), client=object(), model="m")
    assert db.get(conn, pid)["fit_score"] <= 15


def test_ai_failure_falls_back_to_keywords(conn, monkeypatch):
    pid = make(conn, position="CTO")
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: None)
    counts = scoring.score_all(conn, set(), client=object(), model="m")
    assert db.get(conn, pid)["fit_score"] == 70 and counts["fallback"] == 1


def test_no_key_means_no_client(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert ai.get_client(False)[0] is None
    assert ai.get_client(True)[0] is None
