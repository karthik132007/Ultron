
import json
import sqlite3
from pathlib import Path

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = PROJECT_ROOT / "schemas"

# User data directory
ULTRON_HOME = Path.home() / ".ultron"

DB_PATH = ULTRON_HOME / "db.db"
PREFERENCES_PATH = ULTRON_HOME / "preferences.json"

DIRECTORIES = [
    ULTRON_HOME,
    ULTRON_HOME / "logs",
    ULTRON_HOME / "browser",
    ULTRON_HOME / "browser" / "profiles",
    ULTRON_HOME / "data",
    ULTRON_HOME / "data" / "resumes",
]

DEFAULT_PREFERENCES = {
    "version": 1,
    "general": {
        "theme": "system",
        "language": "en"
    },
    "jobs": {
        "auto_search": True,
        "preferred_locations": ["India", "Remote"],
        "job_types": ["SDE", "Backend", "AI/ML"],
    },
    "browser": {
        "headless": False
    }
}


def create_directories():
    for directory in DIRECTORIES:
        directory.mkdir(parents=True, exist_ok=True)


def create_database():
    with sqlite3.connect(DB_PATH) as conn:
        # Enable foreign key constraints
        conn.execute("PRAGMA foreign_keys = ON")

        schema_files = sorted(SCHEMA_DIR.glob("*.sql"))

        for schema_file in schema_files:
            sql = schema_file.read_text(encoding="utf-8")
            conn.executescript(sql)

        print(f"Database initialized: {DB_PATH}")


def create_preferences():
    if not PREFERENCES_PATH.exists():
        PREFERENCES_PATH.write_text(
            json.dumps(DEFAULT_PREFERENCES, indent=4),
            encoding="utf-8"
        )
        print("Created preferences.json")
    else:
        print("Preferences already exist. Skipping.")


def initialize():
    create_directories()
    create_database()
    create_preferences()

    print("\nUltron initialized successfully!")


if __name__ == "__main__":
    initialize()
