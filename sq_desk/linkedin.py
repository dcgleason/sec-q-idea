"""Parse the user's own LinkedIn data export (Connections.csv). No scraping, no API."""
import csv
from pathlib import Path

from . import db

COLUMNS = {"First Name": "first_name", "Last Name": "last_name", "URL": "profile_url",
           "Email Address": "email", "Company": "company", "Position": "position"}


def parse_connections(path: Path | str) -> list[dict]:
    """Return rows as dicts. Skips the "Notes" preamble by finding the First Name header."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    start = next((i for i, line in enumerate(lines) if "First Name" in line and "Last Name" in line), None)
    if start is None:
        raise ValueError("No 'First Name' header found; is this LinkedIn's Connections.csv?")
    rows = []
    for raw in csv.DictReader(lines[start:]):
        row = {dst: (raw.get(src) or "").strip() for src, dst in COLUMNS.items()}
        row["connected_on"] = (raw.get("Connected On") or "").strip()
        rows.append(row)
    return rows


def import_rows(conn, rows: list[dict]) -> dict[str, int]:
    counts = {"imported": 0, "skipped": 0, "missing_company": 0}
    for r in rows:
        if not (r["first_name"] or r["last_name"]):
            counts["skipped"] += 1
            continue
        if db.find_duplicate(conn, r["profile_url"], r["first_name"], r["last_name"], r["company"]):
            counts["skipped"] += 1
            continue
        note = f"LinkedIn connection since {r['connected_on']}" if r["connected_on"] else None
        db.add_prospect(conn, first_name=r["first_name"], last_name=r["last_name"],
                        company=r["company"] or None, position=r["position"] or None,
                        email=r["email"] or None, profile_url=r["profile_url"] or None,
                        list="warm", source="linkedin_export", note=note, stage="target")
        counts["imported"] += 1
        if not r["company"]:
            counts["missing_company"] += 1
    return counts
