"""The `telesearch` command."""

import argparse
import logging
import socket
import sys
import tempfile
import webbrowser
from pathlib import Path

import uvicorn

from telesearch import __version__
from telesearch.backend import Backend
from telesearch.config import data_folder
from telesearch.demo import open_demo
from telesearch.errors import TeleSearchError
from telesearch.web import create_app

# Only this computer can connect. Anyone who could reach the server could
# search the signed-in Telegram account.
HOST = "127.0.0.1"


def main(arguments: list[str] | None = None) -> None:
    options = read_options(arguments)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        if options.demo:
            with tempfile.TemporaryDirectory(prefix="telesearch-demo-", ignore_cleanup_errors=True) as folder:
                serve(open_demo(Path(folder)), options)
        else:
            serve(Backend(data_folder()), options)
    except TeleSearchError as problem:
        sys.exit(f"telesearch: {problem.message}")


def read_options(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="telesearch", description="Search your own Telegram groups for property posts."
    )
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--demo", action="store_true", help="use made-up listings, no accounts needed")
    parser.add_argument("--version", action="version", version=f"telesearch {__version__}")
    return parser.parse_args(arguments)


def serve(backend: Backend, options: argparse.Namespace) -> None:
    try:
        listener = socket.create_server((HOST, options.port))
    except OverflowError:
        raise TeleSearchError("The port must be a number from 0 to 65535.") from None
    except OSError:
        raise TeleSearchError(
            f"Port {options.port} is not free. TeleSearch may already be running. "
            f"To use another port: telesearch --port {options.port + 1}"
        ) from None
    with listener:
        address = f"http://{HOST}:{listener.getsockname()[1]}"
        print(f"TeleSearch is running at {address}\nPress Ctrl+C to stop.", flush=True)
        if not options.no_browser:
            # The socket already accepts connections, so the page loads as
            # soon as the server is up.
            webbrowser.open(address)
        config = uvicorn.Config(create_app(backend), log_level="warning")
        try:
            uvicorn.Server(config).run(sockets=[listener])
        except KeyboardInterrupt:
            pass  # Ctrl+C is the normal way to stop, and the server has shut down by now
