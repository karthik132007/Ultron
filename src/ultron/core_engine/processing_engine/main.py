
from .normalizer import normalize_job
from .deduplicator import deduplicate_jobs


def process_jobs(jobs: list[dict]) -> list[dict]:
    normalized = [
        normalize_job(job)
        for job in jobs
    ]

    unique_jobs = deduplicate_jobs(normalized)

    print("[Processing Engine]")
    print(f"Received: {len(jobs)}")
    print(f"Normalized: {len(normalized)}")
    print(f"Duplicates removed: {len(jobs) - len(unique_jobs)}")
    print(f"Unique listings: {len(unique_jobs)}")

    return unique_jobs

if __name__ == "__main__":
    import json

    with open("temp.txt", encoding="utf-8") as f:
        jobs = json.load(f)

    processed = process_jobs(jobs)

    with open("processed.txt", "w", encoding="utf-8") as f:
        json.dump(
            processed,
            f,
            indent=2,
            ensure_ascii=False
        )