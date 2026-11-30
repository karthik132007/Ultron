import httpx
from html import unescape
from bs4 import BeautifulSoup
BASE_URL = "https://boards-api.greenhouse.io/v1/boards"

def scrape_desc(job: dict):
    data = BeautifulSoup(
                unescape(job.get("content") or ""),
                "html.parser"
            ).get_text(separator=" ", strip=True)
    return data

async def fetch_jobs(company: str):
    url = f"{BASE_URL}/{company}/jobs"
    
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            url,
            params={"content":"true"}
        )
        response.raise_for_status()
        
    jobs = response.json()["jobs"]
    
    return [
        {
            "external_id": str(job["id"]),
            "company": company,
            "title": job["title"],
            "location": (job.get("location") or {}).get("name") or "",            "description": scrape_desc(job),
            "apply_url": job["absolute_url"],
            "updated_at": job["updated_at"],
            "source": "greenhouse"
        }
        for job in jobs
    ]
   