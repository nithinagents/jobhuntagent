"""Collectors for public job-board APIs.

Each fetcher takes (http client, company config, search settings) and returns
normalized Job objects. Nothing here needs an API key.

    greenhouse  GET  boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
    ashby       GET  api.ashbyhq.com/posting-api/job-board/{token}
    lever       GET  api.lever.co/v0/postings/{token}?mode=json
    workday     POST {host}/wday/cxs/{tenant}/{site}/jobs      (search + paging)
    amazon      GET  www.amazon.jobs/en/search.json            (search + paging)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urlparse

import httpx

from .models import Job, html_to_text

USER_AGENT = "principal-job-agent/0.1 (personal job search)"
Fetcher = Callable[[httpx.Client, dict, dict], list[Job]]


def make_client() -> httpx.Client:
    return httpx.Client(
        timeout=45,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )


def _json(resp: httpx.Response):
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------- Greenhouse
def fetch_greenhouse(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    token = company["token"]
    data = _json(
        client.get(
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
            params={"content": "true"},
        )
    )
    jobs = []
    for j in data.get("jobs", []):
        location = (j.get("location") or {}).get("name", "")
        jobs.append(
            Job(
                source="greenhouse",
                company=company["name"],
                job_id=str(j["id"]),
                title=j.get("title", "").strip(),
                location=location,
                url=j.get("absolute_url", ""),
                posted_at=(j.get("first_published") or j.get("updated_at") or "")[:10],
                description=html_to_text(j.get("content")),
                remote="remote" in location.lower() or None,
            )
        )
    return jobs


# --------------------------------------------------------------------- Ashby
def fetch_ashby(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    token = company["token"]  # case-sensitive
    data = _json(
        client.get(
            f"https://api.ashbyhq.com/posting-api/job-board/{token}",
            params={"includeCompensation": "true"},
        )
    )
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        places = [j.get("location") or ""]
        places += [s.get("location", "") for s in j.get("secondaryLocations") or []]
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        location = " | ".join(p for p in places if p)
        if country and country not in location:
            location = f"{location} ({country})" if location else country
        jobs.append(
            Job(
                source="ashby",
                company=company["name"],
                job_id=str(j["id"]),
                title=j.get("title", "").strip(),
                location=location,
                url=j.get("jobUrl", ""),
                posted_at=(j.get("publishedAt") or "")[:10],
                description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                remote=j.get("isRemote"),
                extra={"workplace": j.get("workplaceType")},
            )
        )
    return jobs


# --------------------------------------------------------------------- Lever
def fetch_lever(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    token = company["token"]
    data = _json(client.get(f"https://api.lever.co/v0/postings/{token}", params={"mode": "json"}))
    jobs = []
    for j in data:
        cats = j.get("categories") or {}
        locations = cats.get("allLocations") or [cats.get("location") or ""]
        parts = [j.get("descriptionPlain") or ""]
        for lst in j.get("lists") or []:
            parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        parts.append(j.get("additionalPlain") or "")
        created = j.get("createdAt")
        posted = (
            datetime.fromtimestamp(created / 1000, tz=timezone.utc).date().isoformat()
            if isinstance(created, (int, float))
            else ""
        )
        jobs.append(
            Job(
                source="lever",
                company=company["name"],
                job_id=str(j["id"]),
                title=(j.get("text") or "").strip(),
                location=" | ".join(l for l in locations if l),
                url=j.get("hostedUrl", ""),
                posted_at=posted,
                description="\n\n".join(p for p in parts if p).strip(),
                remote=(j.get("workplaceType") == "remote") or None,
                extra={"workplace": j.get("workplaceType")},
            )
        )
    return jobs


# ------------------------------------------------------------------- Workday
def _workday_parts(company: dict) -> tuple[str, str, str]:
    """careers URL -> (origin, tenant, site).

    e.g. https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite
    """
    u = urlparse(company["url"])
    tenant = u.netloc.split(".")[0]
    segments = [s for s in u.path.split("/") if s and not _is_locale(s)]
    if not segments:
        raise ValueError(f"Workday URL needs a site path: {company['url']}")
    return f"{u.scheme}://{u.netloc}", tenant, segments[0]


def _is_locale(segment: str) -> bool:
    return len(segment) == 5 and segment[2] == "-" and segment[:2].isalpha()


def fetch_workday(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    origin, tenant, site = _workday_parts(company)
    endpoint = f"{origin}/wday/cxs/{tenant}/{site}/jobs"
    max_pages = int(search.get("max_pages", 10))
    seen: dict[str, Job] = {}
    for query in search.get("queries") or ["principal software engineer"]:
        total = None
        for page in range(max_pages):
            body = {"appliedFacets": {}, "limit": 20, "offset": page * 20, "searchText": query}
            data = _json(client.post(endpoint, json=body))
            # Workday only reports `total` reliably on the first page.
            if total is None:
                total = data.get("total") or 0
            postings = data.get("jobPostings") or []
            for p in postings:
                path = p.get("externalPath")
                if not path or not p.get("title"):
                    continue
                job_id = (p.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0]
                seen.setdefault(
                    path,
                    Job(
                        source="workday",
                        company=company["name"],
                        job_id=str(job_id),
                        title=p["title"].strip(),
                        location=p.get("locationsText") or "",
                        url=f"{origin}/en-US/{site}{path}",
                        posted_at=p.get("postedOn") or "",
                        extra={"detail": f"{origin}/wday/cxs/{tenant}/{site}{path}"},
                    ),
                )
            if len(postings) < 20 or (page + 1) * 20 >= total:
                break
    return list(seen.values())


def hydrate_workday(client: httpx.Client, job: Job) -> None:
    """The Workday list call has no description; fetch it for shortlisted jobs."""
    detail = job.extra.get("detail")
    if not detail or job.description:
        return
    info = _json(client.get(detail)).get("jobPostingInfo") or {}
    job.description = html_to_text(info.get("jobDescription"))
    extra_locations = info.get("additionalLocations") or []
    if info.get("location"):
        job.location = " | ".join([info["location"], *extra_locations])
    if info.get("remoteType"):
        job.remote = "remote" in info["remoteType"].lower()
    if info.get("startDate"):
        job.posted_at = info["startDate"]


# -------------------------------------------------------------------- Amazon
def fetch_amazon(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    max_pages = int(search.get("max_pages", 10))
    seen: dict[str, Job] = {}
    for query in search.get("queries") or ["principal software engineer"]:
        for page in range(max_pages):
            params = {
                "base_query": query,
                "result_limit": 100,
                "offset": page * 100,
                "sort": "recent",
            }
            if search.get("us_only", True):
                params["country"] = "USA"
            data = _json(client.get("https://www.amazon.jobs/en/search.json", params=params))
            rows = data.get("jobs") or []
            for j in rows:
                job_id = str(j.get("id_icims") or j.get("id"))
                description = "\n\n".join(
                    html_to_text(j.get(k))
                    for k in ("description", "basic_qualifications", "preferred_qualifications")
                    if j.get(k)
                )
                posted = j.get("posted_date") or ""
                try:
                    posted = datetime.strptime(posted, "%B %d, %Y").date().isoformat()
                except ValueError:
                    pass
                seen.setdefault(
                    job_id,
                    Job(
                        source="amazon",
                        company=company["name"],
                        job_id=job_id,
                        title=(j.get("title") or "").strip(),
                        location=j.get("normalized_location") or j.get("location") or "",
                        url="https://www.amazon.jobs" + (j.get("job_path") or ""),
                        posted_at=posted,
                        description=description,
                        extra={"team": j.get("company_name")},
                    ),
                )
            if len(rows) < 100 or (page + 1) * 100 >= (data.get("hits") or 0):
                break
    return list(seen.values())


FETCHERS: dict[str, Fetcher] = {
    "greenhouse": fetch_greenhouse,
    "ashby": fetch_ashby,
    "lever": fetch_lever,
    "workday": fetch_workday,
    "amazon": fetch_amazon,
}
HYDRATORS = {"workday": hydrate_workday}
