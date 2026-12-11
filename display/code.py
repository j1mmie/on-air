import os
import ssl
import wifi
import adafruit_requests
from display import Display
from server import make_server
from state import State
from network import NetworkManager
from clock import Clock
from weather import Weather
from info import Info
from muni import Muni

display = Display()
state = State()

class DisplayStatus:
    def on_connecting(self):      display.connecting()
    def on_connected(self):       pass  # server_ready() called after server setup
    def on_disconnected(self):    display.show_error()
    def start_countdown(self, d): display.start_countdown(d)
    def tick(self):               display.tick()

def make_info(pool) -> Info:
    session = adafruit_requests.Session(pool, ssl.create_default_context())
    weather = Weather(session, zip_country=os.getenv("ZIP_COUNTRY") or "us")
    clock = Clock(pool, tz_offset=os.getenv("TZ_OFFSET") or 0)
    muni = Muni(
        session,
        api_key=os.getenv("MUNI_API_KEY"),
        stop_code=os.getenv("MUNI_STOP_CODE"),
        lines=os.getenv("MUNI_LINES"),
        label=os.getenv("MUNI_LABEL"),
        agency=os.getenv("MUNI_AGENCY") or "SF",
    )
    return Info(display, clock, weather, muni)

def on_connected(pool):
    try:
        server = make_server(pool, state, display)
        server.start(str(wifi.radio.ipv4_address))
        print(f"Listening on http://{wifi.radio.ipv4_address}/")
        display.server_ready()
    except Exception as e:
        print(f"Server error: {e}")
        return

    info = make_info(pool)
    info.start()

    while wifi.radio.connected:
        try:
            server.poll()
        except Exception as e:
            if not wifi.radio.connected:
                break

        expired = state.tick()
        if expired:
            for name in expired:
                print(f"TIMEOUT: {name} | active={state.active()}")
            display.refresh(state.is_on_air(), state.active())

        info.tick()
        display.tick()

    print("WiFi lost")
    state.clear()

NetworkManager(DisplayStatus()).run(on_connected)
