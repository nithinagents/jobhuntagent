"""My own collectors (session 2). Reference answer: jobagent/sources.py"""

import httpx
from datetime import datetime, timezone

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


def fetch_lever(client: httpx.Client, company: dict, search: dict) -> list[Job]:
    url = f"https://api.lever.co/v0/postings/{company['token']}"
    # TODO 1: GET url with params {"mode": "json"}, raise_for_status, .json()
    #         Note: Lever returns a list, not a dict with "jobs".
    resp = client.get(url)
    resp.raise_for_status()
    data = resp.json()
    # Real Lever response (Palantir), trimmed. The top level is a LIST of these:
    # [
    #   {
    #     "id": "10dfc8bc-99ad-4ca2-ab76-853cb90a92c2",
    #     "text": "Backend Software Engineer - Application Development",
    #     "hostedUrl": "https://jobs.lever.co/palantir/10dfc8bc-99ad-4ca2-ab76-853cb90a92c2",
    #     "createdAt": 1710188707256,          # epoch millis
    #     "workplaceType": "hybrid",           # "remote" | "hybrid" | "onsite" | missing
    #     "categories": {
    #       "commitment": "Full-time",
    #       "location": "London, United Kingdom",
    #       "team": "Dev",
    #       "allLocations": ["London, United Kingdom"]
    #     },
    #     "descriptionPlain": "A World-Changing Company\n \nPalantir builds ..."
    #   },
    #   ...
    # ]
    jobs = []
    # TODO 2: loop over the postings. For each one:
    #   - location: join categories.allLocations with " | "   (same idea as Ashby)
    #   - posted_at: createdAt (epoch millis) -> "YYYY-MM-DD"   (Python concept: datetime)
    #   - title is in "text", url is in "hostedUrl"
    #   - description: descriptionPlain for now
    #   - remote: True if workplaceType == "remote", else None
    for j in data:
        places = []
        categories = j.get("categories")
        if categories:
            places = categories.get("allLocations") or []
            if len(places)==0:
                places = [(categories.get("location")or "")]
        location = " | ".join(p for p in places if p)
        posted_at = ""
        if j.get("createdAt"):
            posted_at = datetime.fromtimestamp(j.get("createdAt")/1000, tz=timezone.utc).date().isoformat()
        remote = (j.get("workplaceType") or "").lower() == "remote"
        jobs.append(
            Job(
                source = "lever",
                company=company["name"],
                job_id=str(j["id"]),
                title=j["text"].strip(),
                location = location,  
                url=j["hostedUrl"],
                posted_at=posted_at,
                description=j.get("descriptionPlain") or "",
                remote= remote,
            )
        )
    return jobs
