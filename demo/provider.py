"""Scripted Responses provider that only listens on loopback."""
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
import socket
import threading
from typing import Literal

from gateway import LoopbackHTTPServer

LOOPBACK = '127.0.0.1'
TIMEOUT = 10


@dataclass(frozen=True)
class Script:
    outcome: Literal['complete', 'hold_for_race', 'drop_mid_stream']
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ProviderEvidence:
    provider_request_id: str
    input_tokens: int
    output_tokens: int


@contextmanager
def running_server(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.05})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def make_loopback_transport(host, port):
    if host != LOOPBACK:
        raise ValueError('The demo provider must be on IPv4 loopback.')

    def transport(_provider_host, path, body, headers, method='POST'):
        connection = HTTPConnection(LOOPBACK, port, timeout=TIMEOUT)
        try:
            connection.request(method, path, json.dumps(body), {'Content-Type':'application/json', **headers})
            connection._api_socket = connection.sock
            return connection, connection.getresponse()
        except Exception:
            connection.close()
            raise

    return transport


class ScriptedProvider:
    def __init__(self, scripts: dict[str, Script], date: str, *, count_barrier: threading.Barrier | None = None):
        self.race_dispatched = threading.Event()
        self.release_race = threading.Event()
        self._calls = {'/v1/responses/input_tokens':0, '/v1/responses':0}
        self._evidence: dict[str, ProviderEvidence] = {}
        self._lock = threading.Lock()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass

            def date_time_string(self, timestamp=None): return date

            def reply(self, status, body, **headers):
                encoded = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(encoded)))
                for name,value in headers.items(): self.send_header(name,value)
                self.end_headers()
                self.wfile.write(encoded)

            def do_POST(self):
                if self.path not in provider._calls:
                    return self.reply(404, {'error':'Unscripted endpoint'})
                with provider._lock:
                    provider._calls[self.path] += 1
                    sequence = provider._calls[self.path]
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                script = scripts.get(body['input'])
                if script is None: return self.reply(400, {'error':'Unscripted request'})
                if self.path == '/v1/responses/input_tokens':
                    if count_barrier is not None and script.outcome == 'hold_for_race':
                        try: count_barrier.wait(TIMEOUT)
                        except threading.BrokenBarrierError:
                            return self.reply(503, {'error':'Concurrent count barrier timed out'})
                    return self.reply(200, {'input_tokens':script.input_tokens})

                request_id = f'demo-provider-{sequence}'
                if script.outcome == 'hold_for_race':
                    provider.race_dispatched.set()
                    if not provider.release_race.wait(TIMEOUT):
                        return self.reply(503, {'error':'Concurrent generation did not release'})
                if script.outcome != 'drop_mid_stream':
                    return self.reply(200, {'usage':{'input_tokens':script.input_tokens,
                                                     'output_tokens':script.output_tokens}}, **{'x-request-id':request_id})

                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('x-request-id', request_id)
                self.end_headers()
                delta = {'type':'response.output_text.delta', 'delta':'Partial output'}
                self.wfile.write(b'event: response.output_text.delta\ndata: '+json.dumps(delta).encode()+b'\n\n')
                self.wfile.flush()
                with provider._lock:
                    provider._evidence[request_id] = ProviderEvidence(request_id,script.input_tokens,script.output_tokens)
                self.connection.shutdown(socket.SHUT_WR)

        self.server = LoopbackHTTPServer((LOOPBACK, 0), Handler)

    @property
    def transport(self):
        return make_loopback_transport(LOOPBACK, self.server.server_port)

    def calls(self, path):
        with self._lock: return self._calls[path]

    def evidence(self, request_id) -> ProviderEvidence:
        with self._lock: return self._evidence[request_id]
