"""Fake adafruit_requests.

By default it answers Open-Meteo / Zippopotam URLs from canned data, so the
harness runs with no network at all. Set ON_AIR_SIM_LIVE=1 to let it make real
HTTPS calls through urllib instead -- handy for checking the live API shape.
"""

import json
import os
import urllib.request

LIVE = os.environ.get("ON_AIR_SIM_LIVE") == "1"

# Knobs the harness pokes at.
temperature_f = 41.0
utc_offset_seconds = -21600  # America/Chicago in winter
fail = False
requested = []

_GEOCODE_RESULT = {
    "results": [
        {
            "name": "Austin",
            "latitude": 30.26715,
            "longitude": -97.74306,
            "country_code": "US",
            "country": "United States",
            "admin1": "Texas",
        }
    ]
}

_ZIP_RESULT = {
    "post code": "78701",
    "country": "United States",
    "places": [
        {
            "place name": "Austin",
            "state": "Texas",
            "state abbreviation": "TX",
            "latitude": "30.2669",
            "longitude": "-97.7428",
        }
    ],
}


class Response:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    @property
    def text(self):
        return json.dumps(self._payload)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class Session:
    def __init__(self, socket_pool=None, ssl_context=None):
        pass

    def get(self, url, **kwargs):
        requested.append(url)
        if fail:
            raise OSError("fake requests: network down")
        if LIVE:
            return Response(_fetch(url))
        return Response(_canned(url))


def _canned(url):
    if "geocoding-api" in url:
        return _GEOCODE_RESULT
    if "zippopotam" in url:
        return _ZIP_RESULT
    if "/v1/forecast" in url:
        return {
            "latitude": 30.25,
            "longitude": -97.75,
            "utc_offset_seconds": utc_offset_seconds,
            "timezone": "America/Chicago",
            "current_units": {"temperature_2m": "°F"},
            "current": {"time": "2026-12-11T09:30", "interval": 900,
                        "temperature_2m": temperature_f},
        }
    raise OSError(f"fake requests: no canned response for {url}")


def _fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "on-air-simulator"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))
