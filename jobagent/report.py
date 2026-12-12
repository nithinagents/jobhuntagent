from __future__ import annotations

from datetime import date


def _mode(row: dict) -> str:
    a = row["assessment"]
    if a.get("work_mode") and a["work_mode"] != "unknown":
        return a["work_mode"]
    return "remote" if row.get("remote") else ""


def render(rows: list[dict], errors: dict[str, str], title: str, min_score: int) -> str:
    scored = [r for r in rows if r["score"] is not None and r["score"] >= min_score]
    below = [r for r in rows if r["score"] is not None and r["score"] < min_score]
    unscored = [r for r in rows if r["score"] is None]

    out = [f"# {title}", "", f"_Generated {date.today().isoformat()}_", ""]
    out.append(
        f"**{len(scored)}** roles at or above {min_score} · {len(below)} below · "
        f"{len(unscored)} not scored"
    )
    out.append("")

    if scored:
        out += ["## Best matches", ""]
        for r in scored:
            a = r["assessment"]
            flag = "" if r["verified"] else " ⚠️ unverified link"
            meta = " · ".join(x for x in [r["location"], _mode(r), r["posted_at"]] if x)
            out.append(f"### {r['score']} — [{r['title']}]({r['url']}) · {r['company']}{flag}")
            out.append(meta)
            out.append("")
            if a.get("summary"):
                out.append(a["summary"])
            for s in a.get("strengths", [])[:3]:
                out.append(f"- ✅ {s}")
            for g in a.get("gaps", [])[:3]:
                out.append(f"- ❌ {g}")
            out.append("")

    for heading, group in (("Lower scores", below), ("Not scored", unscored)):
        if not group:
            continue
        out += [f"## {heading}", "", "| Score | Role | Company | Location |", "|---|---|---|---|"]
        for r in group:
            score = "" if r["score"] is None else r["score"]
            role = r["title"].replace("|", "/")
            loc = (r["location"] or "").replace("|", "/")
            out.append(f"| {score} | [{role}]({r['url']}) | {r['company']} | {loc} |")
        out.append("")

    if errors:
        out += ["## Sources that failed", ""]
        out += [f"- **{name}**: {err}" for name, err in sorted(errors.items())]
        out.append("")
    return "\n".join(out)
