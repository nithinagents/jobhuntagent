"""Offline tests: job boards and Claude are both faked."""

from __future__ import annotations

import json
from types import SimpleNamespace as NS

import httpx
import pytest

from jobagent import cli, filters, sources
from jobagent.discover import discover
from jobagent.models import Job, html_to_text
from jobagent.report import render
from jobagent.scorer import Assessment, Scorer
from jobagent.store import Store

LEVELS = ["principal", "staff"]


# ------------------------------------------------------------------ filters
@pytest.mark.parametrize(
    "title,expected",
    [
        ("Principal Software Engineer", True),
        ("Principal Engineer, Payments Platform", True),
        ("Staff Software Engineer, Backend", True),
        ("Senior Staff Engineer", True),
        ("Principal Member of Technical Staff", True),
        ("Sr. Principal Software Developer", True),
        ("Member of Technical Staff, Software Engineer", False),  # no level
        ("Senior Software Engineer", False),
        ("Principal Product Manager", False),
        ("Principal Hardware Engineer", False),
        ("Staff Accountant", False),
        ("Principal Engineering Manager", False),
        ("Chief of Staff", False),
    ],
)
def test_title_matches(title, expected):
    assert filters.title_matches(title, LEVELS) is expected


@pytest.mark.parametrize(
    "location,expected",
    [
        ("San Francisco, CA | Seattle, WA", True),
        ("Remote - US", True),
        ("Eden Prairie, MN", True),
        ("US, WA, Seattle", True),
        ("Remote", True),
        ("3 Locations", True),
        ("", True),
        ("London, UK", False),
        ("Bengaluru, India", False),
        ("Singapore, Singapore", False),
        ("Toronto, Canada", False),
        ("New York, NY | London, UK", True),
    ],
)
def test_us_location(location, expected):
    assert filters.is_us_location(location) is expected


def test_html_to_text_handles_double_escaped_greenhouse_content():
    raw = "&lt;p&gt;Build &amp;amp; run&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Java&lt;/li&gt;&lt;/ul&gt;"
    assert html_to_text(raw) == "Build & run\nJava"


# ------------------------------------------------------------------ sources
def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_greenhouse():
    def handler(req):
        assert req.url.path == "/v1/boards/anthropic/jobs"
        assert req.url.params["content"] == "true"
        return httpx.Response(200, json={"jobs": [{
            "id": 5456619008, "title": "Staff Software Engineer, Platform ",
            "absolute_url": "https://job-boards.greenhouse.io/anthropic/jobs/5456619008",
            "location": {"name": "San Francisco, CA | Seattle, WA"},
            "first_published": "2026-10-19T11:17:24-04:00",
            "content": "&lt;p&gt;Design systems&lt;/p&gt;",
        }]})

    jobs = sources.fetch_greenhouse(client_for(handler), {"name": "Anthropic", "token": "anthropic"}, {})
    assert len(jobs) == 1
    j = jobs[0]
    assert (j.title, j.posted_at, j.description) == ("Staff Software Engineer, Platform", "2026-10-19", "Design systems")
    assert j.key == "greenhouse:anthropic:5456619008"


def test_ashby_skips_unlisted_and_adds_country():
    def handler(req):
        return httpx.Response(200, json={"jobs": [
            {"id": "a1", "title": "Principal Engineer", "location": "San Francisco",
             "secondaryLocations": [{"location": "New York"}], "isListed": True, "isRemote": True,
             "workplaceType": "Hybrid", "publishedAt": "2026-11-05T02:20:02.702+00:00",
             "address": {"postalAddress": {"addressCountry": "United States"}},
             "jobUrl": "https://jobs.ashbyhq.com/openai/a1", "descriptionPlain": "ABOUT"},
            {"id": "a2", "title": "Hidden", "isListed": False},
        ]})

    jobs = sources.fetch_ashby(client_for(handler), {"name": "OpenAI", "token": "openai"}, {})
    assert [j.job_id for j in jobs] == ["a1"]
    assert jobs[0].location == "San Francisco | New York (United States)"
    assert jobs[0].remote is True


def test_lever():
    def handler(req):
        return httpx.Response(200, json=[{
            "id": "6ed7", "text": "Principal Software Engineer",
            "categories": {"location": "New York, NY", "allLocations": ["New York, NY", "Denver, CO"]},
            "createdAt": 1786469891368, "descriptionPlain": "The Role",
            "lists": [{"text": "What We Require", "content": "<li>10+ years</li>"}],
            "additionalPlain": "Benefits", "workplaceType": "hybrid",
            "hostedUrl": "https://jobs.lever.co/palantir/6ed7",
        }])

    j = sources.fetch_lever(client_for(handler), {"name": "Palantir", "token": "palantir"}, {})[0]
    assert j.location == "New York, NY | Denver, CO"
    assert j.posted_at.startswith("2026-")
    assert "What We Require\n10+ years" in j.description and j.description.endswith("Benefits")


def test_workday_pages_dedupes_and_hydrates():
    calls = []

    def handler(req):
        if req.method == "POST":
            body = json.loads(req.content)
            calls.append((body["searchText"], body["offset"]))
            assert req.url.path == "/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs"
            if body["offset"] == 0:
                posts = [{"title": f"Principal Engineer {i}", "externalPath": f"/job/US-CA/P{i}_JR{i}",
                          "locationsText": "US, CA, Santa Clara", "postedOn": "Posted Today",
                          "bulletFields": [f"JR{i}"]} for i in range(20)]
                return httpx.Response(200, json={"total": 21, "jobPostings": posts})
            return httpx.Response(200, json={"total": 0, "jobPostings": [
                {"title": "Principal Engineer 20", "externalPath": "/job/US-CA/P20_JR20",
                 "locationsText": "2 Locations", "bulletFields": ["JR20"]}]})
        assert req.url.path == "/wday/cxs/nvidia/NVIDIAExternalCareerSite/job/US-CA/P20_JR20"
        return httpx.Response(200, json={"jobPostingInfo": {
            "jobDescription": "<p>Lead design</p>", "location": "US, CA, Santa Clara",
            "additionalLocations": ["US, TX, Austin"], "remoteType": "Hybrid", "startDate": "2026-12-01"}})

    http = client_for(handler)
    company = {"name": "NVIDIA", "url": "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite"}
    jobs = sources.fetch_workday(http, company, {"queries": ["principal", "staff"]})
    assert len(jobs) == 21  # second query returns the same postings
    assert calls == [("principal", 0), ("principal", 20), ("staff", 0), ("staff", 20)]
    last = next(j for j in jobs if j.job_id == "JR20")
    assert last.url == "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/US-CA/P20_JR20"
    sources.hydrate_workday(http, last)
    assert last.description == "Lead design"
    assert last.location == "US, CA, Santa Clara | US, TX, Austin"
    assert last.remote is False and last.posted_at == "2026-12-01"


def test_amazon():
    def handler(req):
        assert req.url.params["country"] == "USA"
        return httpx.Response(200, json={"hits": 1, "jobs": [{
            "id": "2306cfcf", "id_icims": "10583518", "title": "Principal Software Engineer",
            "normalized_location": "Seattle, Washington, USA", "posted_date": "October 19, 2026",
            "job_path": "/en/jobs/10583518/principal-software-engineer",
            "description": "We are seeking", "basic_qualifications": "12+ years<br/>Java",
            "company_name": "Amazon Web Services, Inc."}]})

    j = sources.fetch_amazon(client_for(handler), {"name": "Amazon"}, {"queries": ["principal"]})[0]
    assert j.url == "https://www.amazon.jobs/en/jobs/10583518/principal-software-engineer"
    assert j.posted_at == "2026-10-19"
    assert j.description == "We are seeking\n\n12+ years\nJava"


def test_collect_isolates_a_failing_board():
    def handler(req):
        if "broken" in req.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json={"jobs": []})

    companies = [
        {"name": "Good", "source": "greenhouse", "token": "good"},
        {"name": "Bad", "source": "greenhouse", "token": "broken"},
        {"name": "Searched", "source": "web_search", "domains": ["x.com"]},
    ]
    results, errors = cli.collect(companies, {}, client_for(handler))
    assert results == {"Good": [], "Bad": []}
    assert list(errors) == ["Bad"] and "404" in errors["Bad"]


# -------------------------------------------------------------------- store
def make_job(**kw):
    base = dict(source="greenhouse", company="Acme", job_id="1", title="Principal Engineer",
                location="Remote - US", url="https://x/1")
    return Job(**{**base, **kw})


def test_store_dedupes_and_tracks_scores(tmp_path):
    store = Store(tmp_path / "jobs.db")
    job = make_job()
    assert store.upsert(job, "2026-12-10") is True
    assert store.upsert(job, "2026-12-11") is False
    assert store.needs_score(job)
    store.save_score(job, 88, {"summary": "Great"})
    assert not store.needs_score(job)
    store.upsert(make_job(job_id="2", title="Staff Engineer"), "2026-12-11")
    assert [r["job_id"] for r in store.rows()] == ["1", "2"]  # scored first
    assert [r["job_id"] for r in store.rows(since="2026-12-11")] == ["2"]
    row = store.rows()[0]
    assert (row["first_seen"], row["last_seen"], row["assessment"]) == ("2026-12-10", "2026-12-11", {"summary": "Great"})


# ------------------------------------------------------------------- scorer
class FakeMessages:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def parse(self, **kw):
        self.calls.append(kw)
        return self.replies.pop(0)

    def create(self, **kw):
        # messages is mutated by the caller afterwards, so snapshot it
        self.calls.append({**kw, "messages": list(kw["messages"])})
        return self.replies.pop(0)


def test_scorer_sends_resume_and_clamps_score():
    assessment = Assessment(score=140, level="principal", is_software_role=True, work_mode="remote",
                            us_based=True, strengths=["Java"], gaps=[], summary="ok")
    fake = NS(messages=FakeMessages([NS(parsed_output=assessment, stop_reason="end_turn")]))
    scorer = Scorer(fake, resume="15 years Java", model="claude-sonnet-5-5", preferences="Remote")
    result = scorer.score(make_job(description="x" * 20000))
    assert result.score == 100
    call = fake.messages.calls[0]
    assert call["output_format"] is Assessment and call["model"] == "claude-sonnet-5-5"
    assert "15 years Java" in call["system"][0]["text"] and "Remote" in call["system"][0]["text"]
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert len(call["messages"][0]["content"]) < 9500  # description is truncated


def test_scorer_raises_on_refusal():
    fake = NS(messages=FakeMessages([NS(parsed_output=None, stop_reason="refusal")]))
    with pytest.raises(RuntimeError, match="refusal"):
        Scorer(fake, "r", "m").score(make_job())


# ---------------------------------------------------------------- discovery
def test_discover_loop_verifies_urls_and_handles_pause():
    good = "https://www.google.com/about/careers/applications/jobs/results/123-principal-engineer"
    search_result = NS(type="web_search_tool_result", content=[NS(url=good + "/", title="t")])

    def record(id_, url, title="Principal Software Engineer"):
        return NS(type="tool_use", id=id_, name="record_job",
                  input={"title": title, "location": "Sunnyvale, CA", "url": url, "summary": "Lead."})

    replies = [
        NS(stop_reason="pause_turn", content=[NS(type="server_tool_use", id="s1", name="web_search")]),
        NS(stop_reason="tool_use", content=[
            search_result,
            record("t1", good),
            record("t2", "https://google.com/about/careers/applications/jobs/results/999-made-up"),
            record("t3", "https://evil.example.com/jobs/1"),
        ]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="2 recorded")]),
    ]
    fake = NS(messages=FakeMessages(replies))
    jobs = discover(fake, {"name": "Google", "domains": ["google.com"]}, LEVELS, model="m", max_searches=3)

    assert [(j.verified, j.url.rsplit("/", 1)[-1]) for j in jobs] == [
        (True, "123-principal-engineer"), (False, "999-made-up")]
    first, second, third = fake.messages.calls
    assert first["tools"][0] == {"type": "web_search_20250305", "name": "web_search",
                                 "max_uses": 3, "allowed_domains": ["google.com"]}
    assert len(second["messages"]) == 2  # paused turn sent back with no new user message
    results = third["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2", "t3"]
    assert results[2]["content"].startswith("Rejected")


# ------------------------------------------------------------------- report
def test_report_groups_and_flags():
    rows = [
        {"score": 90, "title": "Principal Engineer", "url": "https://x/1", "company": "Acme", "verified": 0,
         "location": "Remote - US", "posted_at": "2026-12-01", "remote": 1,
         "assessment": {"summary": "Strong.", "strengths": ["Java"], "gaps": ["Go"], "work_mode": "remote"}},
        {"score": 40, "title": "Staff | Eng", "url": "https://x/2", "company": "Beta", "verified": 1,
         "location": "NYC", "posted_at": "", "remote": None, "assessment": {}},
        {"score": None, "title": "Staff Engineer", "url": "https://x/3", "company": "Gamma", "verified": 1,
         "location": "", "posted_at": "", "remote": None, "assessment": {}},
    ]
    text = render(rows, {"Bad": "HTTPStatusError: 404"}, "Title", 65)
    assert "**1** roles at or above 65 · 1 below · 1 not scored" in text
    assert "### 90 — [Principal Engineer](https://x/1) · Acme ⚠️ unverified link" in text
    assert "- ✅ Java" in text and "- ❌ Go" in text
    assert "| 40 | [Staff / Eng](https://x/2) | Beta | NYC |" in text
    assert "- **Bad**: HTTPStatusError: 404" in text


# --------------------------------------------------------------- end to end
def test_run_end_to_end_without_api_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def handler(req):
        return httpx.Response(200, json={"jobs": [
            {"id": 1, "title": "Principal Software Engineer", "location": {"name": "Remote - US"},
             "absolute_url": "https://x/1", "content": ""},
            {"id": 2, "title": "Principal Software Engineer", "location": {"name": "London, UK"},
             "absolute_url": "https://x/2", "content": ""},
            {"id": 3, "title": "Recruiter", "location": {"name": "Remote - US"},
             "absolute_url": "https://x/3", "content": ""},
        ]})

    monkeypatch.setattr(cli, "make_client", lambda: client_for(handler))
    config = tmp_path / "config.yaml"
    config.write_text(
        "search: {levels: [principal, staff]}\n"
        "companies:\n"
        "  - {name: Acme, source: greenhouse, token: acme}\n"
        "  - {name: Google, source: web_search, domains: [google.com]}\n"
    )
    args = ["--config", str(config), "--db", str(tmp_path / "jobs.db"), "run", "--out", str(tmp_path / "out")]
    assert cli.main(args) == 0
    report = next((tmp_path / "out").glob("*.md")).read_text()
    assert "[Principal Software Engineer](https://x/1)" in report
    assert "https://x/2" not in report and "https://x/3" not in report
    assert "1 not scored" in report

    # A second run finds nothing new, so the same posting is not duplicated.
    assert cli.main(args) == 0
    assert len(Store(tmp_path / "jobs.db").rows()) == 1
