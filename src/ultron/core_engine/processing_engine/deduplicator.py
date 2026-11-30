
import hashlib
from urllib.parse import (
    urlsplit,
    urlunsplit,
    parse_qsl,
    urlencode
)


def normalize_url(url: str) -> str:
    if not url:
        return ""

    parts = urlsplit(url)

    params = [
        (key, value)
        for key, value in parse_qsl(parts.query)
        if not key.lower().startswith("utm_")
        and key.lower() not in {"ref", "source"}
    ]

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        urlencode(sorted(params)),
        ""
    ))


def generate_fingerprint(job: dict) -> str:
    data = "|".join([
        job["company"],
        job["title"],
        job["location"],
        job["description"]
    ]).lower()

    return hashlib.sha256(data.encode()).hexdigest()


def deduplicate_jobs(jobs: list[dict]) -> list[dict]:
    seen_ids = set()
    seen_urls = set()
    seen_fingerprints = set()

    unique_jobs = []

    for job in jobs:
        job_id = job["id"]
        url = normalize_url(job.get("apply_url", ""))
        fingerprint = generate_fingerprint(job)

        if job_id in seen_ids:
            continue

        if url and url in seen_urls:
            continue

        if fingerprint in seen_fingerprints:
            continue

        seen_ids.add(job_id)
        seen_fingerprints.add(fingerprint)

        if url:
            seen_urls.add(url)

        unique_jobs.append(job)

    return unique_jobs
