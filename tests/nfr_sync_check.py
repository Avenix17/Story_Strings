"""NFR-2 check: offline changes sync within 10 seconds of the connection returning.

    python -m tests.nfr_sync_check [runs]

Each run starts from a synced storyboard, cuts the connection, makes 5 element
edits, restores the connection and times how long the desktop app, on its own
retry timer, takes to report "synced". The server is the real one over HTTP on
this computer; the outage is simulated inside the app's connection, so real
internet delay is not included. Passes if at least 95% of runs take under 10 s.

This is not part of the unit test run because it takes a few minutes.
"""
import os
import random
import sys
import tempfile
import threading
import time

from werkzeug.serving import WSGIRequestHandler, make_server

from server.app import create_app
from sync.cloud_client import CloudClient, OfflineError, urllib_transport
from ui.ui import App

LIMIT_SECONDS = 10.0
REQUIRED_SHARE = 0.95


class QuietHandler(WSGIRequestHandler):
    def log(self, *args):
        pass


def pump(app, seconds=None, until=None, timeout=30.0):
    """Let the app's timers run, for `seconds` or until `until()` is true."""
    start = time.monotonic()
    while True:
        app.update()
        elapsed = time.monotonic() - start
        if until is not None and until():
            return elapsed
        if seconds is not None and elapsed >= seconds:
            return elapsed
        if elapsed >= timeout:
            return float("inf")
        time.sleep(0.02)


def main(runs: int) -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        server = make_server("127.0.0.1", 0, create_app(os.path.join(folder, "server.db")),
                             threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        real = urllib_transport(f"http://127.0.0.1:{server.server_port}")
        online = threading.Event()
        online.set()

        def transport(*args):
            if not online.is_set():
                raise OfflineError("network is down")
            return real(*args)

        app = App(os.path.join(folder, "app.db"), CloudClient(transport=transport))
        app.withdraw()
        try:
            app.start_sync(app.account.register("nfr@example.com", "correct horse"))
            sid = app.editor.create_storyboard("NFR check").storyboard_id

            def synced():
                return (not app.sync.is_syncing and app.sync.pending_count() == 0
                        and app.sync.sync_status == "synced")

            times = []
            for run in range(1, runs + 1):
                if pump(app, until=synced) == float("inf"):
                    raise RuntimeError("could not reach a synced state before the run")
                online.clear()
                for edit in range(1, 6):
                    app.editor.add_element(sid, f"Run {run} edit {edit}", "plot")
                # Stay offline for a random time, so the connection returns at
                # any point in the app's retry cycle, not always the same one.
                pump(app, seconds=random.uniform(2, 8))
                online.set()
                times.append(pump(app, until=synced))
                print(f"run {run:2}: {times[-1]:.2f} s", flush=True)

            board = app.cloud.get_storyboard(sid)
            if len(board.elements) != runs * 5:
                raise RuntimeError("the server is missing edits")
        finally:
            app._close()
            server.shutdown()

    share = sum(t < LIMIT_SECONDS for t in times) / len(times)
    passed = share >= REQUIRED_SHARE
    print(f"\nRequired: {REQUIRED_SHARE:.0%} of runs under {LIMIT_SECONDS:.0f} s")
    print(f"Measured: {share:.0%} of {len(times)} runs under {LIMIT_SECONDS:.0f} s "
          f"(median {sorted(times)[len(times) // 2]:.2f} s, slowest {max(times):.2f} s), "
          f"{'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 20))
