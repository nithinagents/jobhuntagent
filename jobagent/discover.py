"""Agentic discovery for companies with no public job-board API.

Google, Microsoft, Apple, Meta and many enterprises run custom career sites.
For those, Claude gets two tools and decides how to use them:

  web_search  (server tool, run by Anthropic) restricted to the company's
              careers domains
  record_job  (client tool, run here) called once per posting it finds

The loop ends when Claude stops calling tools. Every recorded URL is checked
against the URLs that actually came back in search results; anything else is
kept but marked unverified, so a hallucinated link can't pass as a real one.
"""

from __future__ import annotations

import hashlib
from urllib.parse import urlparse

from .models import Job

MAX_TURNS = 12

RECORD_JOB = {
    "name": "record_job",
    "description": (
        "Record one currently open job posting you found. Call once per posting. "
        "Only record postings whose own page appeared in your search results."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Exact job title from the posting"},
            "location": {"type": "string", "description": "Location text, or empty if unknown"},
            "url": {"type": "string", "description": "Direct URL of the posting page"},
            "summary": {"type": "string", "description": "2-4 sentences on the role and key requirements"},
        },
        "required": ["title", "location", "url", "summary"],
        "additionalProperties": False,
    },
}

PROMPT = """Find currently open {levels} software engineering job postings at {company} \
that are based in the United States or US-remote.

Search the company's careers site. Try a few different queries (for example \
"{company} principal software engineer", "{company} staff software engineer", \
and variants with "backend" or "distributed systems").

For each individual posting page you find, call record_job. Skip search-results \
pages, category pages, closed postings, and non-engineering roles. Do not guess \
URLs: record only pages that appeared in your search results. When you have no \
more to add, reply with a one-line count."""


def _norm(url: str) -> str:
    u = urlparse(url.strip())
    return f"{u.netloc.lower().removeprefix('www.')}{u.path.rstrip('/')}"


def _domain_ok(url: str, domains: list[str]) -> bool:
    host = urlparse(url).netloc.lower()
    return any(host == d or host.endswith("." + d) for d in domains)


def discover(client, company: dict, levels: list[str], model: str, max_searches: int = 6) -> list[Job]:
    domains = [d.lower() for d in company["domains"]]
    tools = [
        {
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": max_searches,
            "allowed_domains": domains,
        },
        RECORD_JOB,
    ]
    messages = [
        {
            "role": "user",
            "content": PROMPT.format(company=company["name"], levels=" and ".join(levels)),
        }
    ]
    seen_urls: set[str] = set()
    recorded: dict[str, Job] = {}

    for _ in range(MAX_TURNS):
        response = client.messages.create(
            model=model, max_tokens=4096, tools=tools, messages=messages
        )
        tool_results = []
        for block in response.content:
            if block.type == "web_search_tool_result" and isinstance(block.content, list):
                seen_urls.update(_norm(r.url) for r in block.content)
            elif block.type == "tool_use" and block.name == "record_job":
                args = block.input
                url = str(args.get("url", "")).strip()
                if not url.startswith("http") or not _domain_ok(url, domains):
                    msg = "Rejected: URL is not on the company's careers domain."
                else:
                    verified = _norm(url) in seen_urls
                    recorded[_norm(url)] = Job(
                        source="web_search",
                        company=company["name"],
                        job_id=hashlib.sha1(_norm(url).encode()).hexdigest()[:12],
                        title=str(args.get("title", "")).strip(),
                        location=str(args.get("location", "")).strip(),
                        url=url,
                        description=str(args.get("summary", "")).strip(),
                        verified=verified,
                    )
                    msg = "Recorded." if verified else "Recorded, but this URL was not in your search results."
                tool_results.append({"type": "tool_result", "tool_use_id": block.id, "content": msg})

        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "tool_use" and tool_results:
            messages.append({"role": "user", "content": tool_results})
        elif response.stop_reason == "pause_turn":
            continue  # long server-tool turn: send it back unchanged to resume
        else:
            break
    return list(recorded.values())
