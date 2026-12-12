"""Fake adafruit_requests.

By default it answers Open-Meteo / Zippopotam / 511 URLs from canned data, so
the harness runs with no network at all. Set ON_AIR_SIM_LIVE=1 to let it make
real HTTPS calls through urllib instead -- handy for checking the live API
shape. 511 needs MUNI_API_KEY and MUNI_STOP_CODE in the environment for that.
"""

import datetime
import gzip
import json
import os
import urllib.request

LIVE = os.environ.get("ON_AIR_SIM_LIVE") == "1"

# Knobs the harness pokes at.
temperature_f = 41.0
weather_code = 0             # WMO code: 0 clear, 3 overcast, 61 rain
is_day = 1
wind_mph = 6.0
gust_mph = 12.0
utc_offset_seconds = -21600  # America/Chicago in winter
fail = False
requested = []

# 511 StopMonitoring knobs: minutes until each arrival, and the LineRef each
# one carries (None means they are all "N").
DEFAULT_MUNI_MINUTES = (17.4, 34.2, 45.9)
muni_minutes = list(DEFAULT_MUNI_MINUTES)
muni_lines = None
muni_siri_wrapper = False  # the spec wraps ServiceDelivery in "Siri"; 511 does not
muni_bom = True            # 511 prefixes its JSON with a UTF-8 BOM
muni_single_visit = False  # SIRI collapses a one-element list into a bare object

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


_MUNI_NOW = "2026-12-11T17:40:00-08:00"


def _stop_monitoring():
    """A StopMonitoring response shaped like 511's, down to the BOM."""
    base = datetime.datetime.fromisoformat(_MUNI_NOW)
    visits = []
    for index, minutes in enumerate(muni_minutes):
        arrival = base + datetime.timedelta(minutes=minutes)
        line = muni_lines[index] if muni_lines else "N"
        visits.append({
            "RecordedAtTime": _MUNI_NOW,
            "MonitoringRef": os.environ.get("MUNI_STOP_CODE", "13911"),
            "MonitoredVehicleJourney": {
                "LineRef": line,
                "DirectionRef": "IB",
                "PublishedLineName": line,
                "OperatorRef": "SF",
                "DestinationName": "Caltrain/Ballpark",
                "MonitoredCall": {
                    "StopPointRef": os.environ.get("MUNI_STOP_CODE", "13911"),
                    "StopPointName": "Carl St & Cole St",
                    "AimedArrivalTime": _MUNI_NOW,
                    "ExpectedArrivalTime": arrival.isoformat(),
                    "AimedDepartureTime": _MUNI_NOW,
                    "ExpectedDepartureTime": arrival.isoformat(),
                },
            },
        })
    delivery = {
        "ResponseTimestamp": _MUNI_NOW,
        "ProducerRef": "SF",
        "Status": "true",
        "StopMonitoringDelivery": {
            "version": "1.4",
            "ResponseTimestamp": _MUNI_NOW,
            "MonitoredStopVisit": visits[0] if (muni_single_visit and visits) else visits,
        },
    }
    service = {"ServiceDelivery": delivery}
    return {"Siri": service} if muni_siri_wrapper else service


class Response:
    def __init__(self, payload, status_code=200, bom=False):
        self._payload = payload
        self.status_code = status_code
        self._bom = bom

    def json(self):
        return self._payload

    @property
    def text(self):
        return ("\ufeff" if self._bom else "") + json.dumps(self._payload)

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
        if "StopMonitoring" in url:
            return Response(_stop_monitoring(), bom=muni_bom)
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
            "current_units": {"temperature_2m": "°F", "weather_code": "wmo code",
                              "is_day": "", "wind_speed_10m": "mp/h",
                              "wind_gusts_10m": "mp/h"},
            "current": {"time": "2026-12-11T09:30", "interval": 900,
                        "temperature_2m": temperature_f,
                        "weather_code": weather_code, "is_day": is_day,
                        "wind_speed_10m": wind_mph, "wind_gusts_10m": gust_mph},
        }
    raise OSError(f"fake requests: no canned response for {url}")


def _fetch(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "on-air-simulator", "Accept-Encoding": "identity"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    # utf-8-sig drops 511's byte order mark; Open-Meteo has none to drop.
    return json.loads(body.decode("utf-8-sig"))
