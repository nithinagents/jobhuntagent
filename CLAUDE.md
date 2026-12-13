# Principal Job Agent

A Python agent that finds open Principal and Staff software engineering roles
at major companies, scores each against the owner's resume with Claude, and
writes a daily report of what is new. It is both a real job-search tool and a
portfolio / certification-practice project.

## How to work with me on this (important)

I am **building this myself to learn**, with you as a tutor. A complete
reference implementation already exists in this repo; treat it as the answer
key, not as the thing to hand me.

- Teach in 30-minute sessions, one topic each (plan below).
- Pattern per session: state the problem, show real data, ask me 2-3 design
  questions, wait for my answers, then compare my design with the reference
  code and run it. End with one check question.
- Do not write or rewrite large chunks for me unless I ask. Prefer that I type
  the code into `workspace/` (my own build) and you review it.
- I am a senior Java backend developer (about 15 years) and newer to Python.
  Java analogies help. Skip beginner programming explanations.
- Tie each session to the Claude API concept it exercises. I am preparing for
  Claude certification exams and want extra drilling on: `stop_reason`
  handling, the `tool_use` / `tool_result` protocol, and prompt caching rules.
- Be direct about mistakes in my answers and explain why they matter.

## Session plan and progress

| # | Topic | Files | Status |
|---|---|---|---|
| 1 | Job model + Greenhouse collector | `models.py`, `sources.py` | done |
| 2 | Ashby, Lever, Amazon collectors | `sources.py` | in progress (Ashby, Lever done; Amazon next) |
| 3 | Workday collector (paging, lazy detail fetch) | `sources.py` | |
| 4 | Title and location filters, with tests | `filters.py` | |
| 5 | SQLite store and dedupe | `store.py` | |
| 6 | Scorer: system prompt + structured output | `scorer.py` | |
| 7 | Scorer: prompt caching + failure handling | `scorer.py` | |
| 8 | Discovery agent loop | `discover.py` | |
| 9 | Grounding checks and `pause_turn` | `discover.py` | |
| 10 | CLI, report, scheduling | `cli.py`, `report.py` | |

### Session 1 recap

- Normalized `Job` fields: source, company, job_id (always str), title,
  location, url, posted_at, description, remote (`None` = board did not say).
- My first design missed `location` (the next stage filters on it) and put
  `updated_at` in the dedupe key. Lesson: a key is built only from values that
  never change. Final key: `source:company:job_id`.
- `company` comes from config, not the API response (names are inconsistent).
- Greenhouse `content` is double-escaped HTML; unescape, then strip tags,
  before any model reads it.

### Session 2 progress (2026-12-12)

- Answered carry-over: two ids give two rows; correct (may be different reqs). Cost: duplicate report lines and double scoring; group by company+title in the report later, not in the key.
- Wrote `fetch_ashby` in `workspace/sources.py`; matches reference on 905 OpenAI jobs except the country suffix.
- Lessons: `.get(k, default)` covers a missing key, not a null, so use `x.get(k) or []`; `not x` treats `None` as false, so use `is False` for tri-state flags; never turn "unknown" into a fact (`remote`, `isListed`).
- Workspace: git repo, `.venv`, VS Code with AI suggestions off via `.vscode/settings.json`.

- 2026-12-13: country suffix added; `fetch_ashby` matches reference on all 904 jobs. GitHub remote `nithinagents/jobhuntagent` set up (pushes as nithinagents with a PAT). Ruff formats on save.

- 2026-12-13: `fetch_lever` written; matches reference on 309 Palantir jobs (remote gives False instead of None for a missing workplaceType; accepted). Lessons: `d[k]` throws KeyError, `d.get(k)` = Java Map.get; lists only `[i]`; use `[]` for required fields, `.get` for optional; `Job(...)` has no `new`.
- Teaching style: teach each Python idiom with a Java analogy and a different example; Nithin writes the real line. No syntax quizzes.

**Resume session 2 with:** Amazon (paged search, dedupe across queries with a dict, `id_icims` as job_id).

**Session 1 carry-over question (answered):** one posting lists
"San Francisco, CA | Seattle, WA". If a company instead publishes that as two
postings with two ids, what does our key do, and is it a problem for the report?

## Decisions already made

- Coded agent I own (not a hosted scheduled task). Python.
- Companies: Big Tech, AI labs, healthcare tech, finance/enterprise (see
  `config.yaml`).
- Location: anywhere in the US, remote, hybrid or onsite.
- Titles: Principal focus; Staff-level titles included.
- Every new role is scored against my resume.

## Architecture

```
config.yaml -> collect -> filter -> remember -> score -> report
```

- `jobagent/sources.py` collectors for public job-board APIs, no keys:
  Greenhouse, Ashby, Lever, Workday (POST search + lazy detail), Amazon.
- `jobagent/discover.py` Claude agent loop for companies without a public API:
  server tool `web_search` (limited to the company's careers domains) plus
  client tool `record_job`. URLs never seen in a search result are kept but
  marked `verified=False`.
- `jobagent/filters.py` regex title and US-location gates, before any LLM call.
  Ambiguous locations are kept on purpose.
- `jobagent/store.py` SQLite; only postings without a score go to the scorer.
- `jobagent/scorer.py` `client.messages.parse(..., output_format=Assessment)`
  with the resume in a cached system block. Off-target roles are capped at 30.
- `jobagent/report.py` markdown report, `reports/YYYY-MM-DD.md`.
- `jobagent/cli.py` `run`, `check`, `report`; one failing source never sinks a run.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q                                          # 38 offline tests
python -m jobagent check                           # test every job board, free
python -m jobagent run --no-score --no-discover    # free dry run
python -m jobagent run --limit 10                  # cheap scored run
python -m jobagent run
```

Needs `ANTHROPIC_API_KEY` for scoring and discovery, and `scoring.resume` in
`config.yaml` set to my resume (kept in `~/resumes/`).

## Current state: what is verified and what is not

- All 38 tests pass, against faked job boards and a faked Claude client.
- The reference code has **never been run against live job boards or the live
  Claude API**. First real task: run `python -m jobagent check` and fix
  whatever fails.
- Response shapes for Greenhouse, Ashby, Lever and Amazon were confirmed from
  real responses. The Workday collector was written from documentation only.
- Board tokens confirmed: greenhouse `anthropic`, `stripe`, `airbnb`,
  `databricks`; ashby `openai`; lever `palantir`. The three Workday URLs in
  `config.yaml` are unconfirmed. Greenhouse `deepmind` does not exist.
- Model IDs in `config.yaml` (`claude-sonnet-5-5` etc.) and the web search tool
  type `web_search_20250305` should be re-checked against current docs.
- Web-search discovery is best-effort: it misses roles and can surface closed ones.

## Conventions

- Python 3.10+, type hints, dataclasses for data, Pydantic only for model output.
- No LLM call where a regex or a SQL query will do.
- Every collector gets an offline test with a fixture in `tests/test_agent.py`.
- Never commit `data/`, `reports/`, `.venv/`, a resume, or an API key.

## Ideas for later

MCP server over the job database, Batch API scoring path, an eval set of
hand-labelled postings to measure the scorer, email delivery of the report.
