from conftest import FIXTURE
from sq_desk import linkedin


def test_parser_skips_notes_preamble():
    rows = linkedin.parse_connections(FIXTURE)
    assert len(rows) == 10
    assert rows[0]["first_name"] == "Avery"
    assert rows[0]["position"] == "Co-Founder & CEO"


def test_blank_emails_become_none(conn):
    linkedin.import_rows(conn, linkedin.parse_connections(FIXTURE))
    avery = conn.execute("SELECT * FROM prospects WHERE first_name='Avery'").fetchone()
    jordan = conn.execute("SELECT * FROM prospects WHERE first_name='Jordan'").fetchone()
    assert avery["email"] is None
    assert jordan["email"] == "jordan@example.com"


def test_import_counts_and_duplicates(conn):
    rows = linkedin.parse_connections(FIXTURE)
    counts = linkedin.import_rows(conn, rows)
    # row 8 repeats Avery's URL; row 10 is Jordan at Samplestack under a different URL
    assert counts == {"imported": 8, "skipped": 2, "missing_company": 1}
    assert all(r["list"] == "warm" and r["stage"] == "target"
               for r in conn.execute("SELECT * FROM prospects"))
    again = linkedin.import_rows(conn, rows)
    assert again == {"imported": 0, "skipped": 10, "missing_company": 0}
