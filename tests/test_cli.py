import socket

import pytest

from telesearch.cli import main


def test_ctrl_c_ends_without_an_error(monkeypatch):
    def press_ctrl_c(server, sockets):
        raise KeyboardInterrupt

    monkeypatch.setattr("uvicorn.Server.run", press_ctrl_c)
    main(["--demo", "--no-browser", "--port", "0"])


def test_impossible_port_is_explained():
    with pytest.raises(SystemExit) as stop:
        main(["--demo", "--no-browser", "--port", "70000"])
    assert "0 to 65535" in str(stop.value)


def test_busy_port_is_explained():
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        with pytest.raises(SystemExit) as stop:
            main(["--demo", "--no-browser", "--port", str(port)])
    assert f"Port {port} is not free" in str(stop.value)


@pytest.mark.parametrize(
    "name, content, words",
    [("home", "a file", "data folder"), ("home/telesearch.db", "no database" * 99, "telesearch.db")],
)
def test_bad_data_folder_is_explained(tmp_path, monkeypatch, name, content, words):
    file = tmp_path / name
    file.parent.mkdir(exist_ok=True)
    file.write_text(content)
    monkeypatch.setenv("TELESEARCH_HOME", str(tmp_path / "home"))
    with pytest.raises(SystemExit) as stop:
        main(["--no-browser", "--port", "0"])
    assert words in str(stop.value) and str(tmp_path) in str(stop.value)
