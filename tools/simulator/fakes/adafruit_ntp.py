"""Fake NTP: hands back a clock the harness controls.

scenarios.py sets `fake_now` to a datetime (or None to simulate a server that
never answers), so previews can show any time of day on demand.
"""

import time as _time
from datetime import datetime, timedelta

fake_now = datetime(2026, 12, 11, 9, 40, 12)
fail = False
_started = _time.monotonic()
rate = 1.0  # wall-clock seconds per simulated second


def reset(now=None, advance=True):
    global fake_now, _started
    if now is not None:
        fake_now = now
    _started = _time.monotonic() if advance else None


class NTP:
    def __init__(self, socketpool, *, server=None, port=123, tz_offset=0,
                 socket_timeout=1.0, cache_seconds=0, **kwargs):
        self.tz_offset = tz_offset
        self.server = server

    @property
    def datetime(self):
        if fail or fake_now is None:
            raise OSError("fake NTP: no response")
        moment = fake_now
        if _started is not None:
            moment = moment + timedelta(seconds=(_time.monotonic() - _started) * rate)
        # tz_offset is applied by the real library on top of UTC; the harness
        # treats fake_now as already-local for simplicity.
        return moment.timetuple()
