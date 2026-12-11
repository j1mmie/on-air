#!/usr/bin/env python3
"""Runs the display code on a laptop and checks it behaves.

    python tools/simulator/selftest.py

Covers clock formatting, the weather/location lookups, the stale-reading
policy, the pixel layout (nothing clipped, nothing overlapping), and one
end-to-end boot of code.py with /on and /off requests.
"""

import importlib.util
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402

harness.install()

import adafruit_ntp  # noqa: E402
import adafruit_requests  # noqa: E402
import framebufferio  # noqa: E402
import socketpool  # noqa: E402
import wifi  # noqa: E402

failures = []


def check(name, condition, detail=""):
    status = "ok  " if condition else "FAIL"
    print(f"  [{status}] {name}{(' - ' + detail) if detail and not condition else ''}")
    if not condition:
        failures.append(name)


def lit_rows(pixels, width=64, height=32):
    return {
        y: [x for x in range(width) if any(pixels[y * width + x])]
        for y in range(height)
        if any(any(pixels[y * width + x]) for x in range(width))
    }


def test_clock():
    print("clock")
    from clock import Clock

    clock = Clock(socketpool.SocketPool())
    cases = [
        (datetime(2026, 12, 11, 9, 40), "9:40"),
        (datetime(2026, 12, 11, 0, 5), "12:05"),
        (datetime(2026, 12, 11, 12, 0), "12:00"),
        (datetime(2026, 12, 11, 13, 7), "1:07"),
        (datetime(2026, 12, 11, 23, 59), "11:59"),
    ]
    for moment, expected in cases:
        adafruit_ntp.reset(moment, advance=False)
        got = clock.text()
        check(f"{moment.strftime('%H:%M')} renders as {expected}", got == expected, got)

    adafruit_ntp.reset(datetime(2026, 12, 11, 9, 40), advance=False)
    synced = Clock(socketpool.SocketPool())
    check("syncs once", synced.text() == "9:40")
    adafruit_ntp.fail = True
    check("a synced clock coasts through an NTP outage", synced.text() == "9:40")

    cold = Clock(socketpool.SocketPool())
    check("a clock that never synced shows --:--", cold.text() == "--:--")
    check("a clock that never synced is not 'synced'", cold.synced is False)

    before = time.monotonic()
    cold.text(); cold.text(); cold.text()
    check("a failing server is not retried every tick", time.monotonic() - before < 0.5)

    adafruit_ntp.fail = False
    check("backoff holds until it expires", cold.text() == "--:--")
    cold._retry_at = 0
    check("it recovers once the backoff expires", cold.text() == "9:40")
    adafruit_ntp.reset(datetime(2026, 12, 11, 9, 40), advance=False)


def test_weather():
    print("weather")
    from weather import Weather

    session = adafruit_requests.Session()
    adafruit_requests.temperature_f = 41.4
    adafruit_requests.utc_offset_seconds = -21600

    import os

    os.environ.pop("LATITUDE", None)
    os.environ.pop("LONGITUDE", None)

    os.environ["LOCATION"] = "78701"
    zip_weather = Weather(session)
    check("ZIP lookup", zip_weather.update() and abs(zip_weather.temp_f - 41.4) < 0.01)
    check("ZIP names the place", "Austin" in (zip_weather.place or ""), zip_weather.place)
    check("UTC offset comes back in hours", zip_weather.utc_offset_hours == -6.0)

    os.environ["LOCATION"] = "Austin, Texas"
    city = Weather(session)
    check("city lookup", city.update())
    check("city names the place", "Texas" in (city.place or ""), city.place)

    os.environ.pop("LOCATION")
    os.environ["LATITUDE"] = "30.2672"
    os.environ["LONGITUDE"] = "-97.7431"
    coords = Weather(session)
    check("lat/lon counts as configured", coords.configured)
    check("lat/lon lookup", coords.update())

    adafruit_requests.fail = True
    broken = Weather(session)
    check("network failure is survivable", broken.update() is False)
    adafruit_requests.fail = False

    os.environ.pop("LATITUDE")
    os.environ.pop("LONGITUDE")
    os.environ["LOCATION"] = "78701"


def test_stale_policy():
    print("stale readings")
    from clock import Clock
    from info import Info

    class FakeDisplay:
        def __init__(self):
            self.temps = []

        def set_temperature(self, value):
            self.temps.append(value)

        def set_time(self, text):
            pass

    from weather import Weather

    display = FakeDisplay()
    info = Info(display, Clock(socketpool.SocketPool()), Weather(adafruit_requests.Session()))
    info.start()
    check("first fetch shows a temperature", display.temps[-1] is not None)

    adafruit_requests.fail = True
    info._next_weather = 0
    info.tick()
    check("a single failure keeps the last reading", display.temps[-1] is not None)

    info._last_weather_ok = time.monotonic() - 7200
    info._next_weather = 0
    info.tick()
    check("hours of failure blanks the reading", display.temps[-1] is None)
    adafruit_requests.fail = False


def strip_of(pixels, width=64, rows=range(0, 7)):
    return [pixels[y * width + x] for y in rows for x in range(width)]


def test_layout():
    print("layout")
    rig = harness.Rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    rig.display.set_time("12:38")
    rig.display.set_temperature(104)

    idle_pixels = rig.renderer.pixels(rig.root_group)
    rows = lit_rows(idle_pixels)
    xs = [x for row in rows.values() for x in row]
    check("idle: nothing clipped horizontally", 0 <= min(xs) and max(xs) <= 63,
          f"{min(xs)}..{max(xs)}")

    strip = [y for y in rows if y <= 6]
    check("idle: readings sit in the top strip", strip and max(strip) <= 5, str(strip))
    corners = [x for y in strip for x in rows[y]]
    check("idle: time left, temperature right", min(corners) <= 2 and max(corners) >= 60,
          f"{min(corners)}..{max(corners)}")

    below = {y: row for y, row in rows.items() if y > 6}
    check("idle: status pixel is alone in the bottom-left",
          below == {31: [2]}, str(below))

    rig.display.refresh(True, ["jimmie"])
    on_air_pixels = rig.renderer.pixels(rig.root_group)
    check("the strip is identical on air and idle",
          strip_of(idle_pixels) == strip_of(on_air_pixels))

    rows = lit_rows(on_air_pixels)
    badge = [y for y in rows if 8 <= y <= 22]
    names = [y for y in rows if y >= 23]
    check("on air: badge sits below the strip", bool(badge), str(sorted(rows)))
    check("on air: names below the badge, clear of the last row",
          names and max(names) <= 30, str(names))
    check("on air: status pixel is hidden", 31 not in rows)

    rig.display.set_temperature(None)
    rows = lit_rows(rig.renderer.pixels(rig.root_group))
    check("on air: blank temperature leaves the clock", any(y <= 6 for y in rows))

    rig.display.connecting()
    rig.display.start_countdown(60)
    rows = lit_rows(rig.renderer.pixels(rig.root_group))
    check("connecting: progress dots stay out of the strip's way",
          max(x for x in rows.get(31, [])) >= 4 and all(y <= 6 or y == 31 for y in rows),
          str(sorted(rows)))


def test_end_to_end():
    print("end to end (code.py)")
    frames = []
    framebufferio.set_refresh_hook(lambda group: frames.append(group))

    adafruit_ntp.reset(datetime(2026, 12, 11, 9, 40), advance=False)
    wifi.radio.connected = False

    spec = importlib.util.spec_from_file_location(
        "on_air_code", str(harness.DISPLAY_DIR / "code.py")
    )
    module = importlib.util.module_from_spec(spec)

    error = []

    def run():
        try:
            spec.loader.exec_module(module)
        except BaseException as exc:  # the main loop never returns on its own
            error.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    import adafruit_httpserver

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and adafruit_httpserver.Server.instance is None:
        time.sleep(0.05)

    server = adafruit_httpserver.Server.instance
    check("code.py boots and starts a server", server is not None and server.started)
    if server is None:
        print(f"    {error}")
        return

    from renderer import Renderer

    renderer = Renderer()
    time.sleep(0.5)

    def snapshot():
        return lit_rows(renderer.pixels(module.display._display.root_group))

    idle = snapshot()
    check("idle screen shows the clock", any(y <= 6 and min(idle[y]) <= 2 for y in idle))
    check("idle screen shows a temperature",
          any(y <= 6 and max(idle[y]) >= 60 for y in idle))

    server.call("/on", name="jimmie")
    time.sleep(0.2)
    live = snapshot()
    check("/on lights the badge", any(8 <= y <= 20 for y in live))
    check("/on keeps the readings in the top strip", any(y <= 5 for y in live))
    check("/on is recorded in state", module.state.active() == ["jimmie"])

    server.call("/off", name="jimmie")
    time.sleep(0.2)
    check("/off clears state", module.state.active() == [])
    back = snapshot()
    check("/off clears the badge but keeps the readings",
          any(y <= 6 for y in back) and not any(8 <= y <= 25 for y in back),
          str(sorted(back)))
    check("the loop is still running", thread.is_alive() and not error, str(error))


def main():
    test_clock()
    test_weather()
    test_stale_policy()
    test_layout()
    test_end_to_end()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
