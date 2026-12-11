"""Fake adafruit_httpserver: records routes so the harness can call them directly."""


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
        Server.instance = self

    def route(self, path, *args, **kwargs):
        def decorator(func):
            self.routes[path] = func
            return func
        return decorator

    def start(self, host, port=80, **kwargs):
        self.started = True

    def poll(self):
        return None

    def call(self, path, **query):
        """Harness helper: pretend a browser hit /on?name=jimmie"""
        return self.routes[path](Request(query))
