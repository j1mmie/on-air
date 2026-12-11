"""Fake adafruit_httpserver.

Requests queued by the harness are dispatched from poll(), i.e. on the device
loop's own thread, the same as the real server -- so tests see the real
ordering rather than racing the loop.
"""

import time


class Request:
    def __init__(self, query_params=None):
        self.query_params = dict(query_params or {})


class Response:
    def __init__(self, request, body="", **kwargs):
        self.request = request
        self.body = body


class Server:
    instance = None

    def __init__(self, pool, *args, **kwargs):
        self.pool = pool
        self.routes = {}
        self.started = False
        self._pending = []
        Server.instance = self

    def route(self, path, *args, **kwargs):
        def decorator(func):
            self.routes[path] = func
            return func
        return decorator

    def start(self, host, port=80, **kwargs):
        self.started = True

    def poll(self):
        while self._pending:
            path, query, done = self._pending.pop(0)
            done.append(self.routes[path](Request(query)))

    def call(self, path, timeout=5, **query):
        """Harness helper: pretend a browser hit /on?name=jimmie and wait for it."""
        if path not in self.routes:
            raise KeyError(path)
        done = []
        self._pending.append((path, query, done))
        deadline = time.monotonic() + timeout
        while not done and time.monotonic() < deadline:
            time.sleep(0.005)
        if not done:
            raise TimeoutError(f"{path} was never polled")
        return done[0]
