"""My own collectors (session 2). Reference answer: jobagent/sources.py"""

import httpx

from jobagent.models import Job


def fetch_ashby(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{company['token']}"
    resp = client.get(url)
    resp.raise_for_status()
    data = resp.json()
    jobs = []
    for j in data.get("jobs", []):
        # TODO 1: skip if j.get("isListed") is False
        if j.get("isListed") is False:
            continue
        # TODO 2: places = [main location] + each secondaryLocations[i]["location"]
#         """{
#   "location": "San Francisco",
#   "secondaryLocations": [...],
#   "address": {                                  # top level of the job, not inside secondaries
#     "postalAddress": {
#       "addressLocality": "San Francisco",
#       "addressRegion": "California",
#       "addressCountry": "United States"         # <- this
#     }
#   }
# }"""
        places = [j.get("location") or ""] + [
            loc["location"] for loc in j.get("secondaryLocations") or []
        ]
        # TODO 3: location = " | ".join(places)
        location = " | ".join(p for p in places if p)
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        if country and country not in location:
            location= f"{location} ({country})"
        jobs.append(
            Job(
                source="ashby",
                company=company["name"],
                job_id=str(j["id"]),
                title=j["title"].strip(),
                location = location,  # TODO 3
                url=j["jobUrl"],
                posted_at=j["publishedAt"][:10],
                description=j.get("descriptionPlain") or "",
                remote=j.get("isRemote"),
            )
        )
    return jobs
