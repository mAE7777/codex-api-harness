"""Synthetic installations and a loopback-only provider for evals and benchmarks."""
import contextlib
import datetime as dt
import hashlib
import http.client
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from gateway import Broker
from guard import Ledger, atomic_json, canonical
from runtime_controls import defaults, ensure_schema

NOON = dt.datetime(2026, 10, 21, 12, tzinfo=dt.timezone.utc).timestamp()
MIDNIGHT = NOON + 12 * 3600
COUNT = "/v1/responses/input_tokens"
GENERATE = "/v1/responses"
USAGE = {"input_tokens": 5, "output_tokens": 4}
PAYLOAD = {"model": "gpt-5.6-terra", "input": "synthetic request", "max_output_tokens": 10}
TOKEN = "synthetic gateway credential for loopback only"


@contextlib.contextmanager
def serving(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def post(port, path, payload, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("POST", path, canonical(payload), {"Content-Type": "application/json", **(headers or {})})
        return conn, conn.getresponse()
    except BaseException:
        conn.close()
        raise


class Provider:
    def __init__(self, clock, ledger):
        self.clock, self.ledger = clock, ledger
        self.behavior = "success"
        self.count_calls = self.generation_calls = 0
        self.at_dispatch = None

    @contextlib.contextmanager
    def serve(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == COUNT:
                    provider.count_calls += 1
                    data = {} if provider.behavior == "invalid-count" else {"input_tokens": 5}
                elif self.path == GENERATE:
                    provider.generation_calls += 1
                    if provider.at_dispatch:
                        provider.at_dispatch(provider.ledger())
                    if provider.behavior == "crash":
                        self.connection.shutdown(socket.SHUT_RDWR)
                        return
                    data = {"output": []}
                    if provider.behavior == "success":
                        data["usage"] = USAGE
                    elif provider.behavior == "malformed-usage":
                        data["usage"] = {"input_tokens": True, "output_tokens": 4}
                else:
                    self.send_error(404)
                    return
                body = canonical(data)
                self.send_response_only(200)
                self.send_header("Date", formatdate(provider.clock(), usegmt=True))
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with serving(ThreadingHTTPServer(("127.0.0.1", 0), Handler)) as self.port:
            yield self

    def transport(self, host, path, body, _headers):
        if host != "api.openai.com" or path not in {COUNT, GENERATE}:
            raise AssertionError("unexpected provider route")
        return post(self.port, path, body)


class Lab:
    def __init__(self, root, clock, ceiling):
        self.root, self.clock = root, clock
        self.receipt = {"enabled": True, "billing_policy": "metered", "quota_guard": True,
                        "org_exclusive": True, "project_id": "synthetic-project",
                        "organization_id": "synthetic-organization", "output_token_cap": 10,
                        "daily_token_limits": {"A": ceiling, "B": ceiling}}
        self.write_receipt()
        (root / "openai-key.env").write_text("OPENAI_API_KEY=synthetic-loopback-only\n")
        (root / "openai-key.env").chmod(0o600)
        (root / "gateway.token").write_text(TOKEN + "\n")
        self.provider = Provider(clock, lambda: self.ledger)
        self.ledger = Ledger(root / "state", initialize=True, clock=clock)
        self.ledger.pause(False)

    def write_receipt(self):
        atomic_json(self.root / "verification.json", {"openai": self.receipt})

    def broker(self):
        return Broker(self.root, self.ledger, self.provider.transport, clock=self.clock)

    def review_controls(self, **options):
        controls = defaults(self.broker().policy()) | options
        ensure_schema(self.ledger)
        with self.ledger.transaction():
            self.ledger.db.execute("INSERT INTO runtime_config VALUES(1,?)",
                                   (hashlib.sha256(canonical(controls)).hexdigest(),))
        atomic_json(self.root / "controls.json", controls)

    def restart(self):
        self.ledger.close()
        self.ledger = Ledger(self.root / "state", clock=self.clock)

    def close(self):
        self.ledger.close()


@contextlib.contextmanager
def context_lab(root, clock, ceiling):
    lab = Lab(root, clock, ceiling)
    try:
        with lab.provider.serve():
            yield lab
    finally:
        lab.close()
