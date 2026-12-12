import json

from scripts import init


def test_init_creates_new_fact_files_without_overwriting_existing_data(tmp_path, monkeypatch):
    facts_dir = tmp_path / "facts"
    facts_dir.mkdir()
    skills_path = facts_dir / "skills.json"
    skills_path.write_text('["Python"]', encoding="utf-8")
    monkeypatch.setattr(init, "FACTS_FILES", {
        skills_path: [],
        facts_dir / "projects.json": [],
        facts_dir / "about.json": {"full_name": ""},
    })

    init.create_facts_files()

    assert json.loads(skills_path.read_text(encoding="utf-8")) == ["Python"]
    assert json.loads((facts_dir / "projects.json").read_text(encoding="utf-8")) == []
    assert json.loads((facts_dir / "about.json").read_text(encoding="utf-8")) == {"full_name": ""}


def test_init_merges_missing_preferences_without_replacing_user_values(tmp_path, monkeypatch):
    preferences_path = tmp_path / "preferences.json"
    preferences_path.write_text(
        json.dumps({"user_notes": ["Keep it to one page."], "general": {"theme": "dark"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(init, "PREFERENCES_PATH", preferences_path)

    init.create_preferences()

    preferences = json.loads(preferences_path.read_text(encoding="utf-8"))
    assert preferences["user_notes"] == ["Keep it to one page."]
    assert preferences["general"] == {"theme": "dark", "language": "en"}
    assert preferences["browser"] == {"headless": False}


def test_tectonic_install_reuses_configured_compiler(tmp_path, monkeypatch):
    compiler = tmp_path / "tectonic"
    compiler.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    compiler.chmod(0o755)
    install_dir = tmp_path / "bin"

    def unexpected_download():
        raise AssertionError("the configured compiler should be reused")

    monkeypatch.setenv("ULTRON_LATEX_COMPILER", str(compiler))
    monkeypatch.setattr(init, "_latest_tectonic_release", unexpected_download)

    assert init.install_tectonic(install_dir) == compiler
    assert not install_dir.exists()


def test_tectonic_asset_selection_prefers_linux_musl_and_supports_macos(monkeypatch):
    assets = [
        {"name": "tectonic-x86_64-unknown-linux-gnu.tar.gz"},
        {"name": "tectonic-x86_64-unknown-linux-musl.tar.gz"},
    ]
    monkeypatch.setattr(init.platform, "system", lambda: "Linux")
    monkeypatch.setattr(init.platform, "machine", lambda: "x86_64")
    assert init._select_tectonic_asset(assets) == assets[1]

    monkeypatch.setattr(init.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(init.platform, "machine", lambda: "arm64")
    mac_asset = {"name": "tectonic-aarch64-apple-darwin.tar.gz"}
    assert init._select_tectonic_asset([mac_asset]) == mac_asset