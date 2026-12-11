import json
import time

# 511 SF Bay Open Data: one free token covers every Bay Area operator, Muni
# included. Request one at https://511.org/open-data/token - it arrives by
# email, no account needed.
#
# Stop codes are the 5-digit numbers on the stop poles, and each direction has
# its own code, so one code means one direction. Carl St & Cole St inbound
# (toward Caltrain/Ballpark) is 13911; the outbound platform across the street
# is 13909.
_STOP_MONITORING = "https://api.511.org/transit/StopMonitoring"

_TIMEOUT = 15
_MAX_DEPARTURES = 3   # four entries would overflow the 64px panel
_JUST_MISSED = 45     # seconds past due before a departure is dropped


class Muni:
    """Minutes until the next few departures from one 511 stop code.

    `update()` asks 511 how long each arrival is away *according to 511's own
    clock*, by subtracting the response's ResponseTimestamp from each
    ExpectedArrivalTime. Nothing here depends on the device clock being right,
    and `minutes()` keeps counting down off time.monotonic() between fetches,
    so the panel stays honest without burning the hourly request budget.
    """

    def __init__(self, session, api_key=None, stop_code=None, lines=None,
                 label=None, agency="SF"):
        self._session = session
        self._api_key = (api_key or "").strip()
        self._stop_code = str(stop_code or "").strip()
        self._agency = str(agency or "SF").strip() or "SF"
        self._lines = _split(lines)
        self._label = (label or "").strip() or (self._lines[0] if self._lines else "")
        self._waits = []        # seconds until each departure, as of _fetched_at
        self._fetched_at = None

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._stop_code)

    def update(self) -> bool:
        """Fetch the stop. Returns True if the departure list is fresh."""
        if not self.configured:
            return False
        url = (
            f"{_STOP_MONITORING}?api_key={self._api_key}"
            f"&agency={self._agency}&stopCode={self._stop_code}&format=json"
        )
        try:
            delivery = _delivery(self._get_json(url))
            now = _epoch(delivery.get("ResponseTimestamp"))
            if now is None:
                raise ValueError("response has no ResponseTimestamp")

            waits = []
            for visit in _visits(delivery):
                journey = visit.get("MonitoredVehicleJourney") or {}
                if not self._wanted(journey.get("LineRef")):
                    continue
                call = journey.get("MonitoredCall") or {}
                when = _epoch(
                    call.get("ExpectedArrivalTime")
                    or call.get("ExpectedDepartureTime")
                    or call.get("AimedArrivalTime")
                )
                if when is None:
                    continue
                wait = when - now
                if wait > -_JUST_MISSED:
                    waits.append(wait if wait > 0 else 0)

            waits.sort()
            self._waits = waits[:_MAX_DEPARTURES]
            self._fetched_at = time.monotonic()
            print(f"MUNI: {self._stop_code} -> {self.minutes()}")
            return True
        except Exception as e:
            print(f"Muni error: {e}")
            return False

    def forget(self) -> None:
        """Drop the departures, e.g. after a long run of failed fetches."""
        self._waits = []
        self._fetched_at = None

    def minutes(self) -> list:
        """Whole minutes until each departure, counted down since the fetch."""
        if self._fetched_at is None:
            return []
        elapsed = time.monotonic() - self._fetched_at
        out = []
        for wait in self._waits:
            left = wait - elapsed
            if left <= -_JUST_MISSED:
                continue   # it left while we were waiting for the next fetch
            out.append(int(left // 60) if left > 0 else 0)
        return out

    def text(self) -> str:
        """'N: 17, 34, 45m', or '' when there is nothing to show."""
        minutes = self.minutes()
        if not minutes:
            return ""
        body = ", ".join(str(m) for m in minutes) + "m"
        return f"{self._label}: {body}" if self._label else body

    def _wanted(self, line_ref) -> bool:
        if not self._lines:
            return True
        return str(line_ref or "").strip().upper() in self._lines

    def _get_json(self, url):
        # 511 serves gzip to anyone who asks for it and adafruit_requests
        # cannot inflate it, so ask for plain bytes. The body also starts with
        # a UTF-8 BOM, which json.load() on the raw socket chokes on - hence
        # .text and the strip, rather than response.json().
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        with self._session.get(url, headers=headers, timeout=_TIMEOUT) as response:
            body = response.text
        return json.loads(body.lstrip("﻿ \t\r\n"))


def _delivery(data):
    """511 answers with ServiceDelivery at the top level; the SIRI spec wraps
    it in 'Siri'. Accept either."""
    delivery = data.get("ServiceDelivery")
    if delivery is None:
        delivery = (data.get("Siri") or {}).get("ServiceDelivery")
    if delivery is None:
        raise ValueError("response has no ServiceDelivery")
    return delivery


def _visits(delivery) -> list:
    visits = []
    for group in _as_list(delivery.get("StopMonitoringDelivery")):
        visits.extend(_as_list(group.get("MonitoredStopVisit")))
    return visits


def _as_list(value) -> list:
    """SIRI collapses a one-element list into a bare object."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _split(value) -> list:
    return [part.strip().upper() for part in str(value or "").split(",") if part.strip()]


_MONTH_DAYS = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)


def _epoch(text):
    """RFC3339 ('2026-12-11T17:40:00-08:00') to seconds since the Unix epoch.

    time.mktime() is not reliably available with a timezone on CircuitPython,
    and all we need is the gap between two of these, so do the arithmetic here.
    """
    if not text:
        return None
    try:
        year, month, day = int(text[0:4]), int(text[5:7]), int(text[8:10])
        hour, minute, second = int(text[11:13]), int(text[14:16]), int(text[17:19])
    except (ValueError, IndexError):
        return None
    if not 1 <= month <= 12:
        return None
    days = (
        365 * (year - 1970)
        + (year - 1969) // 4
        - (year - 1901) // 100
        + (year - 1601) // 400
        + _MONTH_DAYS[month - 1]
        + (day - 1)
        + (1 if month > 2 and _is_leap(year) else 0)
    )
    return days * 86400 + hour * 3600 + minute * 60 + second - _utc_offset(text[19:])


def _is_leap(year) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _utc_offset(tail) -> int:
    """Seconds to subtract for the trailing 'Z' / '+HH:MM' / '-HH:MM'."""
    for index, char in enumerate(tail):
        if char in "Zz":
            return 0
        if char in "+-":
            digits = tail[index + 1:].replace(":", "")
            if len(digits) < 4:
                return 0
            sign = -1 if char == "-" else 1
            return sign * (int(digits[0:2]) * 3600 + int(digits[2:4]) * 60)
    return 0
