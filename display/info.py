import time

_CLOCK_POLL = 2          # seconds between clock reads (cheap, cached by adafruit_ntp)
_WEATHER_INTERVAL = 600  # 10 minutes between successful temperature fetches
_WEATHER_RETRY = 60      # back off to a minute after a failure
_STALE_AFTER = 1800      # keep showing the last reading for half an hour of failures

# 511 allows 60 requests an hour per token, shared across every endpoint, so a
# successful fetch every 90s (40/hour) leaves room for the odd retry. The
# countdown is re-rendered far more often than that, straight from the clock.
_MUNI_INTERVAL = 90
_MUNI_RETRY = 120
_MUNI_RENDER = 5
_MUNI_STALE_AFTER = 600  # a run of failures this long clears the departures


class Info:
    """Keeps the clock, temperature and transit countdown current."""

    def __init__(self, display, clock, weather, muni=None):
        self._display = display
        self._clock = clock
        self._weather = weather
        self._muni = muni
        self._next_weather = 0.0
        self._next_clock = 0.0
        self._next_muni = 0.0
        self._next_muni_render = 0.0
        self._last_weather_ok = None
        self._last_muni_ok = None

    def start(self) -> None:
        """First pass, blocking: weather first, since it supplies the UTC offset."""
        self._update_weather()
        self._update_clock()
        self._update_muni()

    def tick(self) -> None:
        now = time.monotonic()
        if now >= self._next_weather:
            self._update_weather()
        if now >= self._next_clock:
            self._update_clock()
        if self._muni is None or not self._muni.configured:
            return
        if now >= self._next_muni:
            self._update_muni()
        elif now >= self._next_muni_render:
            self._render_muni()

    def _update_weather(self) -> None:
        if not self._weather.configured:
            self._next_weather = time.monotonic() + 3600
            return

        if self._weather.update():
            now = time.monotonic()
            self._last_weather_ok = now
            if self._weather.utc_offset_hours is not None:
                self._clock.set_tz_offset(self._weather.utc_offset_hours)
            self._display.set_temperature(self._weather.temp_f, self._weather.icon)
            self._next_weather = now + _WEATHER_INTERVAL
            return

        # A failed fetch leaves the last reading up for a while rather than
        # blinking the temperature off every time the wifi hiccups.
        now = time.monotonic()
        if self._last_weather_ok is None or now - self._last_weather_ok > _STALE_AFTER:
            self._display.set_temperature(None)
        self._next_weather = now + _WEATHER_RETRY

    def _update_muni(self) -> None:
        if self._muni is None:
            return
        if not self._muni.configured:
            self._next_muni = time.monotonic() + 3600
            return

        if self._muni.update():
            self._last_muni_ok = time.monotonic()
            self._next_muni = self._last_muni_ok + _MUNI_INTERVAL
        else:
            # Departures age themselves, so a short outage needs no special
            # handling; a long one means the numbers are guesses, so drop them.
            now = time.monotonic()
            if self._last_muni_ok is None or now - self._last_muni_ok > _MUNI_STALE_AFTER:
                self._muni.forget()
            self._next_muni = now + _MUNI_RETRY
        self._render_muni()

    def _render_muni(self) -> None:
        self._display.set_transit(self._muni.text())
        self._next_muni_render = time.monotonic() + _MUNI_RENDER

    def _update_clock(self) -> None:
        self._display.set_time(self._clock.text())
        self._next_clock = time.monotonic() + _CLOCK_POLL
