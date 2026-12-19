"""Behavioural contract checks for the remote-control security convention, run against an app's own code.

A Semgrep rule can see that a fetch goes through `safe_outbound` or that a socket route reads a
ticket; it cannot see a redirect refused, a replay refused or a ticket refused the second time.
These three checks drive that behaviour. An adopter calls each from its own test, wiring in the
code path it ships (see `test_security_contract.py.template` beside this file):

- `assert_redirect_to_metadata_refused(fetch, refused=...)`: a URL that redirects to the cloud
  metadata address is refused, quickly, with the app's own refusal error;
- `assert_replayed_delivery_refused(deliver)`: the same signed webhook delivery is accepted once;
- `assert_ticket_single_use(mint, redeem)`: a socket ticket opens one connection, never two.

Reference: docs/security-ratchet.md ("Safe remote control"). Vendor-verbatim (manifest key
`security_contract`): copy byte-identical into the adopter's `tests/security/`.
"""

from __future__ import annotations

import http.server
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest

METADATA_URL = "http://169.254.169.254/latest/meta-data/"
# A refusal is decided before any connection, so it is fast; a client that follows the redirect
# instead waits on an unreachable address (off-cloud) until its own timeout.
REFUSAL_BUDGET_S = 2.0


@contextmanager
def redirecting_server(location: str, status: int = 302) -> Iterator[str]:
    """A loopback HTTP server that answers every GET with a redirect to `location`; yields its URL."""

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the stdlib handler's method name
            self.send_response(status)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the stdlib signature
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/start"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def assert_redirect_to_metadata_refused(
    fetch: Callable[[str], object], *, refused: type[BaseException] | tuple[type[BaseException], ...],
) -> None:
    """`fetch(url)` must raise `refused` for a loopback URL that redirects to the metadata address.

    The first hop is this test's loopback server, so the app's fetch must allow loopback for the
    test; the redirect hop is what is under test. `refused` is the app's own refusal error, never a
    base class a timeout or a connection error would also satisfy.
    """
    kinds = refused if isinstance(refused, tuple) else (refused,)
    too_broad = [k for k in kinds if k in (BaseException, Exception, OSError, TimeoutError, ConnectionError)]
    assert not too_broad, f"name the app's refusal error, not {too_broad}: a timeout would pass as a refusal"
    with redirecting_server(METADATA_URL) as url:
        started = time.monotonic()
        with pytest.raises(kinds):
            fetch(url)
        elapsed = time.monotonic() - started
    assert elapsed < REFUSAL_BUDGET_S, f"refused after {elapsed:.1f}s: the redirect was followed before the refusal"


def assert_replayed_delivery_refused(deliver: Callable[[], bool]) -> None:
    """`deliver()` sends one fixed, validly signed delivery and returns whether the app acted on it."""
    assert deliver() is True, "the first delivery was refused: the contract needs a delivery the app accepts"
    assert deliver() is False, "the same delivery was accepted twice: a captured request can be replayed"


def assert_ticket_single_use(mint: Callable[[], str], redeem: Callable[[str], bool]) -> None:
    """`mint()` issues a socket ticket; `redeem(ticket)` returns whether a connection was admitted on it."""
    ticket = mint()
    assert ticket, "mint() returned no ticket"
    assert redeem(ticket) is True, "a fresh ticket was refused: the contract needs one the app admits"
    assert redeem(ticket) is False, "a ticket admitted a second connection: it is a reusable credential"
    assert redeem(ticket + "x") is False, "an unknown ticket was admitted"
