"""`desk` command line. Drafts go to outbox/; you send every message by hand."""
import csv
from datetime import date
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from . import ai, config, db, linkedin, messages, pipeline, scoring

app = typer.Typer(add_completion=False, no_args_is_help=True, help=__doc__)
console = Console()


def _ctx():
    root = config.home()
    return root, config.settings(root), db.connect(root / "data" / "desk.db")


def _client(no_ai: bool):
    client, why = ai.get_client(no_ai)
    if why and why != "--no-ai":
        console.print(f"[yellow]{why}[/yellow]")
    return client


def _date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise typer.BadParameter(f"{value!r} is not YYYY-MM-DD")


@app.command("import-linkedin")
def import_linkedin(path: str):
    """Import your own LinkedIn Connections.csv export as the warm list."""
    _, _, conn = _ctx()
    c = linkedin.import_rows(conn, linkedin.parse_connections(path))
    console.print(f"Imported {c['imported']} · skipped {c['skipped']} (duplicates or blank) · "
                  f"missing company {c['missing_company']}")


@app.command()
def add(list_: str = typer.Option(..., "--list", help="complainer or partner"),
        name: str = typer.Option(...), company: str = typer.Option(""), position: str = typer.Option(""),
        source: str = typer.Option("", help="URL of the post, or how you found them"),
        note: str = typer.Option("", help="What they posted or how you know them"),
        email: str = typer.Option("")):
    """Add one prospect by hand."""
    if list_ not in ("complainer", "partner", "warm"):
        raise typer.BadParameter("--list must be complainer, partner or warm")
    _, _, conn = _ctx()
    first, _, last = name.strip().partition(" ")
    if db.find_duplicate(conn, None, first, last, company):
        console.print("[yellow]Already in the desk; not added.[/yellow]")
        raise typer.Exit(1)
    pid = db.add_prospect(conn, first_name=first, last_name=last, company=company or None,
                          position=position or None, email=email or None, list=list_,
                          source=source or None, note=note or None, stage="target")
    console.print(f"Added #{pid} {name} ({list_})")


@app.command()
def score(limit: Optional[int] = None, no_ai: bool = typer.Option(False, "--no-ai")):
    """Score unscored prospects for fit. Exclusions always disqualify."""
    root, cfg, conn = _ctx()
    c = scoring.score_all(conn, config.exclusions(root), _client(no_ai), cfg.get("model", ""), limit)
    console.print(f"Scored {c['scored']} (AI {c['ai']}, keyword {c['scored'] - c['ai']}"
                  + (f", AI failed → keyword {c['fallback']}" if c["fallback"] else "")
                  + f") · disqualified by exclusions {c['excluded']}")


@app.command()
def review(limit: int = 20):
    """Accept (a), disqualify (d), skip (s) or quit (q) scored prospects, best first."""
    _, _, conn = _ctx()
    rows = conn.execute("SELECT * FROM prospects WHERE stage = 'target' AND fit_score IS NOT NULL"
                        " ORDER BY fit_score DESC, id LIMIT ?", (limit,)).fetchall()
    if not rows:
        console.print("Nothing to review. Run `desk score` first.")
        return
    table = Table("#", "Name", "Company", "Position", "Score", "Flags", "Reasons", show_lines=True)
    for p in rows:
        table.add_row(str(p["id"]), db.full_name(p), p["company"] or "", p["position"] or "",
                      str(p["fit_score"]), p["flags"] or "", p["fit_reasons"] or "")
    console.print(table)
    done = {"accepted": 0, "disqualified": 0, "skipped": 0}
    for p in rows:
        while True:
            key = console.input(f"#{p['id']} {db.full_name(p)} · {p['company'] or '?'} · {p['fit_score']}"
                                " — (a)ccept (d)isqualify (s)kip (q)uit: ").strip().lower()[:1]
            if key in ("a", "d", "s", "q"):
                break
        if key == "q":
            break
        if key == "a":
            db.record_event(conn, p["id"], "accepted", note="accepted in review")
            done["accepted"] += 1
        elif key == "d":
            reason = ""
            while not reason:
                reason = console.input("  Reason: ").strip()
            db.record_event(conn, p["id"], "disqualified", note=reason)
            done["disqualified"] += 1
        else:
            done["skipped"] += 1
    console.print(" · ".join(f"{k} {v}" for k, v in done.items()))


@app.command()
def draft(count: int = 10, no_ai: bool = typer.Option(False, "--no-ai")):
    """Draft messages for the next accepted prospects into outbox/YYYY-MM-DD.md. Stages don't change."""
    root, cfg, conn = _ctx()
    scoring.apply_exclusions(conn, config.exclusions(root))
    client = _client(no_ai)
    rows = messages.next_accepted(conn, count)
    if not rows:
        console.print("No accepted prospects. Run `desk review`.")
        return
    blocks = [messages.block(p, *messages.render(root, p, client=client, model=cfg.get("model", ""))) for p in rows]
    path = root / "outbox" / f"{date.today().isoformat()}.md"
    path.write_text(f"# Drafts · {date.today().isoformat()}\n\nCopy, edit, send by hand. Then "
                    f"`desk sent {' '.join(str(p['id']) for p in rows)}`\n\n" + "\n".join(blocks))
    console.print(Markdown(path.read_text()))
    console.print(f"[green]Wrote {len(rows)} drafts to {path.relative_to(root)}[/green]")


@app.command()
def sent(ids: list[int]):
    """Record that you sent a message: first time → messaged (+4 days), again → followed_up (+7 days)."""
    root, cfg, conn = _ctx()
    for pid in ids:
        console.print(pipeline.mark_sent(conn, pid, date.today(), cfg))


@app.command()
def log(pid: int, stage: str, note: Optional[str] = typer.Option(None),
        on: Optional[str] = typer.Option(None, "--date", help="YYYY-MM-DD, default today"),
        next_: Optional[str] = typer.Option(None, "--next", help="YYYY-MM-DD next action (call date for call_booked)")):
    """Move a prospect to any stage. lost and disqualified need --note."""
    _, _, conn = _ctx()
    if stage not in db.ALL_STAGES:
        raise typer.BadParameter(f"stage must be one of: {', '.join(db.ALL_STAGES)}")
    try:
        pipeline.log_stage(conn, pid, stage, note, _date(on), _date(next_))
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    if stage == "call_booked" and not next_:
        console.print("[yellow]Tip: add --next CALL_DATE so `desk tonight` shows the call.[/yellow]")
    console.print(f"#{pid} → {stage}")


@app.command()
def tonight(no_ai: bool = typer.Option(False, "--no-ai")):
    """Tonight's list: calls, follow-ups, close-outs, new messages, pipeline."""
    root, cfg, conn = _ctx()
    scoring.apply_exclusions(conn, config.exclusions(root))
    today = date.today()
    report = pipeline.tonight(conn, root, cfg, today, _client(no_ai))
    path = root / "outbox" / f"tonight-{today.isoformat()}.md"
    path.write_text(report)
    console.print(Markdown(report))
    console.print(f"[green]Wrote {path.relative_to(root)}[/green]")


@app.command()
def stats(since: Optional[str] = None):
    """Funnel and conversion rates against the targets in config/settings.yaml."""
    _, cfg, conn = _ctx()
    s = pipeline.stats(conn, cfg, _date(since))
    if s["kill"]:
        console.print(f"[bold white on red] KILL: {s['calls_held']} calls held and zero paid pilots. "
                      "Stop and rethink the offer. [/]")
    for w in s["warnings"]:
        console.print(f"[yellow]WARNING: {w}[/yellow]")
    console.print("Funnel: " + (" · ".join(f"{k} {v}" for k, v in s["funnel"].items()) or "empty"))
    table = Table("Metric", "Actual", "n", "Target", title=f"Rates{' since ' + since if since else ''}")
    for r in s["rows"]:
        tgt = r["target"]
        tgt = f"{tgt[0]:.0%}–{tgt[1]:.0%}" if isinstance(tgt, list) else f"{tgt:.0%}"
        actual = "—" if r["rate"] is None else f"{r['rate']:.0%}"
        color = "red" if r["warning"] else "yellow" if r["below_target"] else "green"
        table.add_row(r["label"], f"[{color}]{actual}[/{color}]" if r["rate"] is not None else actual,
                      f"{r['num']}/{r['den']}", tgt)
    console.print(table)
    console.print(f"Calls held {s['calls_held']} · paid pilots {s['pilots_paid']} · retainers {s['retainers']} · "
                  f"MRR ${s['mrr']:,}")


@app.command()
def export():
    """Write prospects and events to CSV in exports/."""
    root, _, conn = _ctx()
    stamp = date.today().isoformat()
    for table in ("prospects", "events"):
        cur = conn.execute(f"SELECT * FROM {table} ORDER BY id")
        path = root / "exports" / f"{table}-{stamp}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow([d[0] for d in cur.description])
            w.writerows(cur.fetchall())
        console.print(f"Wrote {path.relative_to(root)}")


if __name__ == "__main__":
    app()
