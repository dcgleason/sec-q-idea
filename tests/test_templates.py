from conftest import make
from sq_desk import ai, db, messages


def test_warm_without_opening_line_has_no_double_spaces(home, conn):
    p = db.get(conn, make(conn, first="Avery", company="Fakeco"))
    _, body = messages.render(home, p)
    assert "  " not in body
    assert body.startswith("Hey Avery, hope things are good at Fakeco. Quick question:")
    assert "{" not in body


def test_warm_with_opening_line(home, conn, monkeypatch):
    p = db.get(conn, make(conn, first="Avery", company="Fakeco"))
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {
        "opening_line": "Saw Fakeco just closed its SOC 2 Type II.", "post_topic": ""})
    _, body = messages.render(home, p, client=object(), model="m")
    assert "Fakeco. Saw Fakeco just closed its SOC 2 Type II. Quick question:" in body


def test_overlong_opening_line_is_dropped(home, conn, monkeypatch):
    p = db.get(conn, make(conn))
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {"opening_line": "word " * 30, "post_topic": ""})
    _, body = messages.render(home, p, client=object(), model="m")
    assert "word" not in body


def test_complainer_uses_note_as_topic(home, conn):
    p = db.get(conn, make(conn, list_="complainer", first="Riley", note="200-question vendor reviews"))
    _, body = messages.render(home, p)
    assert body == ("Hey Riley, saw your post about 200-question vendor reviews. Quick question: "
                    "how are you handling those now: founder, engineer or a tool?")


def test_partner_has_subject(home, conn):
    p = db.get(conn, make(conn, list_="partner"))
    subject, body = messages.render(home, p)
    assert subject == "Referral for your SOC 2 clients"
    assert body.startswith("Hello,") and "Subject" not in body


def test_fill_collapses_spaces():
    assert messages.fill("a {x} b", x="") == "a b"
    assert messages.fill("a {x} b", x="mid") == "a mid b"
