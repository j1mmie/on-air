### Device setup

1. Plug in device, ensure CIRCUITPY drive appears
2. Install libs with `circup install adafruit_display_text adafruit_display_shapes adafruit_httpserver adafruit_bitmap_font adafruit_requests adafruit_connection_manager adafruit_ntp`
3. Copy all .py files to CIRCUITPY drive, and fonts folder
4. Create settings.toml from settings.template.toml: WiFi credentials, plus a location for the clock and temperature

### What it shows

Idle, nobody on air: the time (12-hour, no am/pm) with the current temperature
in Fahrenheit under it. On air: the red dot and names as before, with the same
two readings shrunk into the top row.

### Time and temperature

The time comes from NTP. The timezone comes from the weather lookup, which
reports the location's current UTC offset, so DST is handled without any
configuration; `TZ_OFFSET` in settings.toml is only a fallback for before the
first successful fetch.

Temperature comes from [Open-Meteo](https://open-meteo.com) - free, no API key,
no account - refreshed every 10 minutes. The location can be given as a US ZIP
code, a city name, or exact coordinates. ZIP codes are resolved through
[Zippopotam](https://zippopotam.us), city names through Open-Meteo's geocoder;
coordinates need no lookup at all and are the most reliable.

A failed fetch keeps the last reading on screen for half an hour before
blanking it, and a clock that has never reached a server shows `--:--`.

### Changing the layout

`tools/simulator` runs this code on a laptop and renders the panel to PNGs, so
layout work doesn't need the device. See `tools/simulator/readme.md`.
