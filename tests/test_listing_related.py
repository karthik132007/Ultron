from datetime import datetime

import pytest

from ultron.agent.tools import listing_related


def test_get_job_listings_reads_cached_database_rows(monkeypatch):
    rows = [
        {
            "id": 7,
            "title": "Software Engineer",
            "job_source": "lever",
            "created_at": datetime(2026, 12, 11),
        }
    ]
    calls = []

    def fake_get_jobs(**kwargs):
        calls.append(kwargs)
        return rows

    monkeypatch.setattr(listing_related, "get_jobs", fake_get_jobs)

    result = listing_related.get_job_listings.invoke(
        {
            "sources": ["lever", "greenhouse"],
            "status": "discovered",
            "limit": 25,
            "offset": 50,
        }
    )

    assert result == [
        {
            "id": 7,
            "title": "Software Engineer",
            "job_source": "lever",
            "created_at": "2026-12-11T00:00:00",
        }
    ]
    assert calls == [
        {
            "status": "discovered",
            "job_source": "lever,greenhouse",
            "limit": 25,
            "offset": 50,
            "sort_by": "created_at",
            "sort_order": "desc",
        }
    ]


def test_get_greenhouse_listings_reads_only_cached_greenhouse_rows(monkeypatch):
    calls = []
    monkeypatch.setattr(
        listing_related,
        "get_jobs",
        lambda **kwargs: calls.append(kwargs) or [],
    )

    assert listing_related.get_greenhouse_listings.invoke(
        {"limit": 10, "offset": 20}
    ) == []
    assert calls[0]["job_source"] == "greenhouse"
    assert calls[0]["limit"] == 10
    assert calls[0]["offset"] == 20


@pytest.mark.parametrize(
    ("limit", "offset"),
    [(0, 0), (101, 0), (10, -1)],
)
def test_cached_listing_pagination_is_bounded(limit, offset):
    with pytest.raises(ValueError):
        listing_related.get_job_listings.invoke(
            {"limit": limit, "offset": offset}
        )
