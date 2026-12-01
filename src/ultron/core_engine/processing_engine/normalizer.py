
import re
import hashlib


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_job(job: dict) -> dict:
    job = job.copy()

    for field in ["title", "company", "location", "description"]:
        job[field] = clean_text(job.get(field,""))

    job["company"] = job["company"].lower()

    # Human-readable identifier
    job["slug"] = re.sub(
        r"[^a-z0-9]+",
        "-",
        f"{job['title']}-{job['company']}".lower()
    ).strip("-")

    # Stable unique identifier
    raw_id = (
        f"{job['source']}:"
        f"{job['company']}:"
        f"{job['external_id']}"
    )

    job["id"] = hashlib.sha256(
        raw_id.encode()
    ).hexdigest()

    return job
