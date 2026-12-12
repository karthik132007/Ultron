import json
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

from ultron.config import get_ultron_home


def _ultron_home(home: Path | None = None) -> Path:
    return Path(home) if home is not None else get_ultron_home()


def get_resume_files(resume_dir: Path | None = None) -> list[dict[str, str | None]]:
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
        resumes.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        return []

    results: list[dict[str, str | None]] = []
    for path in resumes:
        result: dict[str, str | None] = {
            "path": str(path),
            "file_name": path.name,
            "type": path.suffix.lower().lstrip("."),
        }
        try:
            if path.suffix.lower() == ".pdf":
                try:
                    reader = PdfReader(str(path))
                    result["content"] = "\n".join(
                        page.extract_text() or "" for page in reader.pages
                    )
                except (OSError, FileNotDecryptedError, PdfReadError) as error:
                    result["content"] = None
                    result["read_error"] = str(error)
            else:
                result["content"] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            result["content"] = None
            result["read_error"] = str(error)
        results.append(result)
    return results


def get_latest_resume(resume_dir: Path | None = None) -> dict[str, str | None] | None:
    resumes = get_resume_files(resume_dir)
    return resumes[0] if resumes else None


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


def get_about(facts_dir: Path | None = None):
    path = (Path(facts_dir) if facts_dir is not None else _ultron_home() / "facts") / "about.json"
    try:
        about = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return about if isinstance(about, dict) else {}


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
    resume_dir = home / "data" / "resumes"
    return {
        "resume": get_latest_resume(home / "data" / "resumes"),
        "resumes": get_resume_files(resume_dir),
        "about": get_about(facts_dir),
        "skills": get_skills() if ultron_home is None else get_skills(facts_dir),
        "projects": get_projects(facts_dir),
        "user_notes": get_user_notes(home / "preferences.json"),
    }