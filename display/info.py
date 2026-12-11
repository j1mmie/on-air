import time

_CLOCK_POLL = 2          # seconds between clock reads (cheap, cached by adafruit_ntp)
_WEATHER_INTERVAL = 600  # 10 minutes between successful temperature fetches
_WEATHER_RETRY = 60      # back off to a minute after a failure
_STALE_AFTER = 1800      # keep showing the last reading for half an hour of failures


class Info:
    """Keeps the clock and temperature on the display current."""

    def __init__(self, display, clock, weather):
        self._display = display
        self._clock = clock
        self._weather = weather
        self._next_weather = 0.0
        self._next_clock = 0.0
        self._last_weather_ok = None

    def start(self) -> None:
        """First pass, blocking: weather first, since it supplies the UTC offset."""
        self._update_weather()
        self._update_clock()

    def tick(self) -> None:
        now = time.monotonic()
        if now >= self._next_weather:
            self._update_weather()
        if now >= self._next_clock:
            self._update_clock()

    def _update_weather(self) -> None:
        if not self._weather.configured:
            self._next_weather = time.monotonic() + 3600
            return

        if self._weather.update():
            now = time.monotonic()
            self._last_weather_ok = now
            if self._weather.utc_offset_hours is not None:
                self._clock.set_tz_offset(self._weather.utc_offset_hours)
            self._display.set_temperature(self._weather.temp_f)
            self._next_weather = now + _WEATHER_INTERVAL
            return

        # A failed fetch leaves the last reading up for a while rather than
        # blinking the temperature off every time the wifi hiccups.
        now = time.monotonic()
        if self._last_weather_ok is None or now - self._last_weather_ok > _STALE_AFTER:
            self._display.set_temperature(None)
        self._next_weather = now + _WEATHER_RETRY

    def _update_clock(self) -> None:
        self._display.set_time(self._clock.text())
        self._next_clock = time.monotonic() + _CLOCK_POLL
