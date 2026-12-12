#!/usr/bin/env python3
"""Render previews of the on-air display without touching the hardware.

    python tools/simulator/run.py                     # every scene -> previews/
    python tools/simulator/run.py --scene idle
    python tools/simulator/run.py --out /tmp/previews --scale 12

Scenes drive the real display.py / info.py / weather.py code; only the
CircuitPython-specific modules (board, rgbmatrix, wifi, NTP, HTTP) are faked.
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402

SCENES = {}


def scene(name):
    def register(func):
        SCENES[name] = func
        return func
    return register


def _rig(settings=None):
    rig = harness.Rig(settings)
    return rig


def _info(rig, now=None, temp_f=41.0, offset_seconds=-21600, weather_fails=False,
          muni=False, muni_minutes=None, weather_code=0, is_day=1,
          wind_mph=6.0, gust_mph=12.0):
    """Build the real Info/Clock/Weather/Muni stack on top of the fakes."""
    import adafruit_ntp
    import adafruit_requests
    import socketpool
    from clock import Clock
    from info import Info
    from muni import Muni
    from weather import Weather

    adafruit_ntp.fake_now = now
    adafruit_ntp.reset(now)
    adafruit_requests.temperature_f = temp_f
    adafruit_requests.weather_code = weather_code
    adafruit_requests.is_day = is_day
    adafruit_requests.wind_mph = wind_mph
    adafruit_requests.gust_mph = gust_mph
    adafruit_requests.utc_offset_seconds = offset_seconds
    adafruit_requests.fail = weather_fails
    adafruit_requests.muni_minutes = (
        list(muni_minutes) if muni_minutes is not None
        else list(adafruit_requests.DEFAULT_MUNI_MINUTES)
    )

    pool = socketpool.SocketPool()
    session = adafruit_requests.Session(pool)
    departures = None
    if muni:
        departures = Muni(session, api_key="fake-token", stop_code="13911",
                          lines="N,NBUS,NOWL")
    info = Info(rig.display, Clock(pool), Weather(session), departures)
    info.start()
    return info


@scene("boot")
def boot(args):
    """Connecting to wifi: amber pixel, countdown dots, clock not yet set."""
    rig = _rig()
    rig.display.connecting()
    rig.display.start_countdown(60)
    return rig


@scene("idle")
def idle(args):
    """Nobody on air: just the top strip and the green status pixel."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 9, 40), temp_f=41.4)
    return rig


@scene("idle-cloud")
def idle_cloud(args):
    """Overcast."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 11, 15), temp_f=52.0, weather_code=3)
    return rig


@scene("idle-rain")
def idle_rain(args):
    """Raining."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 16, 50), temp_f=48.0, weather_code=63)
    return rig


@scene("idle-wind")
def idle_wind(args):
    """Clear but blowing a gale: the wind beats the sun."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 15, 20), temp_f=61.0, wind_mph=24.0, gust_mph=38.0)
    return rig


@scene("idle-night")
def idle_night(args):
    """A clear night: the moon stands in for the sun."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 22, 30), temp_f=44.0, is_day=0)
    return rig


@scene("idle-muni")
def idle_muni(args):
    """Idle, with the next three inbound N Judahs on the bottom row."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 17, 40), temp_f=54.0, muni=True,
          weather_code=61, is_day=0)
    return rig


@scene("idle-muni-one")
def idle_muni_one(args):
    """Only one train left tonight."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 12, 1, 12), temp_f=48.0, muni=True,
          muni_minutes=[0.2])
    return rig


@scene("on-air-muni")
def on_air_muni(args):
    """On air: the names take the row back, departures keep ticking underneath."""
    rig = _rig()
    rig.display.server_ready()
    _info(rig, now=datetime(2026, 12, 11, 17, 40), temp_f=54.0, muni=True)
    rig.display.refresh(True, ["jimmie"])
    return rig


@scene("idle-cold")
def idle_cold(args):
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 1, 8, 6, 25), temp_f=28.0)
    return rig


@scene("idle-hot")
def idle_hot(args):
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 7, 4, 15, 5), temp_f=97.0)
    return rig


@scene("idle-widest")
def idle_widest(args):
    """Worst case for width: 12:38 and a three-digit-ish temperature."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 8, 18, 12, 38), temp_f=104.0, weather_code=3)
    return rig


@scene("idle-no-weather")
def idle_no_weather(args):
    """Weather lookup failing: clock still runs, temperature stays blank."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=datetime(2026, 12, 11, 9, 40), weather_fails=True)
    return rig


@scene("idle-no-clock")
def idle_no_clock(args):
    """NTP never answers."""
    rig = _rig()
    rig.display.server_ready()
    rig.display.refresh(False, [])
    _info(rig, now=None, temp_f=41.4)
    return rig


@scene("on-air")
def on_air(args):
    """One person live, with the small clock/temp strip on top."""
    rig = _rig()
    rig.display.server_ready()
    _info(rig, now=datetime(2026, 12, 11, 9, 40), temp_f=41.4)
    rig.display.refresh(True, ["jimmie"])
    return rig


@scene("on-air-two")
def on_air_two(args):
    rig = _rig()
    rig.display.server_ready()
    _info(rig, now=datetime(2026, 12, 11, 14, 7), temp_f=72.0)
    rig.display.refresh(True, ["jimmie", "sarah"])
    return rig


@scene("error")
def error(args):
    """WiFi lost."""
    rig = _rig()
    _info(rig, now=datetime(2026, 12, 11, 9, 40), temp_f=41.4)
    rig.display.refresh(False, [])
    rig.display.show_error()
    return rig


def scroll_gif(args, out_dir):
    """Animated preview of long names scrolling under the on-air badge."""
    import time

    rig = _rig()
    rig.display.server_ready()
    _info(rig, now=datetime(2026, 12, 11, 9, 40), temp_f=41.4)
    rig.display.refresh(True, ["jimmie", "sarah", "alexander", "penelope"])

    frames = []
    renderer = rig.renderer
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        rig.display.tick()
        frames.append(renderer.led_image(rig.root_group, scale=args.scale))
        time.sleep(0.03)

    path = out_dir / "on-air-scrolling.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=40, loop=0)
    return path


def contact_sheet(images, out_dir, columns=3, pad=14):
    from PIL import Image, ImageDraw

    cell_w = max(img.width for _, img in images)
    cell_h = max(img.height for _, img in images)
    label_h = 18
    rows = (len(images) + columns - 1) // columns
    sheet = Image.new(
        "RGB",
        (columns * cell_w + (columns + 1) * pad,
         rows * (cell_h + label_h) + (rows + 1) * pad),
        (24, 24, 28),
    )
    draw = ImageDraw.Draw(sheet)
    for index, (name, img) in enumerate(images):
        col, row = index % columns, index // columns
        x = pad + col * (cell_w + pad)
        y = pad + row * (cell_h + label_h + pad)
        sheet.paste(img, (x, y))
        draw.text((x + 2, y + cell_h + 4), name, fill=(170, 170, 180))
    path = out_dir / "all-scenes.png"
    sheet.save(path)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scene", action="append",
                        help="scene to render (repeatable); default is all of them")
    parser.add_argument("--out", default="previews", help="output directory")
    parser.add_argument("--scale", type=int, default=10, help="pixels per LED")
    parser.add_argument("--list", action="store_true", help="list scene names and exit")
    parser.add_argument("--no-gif", action="store_true", help="skip the scrolling GIF")
    parser.add_argument("--no-sheet", action="store_true", help="skip the contact sheet")
    args = parser.parse_args()

    if args.list:
        for name, func in SCENES.items():
            print(f"{name:18} {(func.__doc__ or '').strip().splitlines()[0] if func.__doc__ else ''}")
        return

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    names = args.scene or list(SCENES)
    images = []
    for name in names:
        if name not in SCENES:
            parser.error(f"unknown scene '{name}' (try --list)")
        rig = SCENES[name](args)
        img = rig.led_image(scale=args.scale)
        path = out_dir / f"{name}.png"
        img.save(path)
        images.append((name, img))
        print(f"wrote {path}")

    if not args.no_sheet and len(images) > 1:
        print(f"wrote {contact_sheet(images, out_dir)}")
    if not args.no_gif and not args.scene:
        print(f"wrote {scroll_gif(args, out_dir)}")


if __name__ == "__main__":
    main()
