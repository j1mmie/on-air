#!/usr/bin/env python3
"""Runs the display code on a laptop and checks it behaves.

    python tools/simulator/selftest.py

Covers clock formatting, the weather/location lookups, the stale-reading
policy, the 511 departure parsing and countdown, the pixel layout (nothing
clipped, nothing overlapping), and one end-to-end boot of code.py with /on and
/off requests.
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
        (datetime(2026, 12, 11, 9, 40), "9:40am"),
        (datetime(2026, 12, 11, 0, 5), "12:05am"),
        (datetime(2026, 12, 11, 12, 0), "12:00pm"),
        (datetime(2026, 12, 11, 13, 7), "1:07pm"),
        (datetime(2026, 12, 11, 23, 59), "11:59pm"),
    ]
    for moment, expected in cases:
        adafruit_ntp.reset(moment, advance=False)
        got = clock.text()
        check(f"{moment.strftime('%H:%M')} renders as {expected}", got == expected, got)

    adafruit_ntp.reset(datetime(2026, 12, 11, 9, 40), advance=False)
    synced = Clock(socketpool.SocketPool())
    check("syncs once", synced.text() == "9:40am")
    adafruit_ntp.fail = True
    check("a synced clock coasts through an NTP outage", synced.text() == "9:40am")

    cold = Clock(socketpool.SocketPool())
    check("a clock that never synced shows --:--", cold.text() == "--:--")
    check("a clock that never synced is not 'synced'", cold.synced is False)

    before = time.monotonic()
    cold.text(); cold.text(); cold.text()
    check("a failing server is not retried every tick", time.monotonic() - before < 0.5)

    adafruit_ntp.fail = False
    check("backoff holds until it expires", cold.text() == "--:--")
    cold._retry_at = 0
    check("it recovers once the backoff expires", cold.text() == "9:40am")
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

    from weather import _icon

    for code, day, expected in [
        (0, 1, "sun"), (1, 1, "sun"), (0, 0, "moon"), (2, 1, "cloud"), (3, 0, "cloud"),
        (45, 1, "cloud"), (53, 1, "rain"), (61, 1, "rain"), (67, 0, "rain"),
        (73, 1, "cloud"), (81, 1, "rain"), (95, 1, "rain"), (None, 1, None),
    ]:
        got = _icon(code, day)
        check(f"weather code {code} ({'day' if day else 'night'}) shows {expected}",
              got == expected, str(got))

    for code, wind, gust, expected in [
        (0, 19.9, 34.9, "sun"), (0, 20, 25, "wind"), (3, 12, 35, "wind"),
        (0, None, 40, "wind"), (61, 30, 50, "rain"), (95, 30, 50, "rain"),
        (None, 25, None, "wind"), (2, "bad", None, "cloud"),
    ]:
        got = _icon(code, 1, wind, gust)
        check(f"code {code}, wind {wind} gusting {gust} shows {expected}",
              got == expected, str(got))

    adafruit_requests.weather_code = 61
    rainy = Weather(session)
    check("the weather code comes back as an icon", rainy.update() and rainy.icon == "rain",
          str(rainy.icon))
    adafruit_requests.weather_code = 0

    adafruit_requests.wind_mph, adafruit_requests.gust_mph = 22.0, 31.0
    windy = Weather(session)
    check("wind speed comes back as the wind icon", windy.update() and windy.icon == "wind",
          str(windy.icon))
    adafruit_requests.wind_mph, adafruit_requests.gust_mph = 6.0, 12.0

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

        def set_temperature(self, value, icon=None):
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


def test_muni():
    print("muni departures")
    from muni import Muni, _epoch

    check("RFC3339 parses to epoch seconds",
          _epoch("2026-12-11T17:40:00-08:00") == 1797039600,
          str(_epoch("2026-12-11T17:40:00-08:00")))
    check("the UTC offset is applied",
          _epoch("2026-12-12T01:40:00Z") == _epoch("2026-12-11T17:40:00-08:00"))
    check("leap years land on the right day",
          _epoch("2024-03-01T00:00:00Z") - _epoch("2024-02-29T00:00:00Z") == 86400)
    check("fractional seconds do not derail the offset",
          _epoch("2026-12-11T17:40:00.123-08:00") == 1797039600)
    check("junk is rejected, not guessed at", _epoch("tomorrow") is None)
    check("an empty timestamp is rejected", _epoch(None) is None)

    session = adafruit_requests.Session()
    adafruit_requests.muni_minutes = [17.4, 34.2, 45.9]
    adafruit_requests.muni_lines = None
    adafruit_requests.muni_siri_wrapper = False
    adafruit_requests.muni_single_visit = False

    check("no token means not configured",
          Muni(session, stop_code="13911").configured is False)
    check("no stop code means not configured",
          Muni(session, api_key="k").configured is False)

    muni = Muni(session, api_key="k", stop_code="13911", lines="N,NBUS,NOWL")
    check("a stop fetch succeeds", muni.update())
    check("minutes count down from 511's own clock, floored",
          muni.minutes() == [17, 34, 45], str(muni.minutes()))
    check("the row reads as asked", muni.text() == "N: 17, 34, 45m", muni.text())
    check("the label defaults to the first line", muni.text().startswith("N: "))

    # The countdown has to keep running between fetches, off the local clock.
    muni._fetched_at -= 300
    check("departures age without refetching", muni.minutes() == [12, 29, 40],
          str(muni.minutes()))
    muni._fetched_at -= 900
    check("the countdown keeps shrinking", muni.minutes() == [14, 25],
          str(muni.minutes()))
    muni._fetched_at -= 900
    check("departures that have been and gone drop off", muni.minutes() == [10],
          str(muni.minutes()))
    muni._fetched_at -= 3600
    check("an empty list blanks the row", muni.text() == "")

    # Under a minute away would read as 0, which tells nobody anything.
    adafruit_requests.muni_minutes = [0.5, 17.4]
    soon = Muni(session, api_key="k", stop_code="13911")
    check("a departure under a minute away is never fetched as 0",
          soon.update() and soon.minutes() == [17], str(soon.minutes()))
    soon._fetched_at -= 990
    check("a departure counting down past a minute drops off, not to 0",
          soon.minutes() == [], str(soon.minutes()))
    adafruit_requests.muni_minutes = [17.4, 34.2, 45.9]

    adafruit_requests.muni_siri_wrapper = True
    wrapped = Muni(session, api_key="k", stop_code="13911")
    check("the spec's Siri wrapper is accepted too",
          wrapped.update() and wrapped.minutes() == [17, 34, 45])
    adafruit_requests.muni_siri_wrapper = False

    adafruit_requests.muni_single_visit = True
    single = Muni(session, api_key="k", stop_code="13911")
    check("a lone visit arriving as a bare object is handled",
          single.update() and single.minutes() == [17], str(single.minutes()))
    adafruit_requests.muni_single_visit = False

    adafruit_requests.muni_lines = ["N", "6", "43"]
    filtered = Muni(session, api_key="k", stop_code="13911", lines="N")
    check("other lines at the stop are ignored",
          filtered.update() and filtered.minutes() == [17], str(filtered.minutes()))
    everything = Muni(session, api_key="k", stop_code="13911", lines="")
    check("a blank line filter counts everything",
          everything.update() and len(everything.minutes()) == 3)
    check("with no filter there is no label", everything.text().startswith("17"),
          everything.text())
    adafruit_requests.muni_lines = None

    labelled = Muni(session, api_key="k", stop_code="13911", lines="N", label="NJ")
    labelled.update()
    check("an explicit label wins", labelled.text().startswith("NJ: "), labelled.text())

    adafruit_requests.fail = True
    broken = Muni(session, api_key="k", stop_code="13911")
    check("a network failure is survivable", broken.update() is False)
    check("and leaves nothing on the row", broken.text() == "")
    adafruit_requests.fail = False

    print("muni on the panel")
    rig = harness.Rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    rig.display.set_transit("N: 17, 34, 45m")
    rows = lit_rows(rig.renderer.pixels(rig.root_group))
    row_xs = [x for y, row in rows.items() if 23 <= y <= 30 for x in row]
    check("the countdown fits the panel", row_xs and max(row_xs) <= 63,
          f"max x {max(row_xs) if row_xs else '-'}")
    check("it starts one pixel from the left edge", row_xs and min(row_xs) == 1,
          f"min x {min(row_xs) if row_xs else '-'}")
    countdown = [y for y in rows if 23 <= y <= 30]
    check("its letters sit on rows 26-30, 1px above the bottom edge",
          countdown and min(countdown) == 26 and max(countdown) == 30, str(sorted(rows)))
    check("only its commas reach the last row, clear of the status pixel",
          61 in rows.get(31, []) and all(x < 58 for x in rows.get(31, []) if x != 61),
          str(rows.get(31)))

    rig.display.refresh(True, ["jimmie"])
    on_air = lit_rows(rig.renderer.pixels(rig.root_group))
    check("the names take the row back when someone is on air",
          all(y <= 6 or y >= 8 for y in on_air) and 61 not in on_air.get(31, []))
    names_xs = [x for y, row in on_air.items() if y >= 23 for x in row]
    check("and the countdown is not drawn underneath them",
          names_xs and max(names_xs) - min(names_xs) < 40,
          f"{min(names_xs) if names_xs else '-'}..{max(names_xs) if names_xs else '-'}")

    rig.display.refresh(False, [])
    back = lit_rows(rig.renderer.pixels(rig.root_group))
    check("going idle brings the countdown back",
          any(23 <= y <= 30 for y in back), str(sorted(back)))
    rig.display.set_transit("")
    blanked = lit_rows(rig.renderer.pixels(rig.root_group))
    check("an empty countdown leaves the row clear",
          not any(23 <= y <= 30 for y in blanked), str(sorted(blanked)))


def test_muni_stale_policy():
    print("stale departures")
    from clock import Clock
    from info import Info
    from muni import Muni
    from weather import Weather

    class FakeDisplay:
        def __init__(self):
            self.transit = []

        def set_temperature(self, value, icon=None):
            pass

        def set_time(self, text):
            pass

        def set_transit(self, text):
            self.transit.append(text)

    adafruit_requests.muni_minutes = [17.4, 34.2, 45.9]
    display = FakeDisplay()
    session = adafruit_requests.Session()
    info = Info(display, Clock(socketpool.SocketPool()), Weather(session),
                Muni(session, api_key="k", stop_code="13911", lines="N"))
    info.start()
    check("the first fetch reaches the display",
          display.transit[-1] == "N: 17, 34, 45m", str(display.transit[-1]))

    adafruit_requests.fail = True
    info._next_muni = 0
    info.tick()
    check("a single failure keeps the countdown",
          display.transit[-1].startswith("N: "), str(display.transit[-1]))

    info._last_muni_ok = time.monotonic() - 1200
    info._next_muni = 0
    info.tick()
    check("a long outage clears it", display.transit[-1] == "", str(display.transit[-1]))
    adafruit_requests.fail = False

    unconfigured = Info(display, Clock(socketpool.SocketPool()), Weather(session),
                        Muni(session))
    before = len(display.transit)
    unconfigured.start()
    unconfigured.tick()
    check("an unconfigured stop is left alone", len(display.transit) == before)


def strip_of(pixels, width=64, rows=range(0, 7)):
    return [pixels[y * width + x] for y in rows for x in range(width)]


def test_layout():
    print("layout")
    rig = harness.Rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    rig.display.set_time("12:38pm")
    rig.display.set_temperature(104)

    idle_pixels = rig.renderer.pixels(rig.root_group)
    rows = lit_rows(idle_pixels)
    xs = [x for row in rows.values() for x in row]
    check("idle: nothing clipped horizontally", 0 <= min(xs) and max(xs) <= 63,
          f"{min(xs)}..{max(xs)}")

    strip = [y for y in rows if y <= 6]
    check("idle: readings sit in the top strip", strip and max(strip) <= 6, str(strip))

    def ink_rows(pixels, columns):
        return sorted({y for y in range(8) for x in columns if any(pixels[y * 64 + x])})

    for time_text in ("9:40am", "12:38pm", "1:07pm", "11:59am", "10:05pm"):
        rig.display.set_time(time_text)
        clock = ink_rows(rig.renderer.pixels(rig.root_group), range(0, 32))
        expected = list(range(1, 7 if "p" in time_text else 6))
        check(f"{time_text}: digits on rows 1-5, 1px below the top edge",
              clock == expected, str(clock))
    rig.display.set_time("--:--")
    dashes = ink_rows(rig.renderer.pixels(rig.root_group), range(0, 32))
    check("--:-- sits on the same baseline", dashes and min(dashes) >= 1 and max(dashes) <= 5,
          str(dashes))
    rig.display.set_time("12:38pm")
    for temp in (104, 58, 7, -5):
        rig.display.set_temperature(temp)
        reading = ink_rows(rig.renderer.pixels(rig.root_group), range(32, 64))
        check(f"{temp}: digits on rows 1-5", reading == [1, 2, 3, 4, 5], str(reading))
    rig.display.set_temperature(104)
    corners = [x for y in strip for x in rows[y]]
    check("idle: time and temperature each sit 1px in from their edge",
          min(corners) == 1 and max(corners) == 62, f"{min(corners)}..{max(corners)}")
    for temp in (7, -5, 50):
        rig.display.set_temperature(temp)
        right = max(x for y, row in lit_rows(rig.renderer.pixels(rig.root_group)).items()
                    if y <= 6 for x in row)
        check(f"{temp}F ends 1px from the right edge", right == 62, str(right))
    rig.display.set_temperature(104)

    below = {y: row for y, row in rows.items() if y > 6}
    check("idle: status pixel is alone in the bottom-right",
          below == {31: [61]}, str(below))

    rig.display.refresh(True, ["jimmie"])
    on_air_pixels = rig.renderer.pixels(rig.root_group)
    check("the strip is identical on air and idle",
          strip_of(idle_pixels) == strip_of(on_air_pixels))

    rows = lit_rows(on_air_pixels)
    badge = [y for y in rows if 8 <= y <= 22]
    names = [y for y in rows if y >= 23]
    check("on air: badge sits below the strip", bool(badge), str(sorted(rows)))
    check("on air: names below the badge, only the j's tail on the last row",
          names and min(names) == 26 and max(names) == 31, str(names))
    check("on air: status pixel is hidden", 61 not in rows.get(31, []))
    rig.display.refresh(True, ["sam"])
    names = [y for y in lit_rows(rig.renderer.pixels(rig.root_group)) if y >= 23]
    check("on air: letters keep a 1px margin above the bottom edge",
          names and max(names) == 30, str(names))
    rig.display.refresh(True, ["jimmie"])

    rig.display.set_temperature(None)
    rows = lit_rows(rig.renderer.pixels(rig.root_group))
    check("on air: blank temperature leaves the clock", any(y <= 6 for y in rows))

    from display import ICONS

    art = dict(ICONS)
    rig.display.refresh(False, [])
    for temp, time_text in ((104, "12:38pm"), (58, "12:38pm"), (7, "9:40am")):
        rig.display.set_time(time_text)
        rig.display.set_temperature(temp)
        bare = lit_rows(rig.renderer.pixels(rig.root_group))
        for icon in art:
            rig.display.set_temperature(temp, icon)
            rows = lit_rows(rig.renderer.pixels(rig.root_group))
            added = {y: sorted(set(rows.get(y, [])) - set(bare.get(y, [])))
                     for y in range(7)}
            added_xs = [x for row in added.values() for x in row]
            time_end = max(x for y in range(7) for x in bare.get(y, []) if x < 32)
            temp_start = min(x for y in range(7) for x in bare.get(y, []) if x >= 32)
            where = f"{icon} at {temp}F"
            check(f"{where}: drawn in the strip", bool(added_xs)
                  and all(y <= 6 for y, row in added.items() if row)
                  and set(rows) - set(range(7)) == set(bare) - set(range(7)), str(added))
            if not added_xs:
                continue
            padding = min(len(row) - len(row.rstrip(".")) for row in art[icon])
            check(f"{where}: {2 + padding}px clear of the temperature",
                  temp_start - max(added_xs) == 3 + padding,
                  f"{max(added_xs)} vs {temp_start}")
            check(f"{where}: clear of the clock",
                  min(added_xs) - time_end >= 3, f"{time_end} vs {min(added_xs)}")
    rig.display.set_temperature(None, "sun")
    rows = lit_rows(rig.renderer.pixels(rig.root_group))
    check("a blank temperature hides the icon too",
          not any(x >= 32 for y in range(7) for x in rows.get(y, [])), str(rows))
    rig.display.set_temperature(58)
    bare = rig.renderer.pixels(rig.root_group)
    rig.display.set_temperature(58, "tornado")
    check("an unknown icon name draws nothing", rig.renderer.pixels(rig.root_group) == bare)

    rig.display.connecting()
    rig.display.start_countdown(60)
    rows = lit_rows(rig.renderer.pixels(rig.root_group))
    check("connecting: progress dots stay out of the strip's way",
          max(x for x in rows.get(31, [])) >= 4 and all(y <= 6 or y == 31 for y in rows),
          str(sorted(rows)))


def test_status_pixel():
    print("status pixel")
    real_monotonic = time.monotonic
    skew = [0.0]
    time.monotonic = lambda: real_monotonic() + skew[0]
    try:
        rig = harness.Rig()

        def pixel():
            return rig.renderer.pixels(rig.root_group)[31 * 64 + 61]

        def later(seconds):
            skew[0] += seconds
            rig.display.tick()

        rig.display.connecting()
        later(60)
        check("amber stays lit while connecting", pixel() == (0xAA, 0x55, 0), str(pixel()))

        rig.display.server_ready()
        check("green lights when the server is up", pixel() == (0, 0xAA, 0), str(pixel()))
        later(2.5)
        check("green is still lit at 2.5s", pixel() == (0, 0xAA, 0), str(pixel()))
        later(1)
        check("green goes out after 3s", pixel() == (0, 0, 0), str(pixel()))
        rig.display.refresh(True, ["jimmie"])
        rig.display.refresh(False, [])
        check("and stays out after someone goes on and off air", pixel() == (0, 0, 0),
              str(pixel()))

        rig.display.server_ready()
        rig.display.refresh(True, ["jimmie"])
        later(5)
        rig.display.refresh(False, [])
        check("green that times out on air stays out afterwards", pixel() == (0, 0, 0),
              str(pixel()))

        rig.display.server_ready()
        rig.display.show_error()
        later(60)
        check("red stays lit", pixel() == (0xAA, 0, 0), str(pixel()))
        rig.display.refresh(True, ["jimmie"])
        rig.display.refresh(False, [])
        check("and comes back after someone goes on and off air", pixel() == (0xAA, 0, 0),
              str(pixel()))

        rig.display.connecting()
        later(60)
        check("amber after red stays lit", pixel() == (0xAA, 0x55, 0), str(pixel()))
    finally:
        time.monotonic = real_monotonic


def test_panel_steps():
    print("panel steps")
    from display import BRIGHT, DARK, ICONS

    rig = harness.Rig()
    steps = {0, DARK, BRIGHT}

    def off_step(pixels):
        return sorted({p for p in pixels if not set(p) <= steps})

    rig.display.connecting()
    rig.display.start_countdown(60)
    check("connecting: every color is a panel step",
          not off_step(rig.renderer.pixels(rig.root_group)),
          str(off_step(rig.renderer.pixels(rig.root_group))))

    rig.display.server_ready()
    rig.display.refresh(False, [])
    rig.display.set_time("12:38pm")
    rig.display.set_transit("N: 17, 34, 45m")
    for temp in (7, 58, 72, 104):
        for icon, _ in ICONS:
            rig.display.set_temperature(temp, icon)
            pixels = rig.renderer.pixels(rig.root_group)
            del pixels[31 * 64 + 61]  # the status pixel is full brightness
            where = f"off air, {icon} at {temp}F"
            check(f"{where}: every color is a panel step", not off_step(pixels),
                  str(off_step(pixels)))
            check(f"{where}: nothing brighter than DARK",
                  max(max(p) for p in pixels) == DARK, str(max(max(p) for p in pixels)))

    rig.display.refresh(True, ["jimmie"])
    pixels = rig.renderer.pixels(rig.root_group)
    check("on air: every color is a panel step", not off_step(pixels), str(off_step(pixels)))
    check("on air: the badge is at BRIGHT", (BRIGHT, BRIGHT, BRIGHT) in pixels
          and (BRIGHT, 0, 0) in pixels)

    rig.display.show_error()
    pixels = rig.renderer.pixels(rig.root_group)
    check("error: every color is a panel step", not off_step(pixels), str(off_step(pixels)))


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
    test_muni()
    test_muni_stale_policy()
    test_layout()
    test_status_pixel()
    test_panel_steps()
    test_end_to_end()
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
