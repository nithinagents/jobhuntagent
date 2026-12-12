# Principal Job Agent

Finds open Principal and Staff software engineering roles at major companies,
scores each one against your resume with Claude, and writes a daily report of
what is new.

## How it works

```
config.yaml ──> collect ──> filter ──> remember ──> score ──> report
                  │           │           │           │
   job-board APIs ┘   title + US      SQLite      Claude, structured
   Claude + web search  location     (new only)   output vs. resume
```

1. **Collect.** Public job-board APIs for Greenhouse, Ashby, Lever, Workday and
   Amazon. No keys needed.
2. **Discover.** For companies with custom career sites (Google, Microsoft,
   Apple, Meta, Optum, JPMorgan and others) Claude runs an agent loop with a
   web-search tool limited to that company's careers domain and a `record_job`
   tool. Links that never appeared in a search result are flagged as unverified.
3. **Filter.** Title must carry a Principal or Staff level and an engineering
   role; location must be workable from the US. Plain regex, no LLM cost.
4. **Remember.** SQLite keeps every posting, so a rerun only scores new ones.
5. **Score.** Claude rates fit 0-100 against your resume and returns strengths
   and gaps as schema-validated JSON.
6. **Report.** `reports/YYYY-MM-DD.md`, best matches first.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
```

Set `scoring.resume` in `config.yaml` to your resume file.

## Use

```bash
python -m jobagent check                 # test every job board; free, no API key
python -m jobagent run --no-score --no-discover   # free dry run: collect and filter only
python -m jobagent run --limit 10        # score at most 10 postings (cheap first run)
python -m jobagent run                   # the full thing
python -m jobagent run --only ai_labs,Amazon
python -m jobagent report --min-score 75 # everything tracked so far
pytest -q                                # 38 offline tests
```

Schedule it daily with cron:

```
0 7 * * * cd /path/to/principal-job-agent && .venv/bin/python -m jobagent run
```

## Cost

Scoring is one Claude call per *new* matching posting. The first run is the
expensive one (every match is new); later runs only pay for new postings.
Discovery costs up to `max_searches` web searches per company per run
($10 per 1,000 searches) plus tokens. Use `--limit` and `--no-discover` while
you experiment, and check the pricing page for current rates.

## Adding a company

| Careers site looks like | Config |
|---|---|
| `boards.greenhouse.io/acme` or `job-boards.greenhouse.io/acme` | `{name: Acme, source: greenhouse, token: acme}` |
| `jobs.ashbyhq.com/Acme` (case-sensitive) | `{name: Acme, source: ashby, token: Acme}` |
| `jobs.lever.co/acme` | `{name: Acme, source: lever, token: acme}` |
| `acme.wd5.myworkdayjobs.com/Careers` | `{name: Acme, source: workday, url: "https://acme.wd5.myworkdayjobs.com/Careers"}` |
| anything else | `{name: Acme, source: web_search, domains: [acme.com]}` |

Then run `python -m jobagent check --only Acme`.

## Known limits

- Web-search discovery is best-effort. Search indexes lag career sites, so it
  will miss some roles and can surface closed ones. Treat it as a lead list.
- Workday tenants change their URLs now and then; `check` will show a failure.
- The location filter keeps ambiguous values ("Remote", "3 Locations") on
  purpose; the scorer makes the final US call from the description.

## Build-along map (what each file teaches)

| Step | File | Claude concept |
|---|---|---|
| 1 | `models.py`, `sources.py` | none: plain HTTP collectors and normalization |
| 2 | `filters.py`, `store.py` | cheap deterministic gates before any model call |
| 3 | `scorer.py` | system prompts, prompt caching (`cache_control`), structured outputs, refusal/`max_tokens` handling |
| 4 | `discover.py` | the agent loop: `stop_reason` (`tool_use`, `pause_turn`, `end_turn`), `tool_use`/`tool_result` protocol, server vs. client tools, strict tool schemas, grounding checks |
| 5 | `cli.py` | orchestration, per-source error isolation, cost controls |
| 6 | `tests/` | testing agents offline with fake clients |

Ideas to extend it: an MCP server exposing the job database, a Batch API
scoring path, an eval set of hand-labelled postings to measure the scorer,
email delivery of the report.
