import json
from pathlib import Path

from ultron.config import get_ultron_home


def _ultron_home(home: Path | None = None) -> Path:
    return Path(home) if home is not None else get_ultron_home()


def get_latest_resume(resume_dir: Path | None = None) -> dict[str, str | None] | None:
    directory = Path(resume_dir) if resume_dir is not None else _ultron_home() / "data" / "resumes"
    try:
        resume_locations = [directory, directory / "original"]
        resumes = [
            path
            for location in resume_locations
            if location.is_dir()
            for path in location.iterdir()
            if path.is_file() and path.suffix.lower() in {".tex", ".md", ".txt", ".pdf"}
        ]
        latest = max(resumes, key=lambda path: path.stat().st_mtime, default=None)
    except OSError:
        return None

    if latest is None:
        return None

    result: dict[str, str | None] = {
        "path": str(latest),
        "type": latest.suffix.lower().lstrip("."),
    }
    if latest.suffix.lower() == ".pdf":
        return result

    try:
        result["content"] = latest.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        result["content"] = None
    return result


def get_skills(facts_dir: Path | None = None):
    if facts_dir is None:
        configured_path = _ultron_home() / "facts" / "skills.json"
        path = configured_path if configured_path.exists() else Path(__file__).with_name("skills.json")
    else:
        path = Path(facts_dir) / "skills.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def get_projects(facts_dir: Path | None = None):
    path = (Path(facts_dir) if facts_dir is not None else _ultron_home() / "facts") / "projects.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def get_user_notes(preferences_path: Path | None = None) -> list[str]:
    path = Path(preferences_path) if preferences_path is not None else _ultron_home() / "preferences.json"
    try:
        preferences = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    if not isinstance(preferences, dict):
        return []
    notes = preferences.get("user_notes")
    if isinstance(notes, str):
        return [notes]
    if isinstance(notes, list) and all(isinstance(note, str) for note in notes):
        return notes
    return []


def get_candidate_facts(ultron_home: Path | None = None) -> dict:
    home = _ultron_home(ultron_home)
    facts_dir = home / "facts"
    return {
        "resume": get_latest_resume(home / "data" / "resumes"),
        "skills": get_skills() if ultron_home is None else get_skills(facts_dir),
        "projects": get_projects(facts_dir),
        "user_notes": get_user_notes(home / "preferences.json"),
    }