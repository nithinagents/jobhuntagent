"""Scores each shortlisted posting against the resume with Claude.

Uses structured outputs (client.messages.parse + a Pydantic model), so the
response is always valid against the Assessment schema.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .models import Job

MAX_DESCRIPTION_CHARS = 9000


class Assessment(BaseModel):
    score: int = Field(description="Overall fit from 0 to 100")
    level: Literal["principal", "staff", "senior_staff", "distinguished", "other"]
    is_software_role: bool = Field(description="False for hardware, research-only, or non-engineering roles")
    work_mode: Literal["remote", "hybrid", "onsite", "unknown"]
    us_based: bool = Field(description="True if the role can be done from the United States")
    strengths: list[str] = Field(description="Up to 3 specific resume matches")
    gaps: list[str] = Field(description="Up to 3 requirements the resume does not show")
    summary: str = Field(description="One sentence verdict")


SYSTEM = """You screen job postings for one candidate. Their resume is below.

Score how well the candidate fits each posting, 0-100:
- 85-100: meets nearly every stated requirement at this level; apply now.
- 70-84: strong match with one or two addressable gaps.
- 50-69: plausible stretch; real gaps in a core requirement.
- below 50: wrong domain, wrong stack, or wrong level.

Rules:
- Judge only from the resume and the posting. Do not assume skills the resume
  does not show, and do not invent requirements the posting does not state.
- Weigh years of experience, primary language/stack, system-design scope and
  domain. A must-have the resume lacks should cost real points.
- Strengths and gaps must be concrete (name the skill or requirement).
- If the posting text is missing or very short, score from the title alone,
  keep the score at or below 60, and say so in the summary.

<resume>
{resume}
</resume>"""

EXTRA = "\n\nCandidate preferences to factor in:\n{preferences}"


def load_resume(path: str | Path) -> str:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Resume not found: {p}")
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        return "\n".join(page.extract_text() or "" for page in PdfReader(str(p)).pages).strip()
    if suffix == ".docx":
        try:
            import docx  # python-docx
        except ImportError as e:
            raise RuntimeError("pip install python-docx to read .docx resumes") from e
        return "\n".join(par.text for par in docx.Document(str(p)).paragraphs).strip()
    return p.read_text(encoding="utf-8").strip()


class Scorer:
    def __init__(self, client, resume: str, model: str, preferences: str = ""):
        self.client = client
        self.model = model
        system = SYSTEM.format(resume=resume)
        if preferences:
            system += EXTRA.format(preferences=preferences)
        # The resume is identical on every call, so mark it cacheable.
        self.system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def score(self, job: Job) -> Assessment:
        posting = (
            f"Company: {job.company}\n"
            f"Title: {job.title}\n"
            f"Location: {job.location or 'not stated'}\n"
            f"Remote flag from the job board: {job.remote}\n\n"
            f"{job.description[:MAX_DESCRIPTION_CHARS] or '(no description available)'}"
        )
        response = self.client.messages.parse(
            model=self.model,
            max_tokens=1024,
            system=self.system,
            messages=[{"role": "user", "content": f"<posting>\n{posting}\n</posting>"}],
            output_format=Assessment,
        )
        result = response.parsed_output
        if result is None:  # refusal or truncation
            raise RuntimeError(f"No structured output (stop_reason={response.stop_reason})")
        result.score = max(0, min(100, result.score))  # range is not enforced by the API
        return result
