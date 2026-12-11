import html
import re
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from ultron.config import get_ultron_home


_READ_TOOLS = {
    "browser_snapshot",
    "browser_find",
    "browser_extract_text",
    "browser_links",
    "browser_html",
}
_IGNORED_KEYS = {"query", "requested_url", "selector", "value", "typed", "filled"}
_JOB_STATUSES = {"prepared", "not_suitable", "duplicate", "blocked", "needs_review"}
_CONTACT_PATTERNS = (
    re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"),
    re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>{}]+"),
    re.compile(r"(?<!\w)\+?\d[\d\s().-]{5,}\d(?!\w)"),
    re.compile(r"\b\d+(?:\.\d+)?\s*\\?%"),
    re.compile(r"\b(?:19|20)\d{2}\b"),
    re.compile(r"\b\d+(?:\.\d+)?\s*[kKmMxX]\b|\b\d+(?:\.\d+)?\+"),
)


def _url_key(value: str) -> str | None:
    try:
        parsed = urlparse(value.strip())
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return None
        netloc = parsed.hostname.lower()
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
        path = parsed.path.rstrip("/") or "/"
        return urlunparse((parsed.scheme.lower(), netloc, path, "", parsed.query, ""))
    except ValueError:
        return None


def _jsonable(value):
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return value


def _strings(value):
    value = _jsonable(value)
    if isinstance(value, dict):
        for key, child in value.items():
            if key.lower() not in _IGNORED_KEYS:
                yield from _strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _strings(child)
    elif isinstance(value, str):
        yield value


def find_unsupported_claims(latex_source: str, corpus: str) -> list[str]:
    """Return contact or quantified claims not present in the supplied facts."""
    normalized_corpus = " ".join(corpus.split()).casefold()
    unsupported = []
    for pattern in _CONTACT_PATTERNS:
        for match in pattern.finditer(latex_source):
            claim = match.group(0).strip().rstrip(".,;:)}]")
            claim = claim.replace(r"\%", "%")
            if pattern is _CONTACT_PATTERNS[2] and len(re.sub(r"\D", "", claim)) < 8:
                continue
            if " ".join(claim.split()).casefold() not in normalized_corpus and claim not in unsupported:
                unsupported.append(claim)
    return unsupported


class GroundingGuard:
    """Track browser evidence and enforce grounded loop writes for one unit."""

    def __init__(self):
        self.begin_unit()

    def begin_unit(self, *, site: str | None = None, job_id: int | None = None, job_url: str | None = None):
        self.site = site
        self.assigned_job_id = job_id
        self.assigned_job_url = _url_key(job_url) if job_url else None
        self.visited_urls: set[str] = set()
        self.observed_urls: set[str] = set()
        self.observed_text: list[str] = []
        self._clicked_or_pressed = False
        self._post_action_text: list[str] = []
        self._accepted: list[dict] = []
        self._rejected: list[dict] = []
        self._queued_application_ids: set[int] = set()
        self._queued_application_urls: set[str] = set()

    def before_browser_call(self, name: str, arguments: dict):
        if name != "browser_upload":
            return
        files = arguments.get("files", [])
        if isinstance(files, str):
            files = [files]
        if not files:
            raise ValueError("Upload rejected: provide at least one PDF file")
        root = (get_ultron_home() / "data" / "resumes").resolve()
        for value in files:
            path = Path(value).expanduser()
            try:
                resolved = path.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, ValueError):
                raise ValueError(f"Upload rejected: {value!r} is not an existing file under {root}")
            if not resolved.is_file() or resolved.suffix.lower() != ".pdf":
                raise ValueError("Upload rejected: only existing PDF files under ~/.ultron/data/resumes may be uploaded")

    def after_browser_call(self, name: str, arguments: dict, result):
        data = _jsonable(result)
        if isinstance(data, dict) and data.get("ok") is False:
            return
        strings = list(_strings(data))
        if name == "browser_open":
            for value in strings:
                if url_key := _url_key(value):
                    self.visited_urls.add(url_key)
                    self.observed_urls.add(url_key)
        for value in strings:
            for match in re.finditer(r"https?://[^\s\"'<>]+", value, re.IGNORECASE):
                if url_key := _url_key(match.group(0).rstrip(".,;:)")):
                    self.observed_urls.add(url_key)
        for key in ("url", "href", "opened"):
            for value in self._values_for_key(data, key):
                if isinstance(value, str) and (url_key := _url_key(value)):
                    self.observed_urls.add(url_key)
                    if name == "browser_open" or key == "opened":
                        self.visited_urls.add(url_key)
        if name in {"browser_click", "browser_press"} and isinstance(data, dict):
            if data.get("clicked") or data.get("pressed"):
                self._clicked_or_pressed = True
        if name in _READ_TOOLS:
            page_text = " ".join(strings)
            page_text = html.unescape(re.sub(r"<[^>]+>", " ", page_text))
            page_text = " ".join(page_text.split())
            if page_text:
                self.observed_text.append(page_text)
            if self._clicked_or_pressed and page_text:
                self._post_action_text.append(page_text)

    @staticmethod
    def _values_for_key(value, target: str):
        if isinstance(value, dict):
            for key, child in value.items():
                if key.lower() == target:
                    yield child
                yield from GroundingGuard._values_for_key(child, target)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from GroundingGuard._values_for_key(child, target)

    def validate_application(
        self,
        *,
        job_id: int | None,
        job: dict | None,
        status: str,
        confirmation_evidence: str,
    ) -> str | None:
        if status != "Applied":
            return "application status must be exactly 'Applied'"
        evidence = " ".join(confirmation_evidence.split())
        if len(evidence) < 12:
            return "submission confirmation evidence must be a verbatim quote of at least 12 characters"
        if not self._clicked_or_pressed or not any(evidence in text for text in self._post_action_text):
            return "submission confirmation evidence was not observed on the page after a successful click or press"

        target_url = self._job_url(job) if job else None
        if job_id is not None:
            from ultron.db.read import get_job_by_id

            record = get_job_by_id(job_id)
            if record is None:
                return f"job_id {job_id} does not exist in the database"
            target_url = _url_key(record.get("job_url", ""))
            if job is not None and target_url != self._job_url(job):
                return "job_id and supplied job URL do not identify the same job"
        elif job is not None:
            error = self._validate_new_job(job)
            if error:
                return error
        else:
            return "provide an existing job_id or a verified job listing"

        if self.assigned_job_id is not None and job_id != self.assigned_job_id and target_url != self.assigned_job_url:
            return "application target does not match the Greenhouse job assigned for this unit"
        if self.assigned_job_url is not None and target_url != self.assigned_job_url:
            return "application URL does not match the Greenhouse job assigned for this unit"
        if target_url not in self.visited_urls and target_url not in self.observed_urls:
            return "application job URL was not visited or observed in browser output during this unit"

        if job_id is not None:
            from ultron.db.read import get_applications_for_job

            if get_applications_for_job(job_id):
                return f"job_id {job_id} already has an application"
            if job_id in self._queued_application_ids:
                return f"job_id {job_id} already has an application queued in this unit"
        if target_url and target_url in self._queued_application_urls:
            return "an application for this job URL is already queued in this unit"
        if job_id is None and job:
            from ultron.db.read import get_job_by_url

            existing = get_job_by_url(job.get("job_url") or job.get("apply_url") or job.get("url"))
            if existing:
                from ultron.db.read import get_applications_for_job

                if get_applications_for_job(existing["id"]):
                    return "this job already has an application"
        return None

    def validate_job_status(
        self,
        *,
        status: str,
        reason: str,
        job_id: int | None,
        job_url: str | None,
        job: dict | None,
    ) -> str | None:
        if status not in _JOB_STATUSES:
            return f"status must be one of: {', '.join(sorted(_JOB_STATUSES))}"
        if not reason.strip():
            return "a status reason is required"
        if job is not None:
            error = self._validate_new_job(job)
            if error:
                return error
            target_url = self._job_url(job)
        elif job_id is not None:
            from ultron.db.read import get_job_by_id

            record = get_job_by_id(job_id)
            if record is None:
                return f"job_id {job_id} does not exist in the database"
            target_url = _url_key(record.get("job_url", ""))
            if job_url and _url_key(job_url) != target_url:
                return "job_id and job URL do not identify the same job"
        elif job_url:
            target_url = _url_key(job_url)
            if target_url is None:
                return "job_url must be an absolute http(s) URL"
            if target_url not in self.visited_urls and target_url not in self.observed_urls:
                return "job_url was not visited or observed in browser output during this unit"
        else:
            return "provide a database job_id, observed job_url, or verified job listing"

        if self.assigned_job_id is not None:
            if job_id is not None and job_id != self.assigned_job_id:
                return "job_id does not match the Greenhouse job assigned for this unit"
            if target_url != self.assigned_job_url:
                return "job URL does not match the Greenhouse job assigned for this unit"
        elif self.assigned_job_url is not None and target_url != self.assigned_job_url:
            return "job URL does not match the Greenhouse job assigned for this unit"
        return None

    def _validate_new_job(self, job: dict) -> str | None:
        title = job.get("title")
        company = job.get("company")
        url = self._job_url(job)
        if not isinstance(title, str) or not title.strip():
            return "a new job requires a verified title"
        if not isinstance(company, str) or not company.strip():
            return "a new job requires a verified company"
        if url is None:
            return "a new job requires an absolute http(s) job URL"
        if url not in self.visited_urls and url not in self.observed_urls:
            return "job URL was not visited or observed in browser output during this unit"
        page_corpus = " ".join(self.observed_text).casefold()
        if title.strip().casefold() not in page_corpus:
            return "job title was not observed in browser output during this unit"
        if company.strip().casefold() not in page_corpus:
            return "job company was not observed in browser output during this unit"
        if self.assigned_job_url is not None and url != self.assigned_job_url:
            return "job URL does not match the Greenhouse job assigned for this unit"
        return None

    @staticmethod
    def _job_url(job: dict | None) -> str | None:
        if not job:
            return None
        return _url_key(job.get("job_url") or job.get("apply_url") or job.get("url") or "")

    def accept_write(
        self,
        kind: str,
        *,
        evidence: str = "",
        reason: str = "",
        status: str | None = None,
        job_id: int | None = None,
        job: dict | None = None,
    ):
        url = self._job_url(job) if job else None
        if job_id is not None:
            self._queued_application_ids.add(job_id)
        if url:
            self._queued_application_urls.add(url)
        self._accepted.append({
            "kind": kind,
            "evidence": evidence,
            "reason": reason,
            "status": status,
            "job_id": job_id,
            "job_url": url,
        })

    def reject_write(self, kind: str, reason: str):
        self._rejected.append({"kind": kind, "reason": reason})

    def summary(self) -> dict:
        return {
            "accepted_writes": list(self._accepted),
            "rejected_writes": list(self._rejected),
            "visited_urls_count": len(self.visited_urls),
        }