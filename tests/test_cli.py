"""End-to-end through the real CLI on the fake fixture, --no-ai, no network."""
from typer.testing import CliRunner

from conftest import FIXTURE
from sq_desk.cli import app

run = CliRunner().invoke


def test_full_loop(home):
    (home / "config" / "exclusions.txt").write_text("Imaginary Federal\n")
    assert "Imported 8" in run(app, ["import-linkedin", str(FIXTURE)]).output
    assert "disqualified by exclusions 1" in run(app, ["score", "--no-ai"]).output
    out = run(app, ["review"], input="a\na\nd\nnot a buyer\nq\n").output
    assert "accepted 2 · disqualified 1" in out
    draft = run(app, ["draft", "--count", "3", "--no-ai"])
    assert draft.exit_code == 0 and "Wrote 2 drafts" in draft.output
    text = next((home / "outbox").glob("2*.md")).read_text()
    assert "Imaginary" not in text and "  " not in text
    assert "messaged" in run(app, ["sent", "1", "2"]).output
    assert "followed_up" in run(app, ["sent", "1"]).output
    assert run(app, ["log", "2", "lost"]).exit_code == 1  # needs --note
    assert run(app, ["log", "2", "replied", "--note", "asked for pricing"]).exit_code == 0
    assert run(app, ["tonight", "--no-ai"]).exit_code == 0
    assert "MRR $0" in run(app, ["stats"]).output
    assert run(app, ["export"]).exit_code == 0
    assert len(list((home / "exports").glob("*.csv"))) == 2
