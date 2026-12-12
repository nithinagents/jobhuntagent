"""Command line entry point: python -m jobagent {run,check,report}"""

from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import yaml

from . import filters
from .models import Job
from .report import render
from .sources import FETCHERS, HYDRATORS, make_client
from .store import Store


def load_config(path: str) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cfg.setdefault("search", {})
    cfg.setdefault("scoring", {})
    cfg.setdefault("discovery", {})
    return cfg


def pick_companies(cfg: dict, only: str | None) -> list[dict]:
    companies = cfg.get("companies") or []
    if only:
        wanted = {w.strip().lower() for w in only.split(",")}
        companies = [
            c for c in companies
            if c["name"].lower() in wanted or c.get("group", "").lower() in wanted
        ]
    return companies


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def collect(companies: list[dict], search: dict, http) -> tuple[dict[str, list[Job]], dict[str, str]]:
    """Fetch every API-backed company in parallel. Returns (jobs by company, errors)."""
    results: dict[str, list[Job]] = {}
    errors: dict[str, str] = {}

    def one(company: dict):
        try:
            return company["name"], FETCHERS[company["source"]](http, company, search), None
        except Exception as e:  # one broken board must not sink the run
            return company["name"], [], f"{type(e).__name__}: {e}"[:300]

    api = [c for c in companies if c["source"] in FETCHERS]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, jobs, err in pool.map(one, api):
            results[name] = jobs
            if err:
                errors[name] = err
    return results, errors


def shortlist(jobs: list[Job], search: dict) -> list[Job]:
    return [
        j for j in jobs
        if filters.keep(
            j,
            levels=search.get("levels", ["principal", "staff"]),
            exclude=search.get("title_exclude"),
            us_only=search.get("us_only", True),
        )
    ]


def anthropic_client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic

    return anthropic.Anthropic(max_retries=4)


def cmd_check(args) -> int:
    cfg = load_config(args.config)
    companies = pick_companies(cfg, args.only)
    with make_client() as http:
        results, errors = collect(companies, cfg["search"], http)
    print(f"{'Company':<22}{'Source':<12}{'Fetched':>8}{'Matched':>9}  Status")
    for c in companies:
        name, source = c["name"], c["source"]
        if source not in FETCHERS:
            print(f"{name:<22}{source:<12}{'-':>8}{'-':>9}  searched by Claude at run time")
            continue
        jobs = results.get(name, [])
        status = "FAILED " + errors[name] if name in errors else ("ok" if jobs else "ok, but 0 jobs")
        print(f"{name:<22}{source:<12}{len(jobs):>8}{len(shortlist(jobs, cfg['search'])):>9}  {status}")
    return 1 if errors else 0


def cmd_run(args) -> int:
    cfg = load_config(args.config)
    search, scoring, discovery = cfg["search"], cfg["scoring"], cfg["discovery"]
    companies = pick_companies(cfg, args.only)
    today = date.today().isoformat()
    claude = anthropic_client()
    store = Store(args.db)

    # 1. Collect from public job-board APIs and filter by title and location.
    with make_client() as http:
        log(f"Fetching {sum(c['source'] in FETCHERS for c in companies)} job boards...")
        results, errors = collect(companies, search, http)
        matched: list[Job] = []
        for name, jobs in results.items():
            hits = shortlist(jobs, search)
            log(f"  {name}: {len(jobs)} postings, {len(hits)} match")
            matched += hits

        # 2. Claude searches the careers sites that have no public API.
        searchable = [c for c in companies if c["source"] == "web_search"]
        if searchable and not args.no_discover:
            if claude is None:
                log("Skipping web-search discovery: ANTHROPIC_API_KEY is not set.")
            else:
                from .discover import discover

                def find(company):
                    try:
                        found = discover(
                            claude, company, search.get("levels", ["principal", "staff"]),
                            model=discovery.get("model", "claude-sonnet-5-5"),
                            max_searches=int(discovery.get("max_searches", 6)),
                        )
                        return company["name"], shortlist(found, search), None
                    except Exception as e:
                        return company["name"], [], f"{type(e).__name__}: {e}"[:300]

                log(f"Searching {len(searchable)} careers sites with Claude...")
                with ThreadPoolExecutor(max_workers=3) as pool:
                    for name, found, err in pool.map(find, searchable):
                        log(f"  {name}: {len(found)} found" + (f" ({err})" if err else ""))
                        matched += found
                        if err:
                            errors[name] = err

        # 3. Remember everything; only postings without a score go further.
        new_count = sum(store.upsert(j, today) for j in matched)
        store.commit()
        todo = [j for j in matched if store.needs_score(j)]
        if args.limit:
            todo = todo[: args.limit]
        log(f"{len(matched)} matching roles, {new_count} new, {len(todo)} to score.")

        # 4. Pull full descriptions where the list call did not include them.
        for job in todo:
            hydrate = HYDRATORS.get(job.source)
            if hydrate:
                try:
                    hydrate(http, job)
                except Exception as e:
                    log(f"  could not load description for {job.title}: {e}")

    # 5. Score against the resume.
    if args.no_score or not todo:
        pass
    elif claude is None:
        log("Skipping scoring: ANTHROPIC_API_KEY is not set.")
    else:
        from .scorer import Scorer, load_resume

        resume_path = args.resume or scoring.get("resume")
        if not resume_path:
            log("Skipping scoring: no resume path (scoring.resume in config or --resume).")
        else:
            scorer = Scorer(
                claude, load_resume(resume_path),
                model=scoring.get("model", "claude-sonnet-5-5"),
                preferences=scoring.get("preferences", ""),
            )

            def score(job):
                try:
                    return job, scorer.score(job), None
                except Exception as e:
                    return job, None, f"{type(e).__name__}: {e}"[:200]

            with ThreadPoolExecutor(max_workers=4) as pool:
                for n, (job, result, err) in enumerate(pool.map(score, todo), 1):
                    if err:
                        log(f"  [{n}/{len(todo)}] failed: {job.title} ({err})")
                        continue
                    final = result.score
                    if not result.us_based or not result.is_software_role:
                        final = min(final, 30)  # off-target; keep it but push it down
                    store.save_score(job, final, result.model_dump())
                    log(f"  [{n}/{len(todo)}] {final:>3}  {job.company}: {job.title}")
            store.commit()

    # 6. Report on what is new today.
    min_score = int(scoring.get("min_score", 65))
    rows = store.rows(since=today)
    text = render(rows, errors, f"New principal and staff roles, {today}", min_score)
    out = Path(args.out) / f"{today}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    store.close()
    log(f"Report written to {out}")
    return 0


def cmd_report(args) -> int:
    cfg = load_config(args.config)
    store = Store(args.db)
    min_score = args.min_score if args.min_score is not None else int(cfg["scoring"].get("min_score", 65))
    title = "All tracked roles" + (f" first seen since {args.since}" if args.since else "")
    print(render(store.rows(since=args.since), {}, title, min_score))
    store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobagent", description=__doc__)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--db", default="data/jobs.db")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="fetch, filter, score and write today's report")
    run.add_argument("--resume", help="path to resume (.md, .txt, .pdf, .docx)")
    run.add_argument("--only", help="comma-separated company names or groups")
    run.add_argument("--out", default="reports")
    run.add_argument("--limit", type=int, help="score at most N postings (cost control)")
    run.add_argument("--no-score", action="store_true")
    run.add_argument("--no-discover", action="store_true", help="skip Claude web-search discovery")
    run.set_defaults(func=cmd_run)

    check = sub.add_parser("check", help="test every job-board source; no API key needed")
    check.add_argument("--only")
    check.set_defaults(func=cmd_check)

    report = sub.add_parser("report", help="print a report from the local database")
    report.add_argument("--since", help="YYYY-MM-DD")
    report.add_argument("--min-score", type=int)
    report.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
