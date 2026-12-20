# sq-desk

Private acquisition tooling for the Security Questionnaire Desk. One CLI (`desk`), one SQLite file.
It drafts messages into `outbox/`. **You** copy, edit and send every message by hand.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # add ANTHROPIC_API_KEY; optional, every command works with --no-ai
pytest
```

Run `desk` from this folder (or set `SQ_DESK_HOME` to it). Data lives in `data/desk.db`,
drafts in `outbox/`, CSV exports in `exports/`. All three are gitignored.

Fill in `config/exclusions.txt` before the first `desk score`: companies you must never contact
(employer, its clients, competitors). A match disqualifies the prospect, whatever the score, and the
list is re-checked on every `score`, `draft` and `tonight`.

## First run

```bash
desk import-linkedin ~/Downloads/Connections.csv   # your own LinkedIn export
desk add --list complainer --name "First Last" --company "Co" --position "CTO" \
  --source https://... --note "post about 300-question SIG from a bank"
desk score            # or --no-ai: position keywords + exclusions only
desk review           # a = accept, d = disqualify (asks why), s = skip, q = quit
```

## Nightly loop

```bash
desk tonight                     # calls, follow-ups due, close-outs, new messages, pipeline
# send each message by hand from outbox/tonight-YYYY-MM-DD.md
desk sent 12 14 15               # first send -> messaged (+4 days); second -> followed_up (+7 days)
desk log 14 replied --note "asked for pricing"
desk log 14 call_booked --next 2027-01-08    # --next = the call date, so tonight shows it
desk log 9 lost --note "no response"         # lost/disqualified need --note
```

`desk draft --count 10` writes just the new-message drafts to `outbox/YYYY-MM-DD.md` without the rest of
the nightly list. Neither command changes stages; only `sent` and `log` do.

Caps: 10 new messages a night; 40 messages (first touches plus follow-ups) per Mon–Sun week.
Edit `config/settings.yaml` to change caps, cadence, targets or the model (`claude-haiku-5-5`).

## Sunday review

```bash
desk stats                       # all time
desk stats --since 2027-01-01    # cohort: people who entered each stage on/after that date
desk export                      # CSVs to exports/
```

Stats compares reply rates by list, messages → calls, calls held → paid pilots, pilots → retainers, and
MRR (retainers × $1,250) against the targets in `config/settings.yaml`. A red **KILL** line appears at
30+ calls held with zero paid pilots. Warnings appear at 15+ calls held with zero pilots, or when a rate
falls under its warning line (only once that rate's denominator has 10+ people).

Stages: `target → accepted → messaged → followed_up → replied → call_booked → call_held →
pilot_offered → pilot_paid → pilot_delivered → retainer`, plus `lost` and `disqualified`.

## Never

- **No auto-sending.** The tool writes drafts to files. Nothing is sent by email, LinkedIn or anything else.
- **No LinkedIn automation or scraping.** The only LinkedIn input is your own `Connections.csv` export.
- **No real data in git.** `data/`, `outbox/`, `exports/`, `.env` and any `*.csv` outside `templates/` and
  `tests/fixtures/` are gitignored, and `tests/test_gitignore.py` fails if that changes.
- **No hard-coded keys.** `ANTHROPIC_API_KEY` comes from `.env` or the environment and is never printed.
