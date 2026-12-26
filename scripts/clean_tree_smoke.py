"""Disposable start of the dashboard for the clean tree ratchet.

Runs ``app/streamlit_app.py`` once through Streamlit's ``AppTest`` (a Streamlit server
runs no page until a browser connects, so booting one would exercise none of the app)
and exits 1 when the page raises. ``[clean_tree_ratchet]`` in ``.fleet.toml`` runs it
and compares ``git status`` around it.

The run is cut off from everything live: the database and the log go to the scratch
folder in ``CLEAN_TREE_DATA_DIR``, the config is ``config.json.example``, the API
credentials are blanked before ``.env`` is read, and every connection or name lookup
outside loopback is refused.
"""
from __future__ import annotations

import logging
import os
import socket
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app" / "streamlit_app.py"
DATA_DIR_ENV = "CLEAN_TREE_DATA_DIR"
# python-dotenv never overrides a variable that is already set, so an empty value
# keeps the real one in `.env` out of the run.
CREDENTIAL_VARS = (
    "STRIPE_API_KEY",
    "STRIPE_API_KEY_RESTRICTED",
    "ACCOUNTING_BASE_URL",
    "ACCOUNTING_SUBSCRIPTION_KEY",
    "ACCOUNTING_TOKEN",
    "ACCOUNTING_USER",
    "ACCOUNTING_PASSWORD",
)
LOOPBACK = ("127.0.0.1", "::1", "localhost")
PAGE_TIMEOUT_S = 90

log = logging.getLogger("clean_tree_smoke")


def _block_outbound() -> None:
    """Refuse name lookups and connections that leave this machine."""
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in (None, *LOOPBACK):
            raise OSError(f"clean tree smoke: outbound lookup of {host} refused")
        return real_getaddrinfo(host, *args, **kwargs)

    def connect(sock: socket.socket, address: Any) -> Any:
        if isinstance(address, tuple) and address[0] not in LOOPBACK:
            raise OSError(f"clean tree smoke: outbound connection to {address[0]} refused")
        return real_connect(sock, address)

    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect


def main() -> int:
    """Run the page once; 0 when it renders without an exception."""
    data_dir = os.environ.get(DATA_DIR_ENV)
    if not data_dir:
        sys.stderr.write(f"{DATA_DIR_ENV} is not set: refusing to run against the real data folder\n")
        return 2
    os.environ.update({name: "" for name in CREDENTIAL_VARS})
    _block_outbound()
    sys.path[:0] = [str(APP.parent), str(ROOT)]

    from src.logger import get_logger

    # The first get_logger call decides the log folder for the whole process, and
    # importing src.database makes one, so this comes first.
    get_logger("clean_tree_smoke", logs_dir=str(Path(data_dir) / "logs"))

    from src import config
    from src.database import connection
    from src.storage._json_store import JsonCache

    # The page sees the tracked sample: the same run on a clean checkout, and nothing
    # from this machine's config.json. The cache itself is swapped because a view
    # reloads it while rendering.
    config._cache = JsonCache(ROOT / "config.json.example")
    database = Path(data_dir) / "accounting.db"
    connection._DB_PATH = database

    from streamlit.testing.v1 import AppTest

    page = AppTest.from_file(str(APP), default_timeout=PAGE_TIMEOUT_S).run()
    if page.exception:
        for error in page.exception:
            log.error("❌ page exception: %s", error.message)
        return 1
    if not database.exists():
        log.error("❌ the page never initialised the scratch database")
        return 1
    log.info("✅ page rendered against %s", database)
    return 0


if __name__ == "__main__":
    sys.exit(main())
