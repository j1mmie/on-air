import time

try:
    import adafruit_ntp
except ImportError:
    adafruit_ntp = None

# adafruit_ntp extrapolates from time.monotonic_ns() between syncs, so reading
# .datetime only touches the network once per cache window.
_CACHE_SECONDS = 3600
_RETRY_SECONDS = 60
_SERVERS = ("0.adafruit.pool.ntp.org", "1.adafruit.pool.ntp.org", "time.cloudflare.com")


class Clock:
    """Wall-clock time from NTP, formatted the American way: 9:40am, 12:05pm.

    Once it has heard from a server it keeps running off time.monotonic(), so
    losing the network stops the clock updating, not the clock itself.
    """

    def __init__(self, pool, tz_offset=0):
        self._pool = pool
        self._tz = to_float(tz_offset, 0.0)
        self._ntp = None
        self._anchor = None   # (epoch seconds, monotonic when we learned it)
        self._retry_at = 0.0
        self._synced = False

    def set_tz_offset(self, hours) -> None:
        hours = to_float(hours, self._tz)
        if hours == self._tz:
            return
        self._tz = hours
        self._ntp = None      # rebuilt on the next read, with the new offset
        self._anchor = None   # the old anchor was in the old timezone
        self._retry_at = 0.0

    def struct_time(self):
        """Local struct_time, or None if we have never heard back from a server."""
        now = time.monotonic()
        if adafruit_ntp is not None and now >= self._retry_at:
            value = self._read(now)
            if value is not None:
                return value
        return self._extrapolate(now)

    def _read(self, now):
        if self._ntp is None:
            self._ntp = adafruit_ntp.NTP(
                self._pool,
                server=_SERVERS,
                tz_offset=self._tz,
                socket_timeout=3,
                cache_seconds=_CACHE_SECONDS,
            )
        try:
            value = self._ntp.datetime
            self._synced = True
            try:
                self._anchor = (time.mktime(value), now)
            except Exception:
                self._anchor = None
            return value
        except Exception as e:
            # Back off: without this, an unreachable server blocks the main
            # loop for the socket timeout on every pass.
            print(f"NTP error: {e}")
            self._ntp = None
            self._retry_at = now + _RETRY_SECONDS
            return None

    def _extrapolate(self, now):
        if self._anchor is None:
            return None
        epoch, measured_at = self._anchor
        try:
            return time.localtime(epoch + int(now - measured_at))
        except Exception:
            return None

    @property
    def synced(self) -> bool:
        return self._synced

    def text(self) -> str:
        """'9:40am' in 12-hour time, or '--:--' before the first sync."""
        now = self.struct_time()
        if now is None:
            return "--:--"
        hour = now.tm_hour % 12 or 12
        suffix = "am" if now.tm_hour < 12 else "pm"
        return f"{hour}:{now.tm_min:02d}{suffix}"


def to_float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
