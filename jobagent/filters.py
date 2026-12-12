"""Cheap, deterministic filters that run before any LLM call."""

from __future__ import annotations

import re

from .models import Job

# "Staff" only counts as a level when it is not part of "Technical Staff"
# ("Member of Technical Staff" is a generic title at many AI labs).
_LEVELS = {
    "principal": r"\bprincipal\b",
    "staff": r"(?<!technical )\bstaff\b",
    "distinguished": r"\bdistinguished\b",
}
_ROLE = re.compile(
    r"\b(software|engineer|engineering|developer|sde|swe|architect|"
    r"member of technical staff|mts|pmts)\b",
    re.I,
)

DEFAULT_EXCLUDE = [
    "hardware", "mechanical", "electrical", "silicon", "asic", "rf ", "optical",
    "product manager", "program manager", "project manager", "designer",
    "recruiter", "sales", "solutions consultant", "account", "marketing",
    "data scientist", "research scientist", "analyst", "counsel", "writer",
    "manager,", "engineering manager", "director", "intern",
]


def title_matches(title: str, levels: list[str], exclude: list[str] | None = None) -> bool:
    t = title.lower()
    if not any(re.search(_LEVELS[lv], t) for lv in levels if lv in _LEVELS):
        return False
    if not _ROLE.search(t):
        return False
    return not any(x in t for x in (DEFAULT_EXCLUDE if exclude is None else exclude))


_US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO "
    "MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
_US_STATE_RE = re.compile(r"(?:,\s*|\b)(" + "|".join(_US_STATES) + r")\b")
_US_WORDS = re.compile(
    r"\b(united states|usa|u\.s\.|us[- ]remote|remote[- ,]+us|americas|"
    r"san francisco|new york|seattle|austin|chicago|boston|bay area|"
    r"mountain view|sunnyvale|san jose|los angeles|denver|atlanta|dallas|"
    r"minneapolis|eden prairie|mclean|plano|redmond|bellevue|santa clara|"
    r"california|texas|washington|virginia|minnesota|illinois|massachusetts)\b",
    re.I,
)
_NON_US = re.compile(
    r"\b(canada|toronto|vancouver|montreal|mexico|brazil|s[aã]o paulo|"
    r"united kingdom|uk|london|ireland|dublin|germany|berlin|munich|france|paris|"
    r"netherlands|amsterdam|spain|madrid|barcelona|italy|poland|warsaw|krak[oó]w|"
    r"sweden|stockholm|switzerland|zurich|israel|tel aviv|india|bengaluru|"
    r"bangalore|hyderabad|pune|chennai|gurgaon|gurugram|noida|mumbai|delhi|"
    r"singapore|japan|tokyo|korea|seoul|china|beijing|shanghai|shenzhen|"
    r"hong kong|taiwan|taipei|australia|sydney|melbourne|new zealand|"
    r"philippines|manila|vietnam|uae|dubai|costa rica|argentina|colombia|"
    r"romania|bucharest|czech|prague|portugal|lisbon|emea|apac|latam)\b",
    re.I,
)


def is_us_location(location: str) -> bool:
    """True if a role can plausibly be done from the US.

    Ambiguous values ("Remote", "3 Locations", empty) are kept: a false
    positive costs one scoring call, a false negative hides a job.
    """
    loc = (location or "").strip()
    if not loc:
        return True
    if _US_WORDS.search(loc) or _US_STATE_RE.search(loc):
        return True
    return not _NON_US.search(loc)


def keep(job: Job, levels: list[str], exclude: list[str] | None, us_only: bool) -> bool:
    if not title_matches(job.title, levels, exclude):
        return False
    return is_us_location(job.location) if us_only else True
