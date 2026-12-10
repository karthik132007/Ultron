import asyncio
from html import unescape
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": BROWSER_USER_AGENT,
}
PAGE_LIMIT = 20
RATE_LIMIT_RETRIES = 2
RATE_LIMIT_BASE_DELAY = 1.5
PAGE_DELAY_SECONDS = 0.15


def _build_headers(
    url: str,
    *,
    referer: str | None = None,
    include_content_type: bool = False,
) -> dict[str, str]:
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    headers = {
        "Accept": "application/json",
        "User-Agent": BROWSER_USER_AGENT,
    }
    if include_content_type:
        headers["Content-Type"] = "application/json"
    if origin:
        headers["Origin"] = origin
    if referer:
        headers["Referer"] = referer
    elif origin:
        headers["Referer"] = origin
    return headers


async def _request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict | None = None,
    retries: int = RATE_LIMIT_RETRIES,
) -> httpx.Response:
    for attempt in range(retries + 1):
        if method == "POST":
            response = await client.post(url, json=json_body, headers=headers)
        else:
            response = await client.get(url, headers=headers)

        if response.status_code != 429 or attempt == retries:
            response.raise_for_status()
            return response

        retry_after = response.headers.get("Retry-After")
        try:
            delay = float(retry_after) if retry_after else RATE_LIMIT_BASE_DELAY * (attempt + 1)
        except ValueError:
            delay = RATE_LIMIT_BASE_DELAY * (attempt + 1)
        await asyncio.sleep(min(max(delay, 0.0), 10.0))

    raise RuntimeError("Unreachable")


def _html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    return BeautifulSoup(unescape(raw_html), "html.parser").get_text(
        separator=" ",
        strip=True,
    )


def parse_board_target(company: str) -> tuple[str, str, str]:
    """Return ``(company_name, api_url, careers_url)`` for a Workday token or URL."""
    value = (company or "").strip().strip("/")
    if not value:
        raise ValueError("Workday board token cannot be empty")

    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        host = parsed.netloc
        tenant = host.split(".")[0]
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 4 and parts[0] == "wday" and parts[1] == "cxs":
            tenant = parts[2]
            site = parts[3]
        elif parts:
            site = parts[0]
        else:
            raise ValueError(f"Could not determine Workday site from URL: {company!r}")
        api_url = f"{parsed.scheme}://{host}/wday/cxs/{tenant}/{site}/jobs"
        careers_url = f"{parsed.scheme}://{host}/{site}"
        return tenant, api_url, careers_url

    parts = [part for part in value.split("/") if part]
    if len(parts) != 3:
        raise ValueError(
            f"Workday board_token must be '<tenant>/<wd_instance>/<site>', got {company!r}"
        )
    tenant, wd_instance, site = parts
    host = f"{tenant}.{wd_instance}.myworkdayjobs.com"
    return (
        tenant,
        f"https://{host}/wday/cxs/{tenant}/{site}/jobs",
        f"https://{host}/{site}",
    )


def build_detail_url(apply_url: str) -> str | None:
    """Derive the Workday CXS job detail API URL from a posting's careers/apply URL."""
    parsed = urlparse((apply_url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if "/wday/cxs/" in parsed.path:
        return apply_url
    tenant = parsed.netloc.split(".")[0]
    path = parsed.path if parsed.path.startswith("/") else f"/{parsed.path}"
    if "/job/" not in path:
        return None
    return f"{parsed.scheme}://{parsed.netloc}/wday/cxs/{tenant}{path}"


async def fetch_job_detail(
    apply_url: str,
    client: httpx.AsyncClient | None = None,
) -> dict[str, str]:
    """Fetch description and startDate from Workday's job detail endpoint."""
    detail_url = build_detail_url(apply_url)
    if not detail_url:
        return {}

    headers = _build_headers(detail_url, referer=apply_url)

    if client is None:
        async with httpx.AsyncClient(timeout=30) as owned_client:
            response = await _request_with_retry(
                owned_client,
                "GET",
                detail_url,
                headers=headers,
            )
    else:
        response = await _request_with_retry(
            client,
            "GET",
            detail_url,
            headers=headers,
        )

    data = response.json()
    info = data.get("jobPostingInfo") if isinstance(data, dict) else None
    if not isinstance(info, dict):
        return {}

    result: dict[str, str] = {}
    description = _html_to_text(info.get("jobDescription") or "")
    if description:
        result["description"] = description
    start_date = (info.get("startDate") or "").strip()
    if start_date:
        result["updated_at"] = start_date
    external_url = (info.get("externalUrl") or "").strip()
    if external_url:
        result["apply_url"] = external_url
    return result


async def fetch_jobs(
    company: str,
    client: httpx.AsyncClient | None = None,
    *,
    include_description: bool = False,
    max_pages: int = 50,
) -> list[dict]:
    tenant, api_url, careers_url = parse_board_target(company)
    list_headers = _build_headers(
        api_url,
        referer=careers_url,
        include_content_type=True,
    )

    async def _collect(active_client: httpx.AsyncClient) -> list[dict]:
        jobs: list[dict] = []
        offset = 0
        total: int | None = None

        for page_index in range(max_pages):
            if page_index > 0 and PAGE_DELAY_SECONDS > 0:
                await asyncio.sleep(PAGE_DELAY_SECONDS)

            payload = {
                "appliedFacets": {},
                "limit": PAGE_LIMIT,
                "offset": offset,
                "searchText": "",
            }
            try:
                response = await _request_with_retry(
                    active_client,
                    "POST",
                    api_url,
                    headers=list_headers,
                    json_body=payload,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 429 and jobs:
                    break
                raise

            data = response.json()
            if not isinstance(data, dict):
                break
            if total is None and isinstance(data.get("total"), int):
                total = data["total"]

            postings = data.get("jobPostings") or []
            if not isinstance(postings, list) or not postings:
                break

            for posting in postings:
                if not isinstance(posting, dict):
                    continue
                external_path = (posting.get("externalPath") or "").strip()
                bullet_fields = posting.get("bulletFields") or []
                external_id = (
                    str(bullet_fields[0])
                    if isinstance(bullet_fields, list) and bullet_fields
                    else external_path
                )
                if external_path:
                    normalized_path = (
                        external_path if external_path.startswith("/") else f"/{external_path}"
                    )
                    apply_url = f"{careers_url}{normalized_path}"
                else:
                    apply_url = careers_url

                job = {
                    "external_id": external_id,
                    "company": tenant,
                    "title": (posting.get("title") or "").strip(),
                    "location": (posting.get("locationsText") or "").strip(),
                    "description": "",
                    "apply_url": apply_url,
                    "updated_at": (posting.get("postedOn") or "").strip(),
                    "source": "workday",
                }
                if include_description and apply_url:
                    try:
                        details = await fetch_job_detail(apply_url, client=active_client)
                        job.update(details)
                    except Exception:
                        pass
                jobs.append(job)

            offset += len(postings)
            if len(postings) < PAGE_LIMIT:
                break
            if total is not None and offset >= total:
                break

        return jobs

    if client is None:
        async with httpx.AsyncClient(timeout=30) as owned_client:
            return await _collect(owned_client)
    return await _collect(client)
