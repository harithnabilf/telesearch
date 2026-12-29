import sys

import pytest
from conftest import ACCOUNTS

from telesearch.config import data_folder, load_settings, make_private_file, save_settings, where_set
from telesearch.errors import TeleSearchError


def test_save_and_load(tmp_path):
    folder = tmp_path / "home"
    assert not load_settings(folder).complete
    save_settings(folder, ACCOUNTS)
    save_settings(folder, {"gemini_api_key": "second"})
    settings = load_settings(folder)
    assert settings.complete and settings.gemini_api_key == "second"
    assert [path.name for path in folder.iterdir()] == ["settings.json"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no mode bits")
def test_only_the_owner_can_read_the_file(tmp_path):
    save_settings(tmp_path / "home", ACCOUNTS)
    assert (tmp_path / "home").stat().st_mode & 0o077 == 0
    assert (tmp_path / "home" / "settings.json").stat().st_mode & 0o077 == 0


def test_environment_wins_and_is_not_written_down(tmp_path, monkeypatch):
    save_settings(tmp_path, ACCOUNTS)
    monkeypatch.setenv("AI_API_KEY", "from-environment")
    monkeypatch.setenv("AI_RPM", "3")
    settings = load_settings(tmp_path)
    assert (settings.gemini_api_key, settings.requests_per_minute) == ("from-environment", 3)
    assert where_set(tmp_path)["gemini_api_key"] == "environment"
    save_settings(tmp_path, {"telegram_phone": "+60120000002"})
    assert "from-environment" not in (tmp_path / "settings.json").read_text()


def test_bad_values_are_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_RPM", "fast")
    with pytest.raises(TeleSearchError, match="AI_RPM"):
        load_settings(tmp_path)
    monkeypatch.delenv("AI_RPM")
    (tmp_path / "settings.json").write_text("{broken")
    with pytest.raises(TeleSearchError, match="settings.json"):
        load_settings(tmp_path)


def test_data_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("TELESEARCH_HOME", raising=False)
    assert data_folder().name == ".telesearch"
    monkeypatch.setenv("TELESEARCH_HOME", str(tmp_path))
    assert data_folder() == tmp_path


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no mode bits")
def test_files_in_an_existing_folder_are_private(tmp_path):
    old = tmp_path / "old"
    old.touch(0o644)
    for file in (old, tmp_path / "new"):
        make_private_file(file)
        assert file.stat().st_mode & 0o777 == 0o600


def test_private_file_keeps_its_content(tmp_path):
    (tmp_path / "file").write_text("kept")
    make_private_file(tmp_path / "file")
    assert (tmp_path / "file").read_text() == "kept"
