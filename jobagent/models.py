from __future__ import annotations

import html
import re
from dataclasses import dataclass, field


@dataclass
class Job:
    """One job posting, normalized across every source."""

    source: str  # greenhouse | ashby | lever | workday | amazon | web_search
    company: str
    job_id: str
    title: str
    location: str
    url: str
    posted_at: str = ""
    description: str = ""
    remote: bool | None = None
    # False when a posting came from web-search discovery and its URL was not
    # seen in an actual search result (so it may be stale or wrong).
    verified: bool = True
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.company.lower()}:{self.job_id}"


_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</(p|div|li|h[1-6]|ul|ol|tr)>|<br\s*/?>", re.I)
_SPACES = re.compile(r"[ \t\r\f\v]+")
_NEWLINES = re.compile(r"\n\s*\n+")


def html_to_text(raw: str | None) -> str:
    """Small HTML-to-text converter; good enough for job descriptions."""
    if not raw:
        return ""
    text = html.unescape(raw)  # Greenhouse double-escapes its content
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    text = _SPACES.sub(" ", text)
    text = _NEWLINES.sub("\n\n", text)
    return text.strip()
