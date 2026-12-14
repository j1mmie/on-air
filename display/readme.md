### Device setup

1. Plug in device, ensure CIRCUITPY drive appears
2. Create settings.toml on the drive from settings.template.toml: WiFi credentials, plus a location for the clock and temperature
3. Run `python tools/deploy.py`
4. Optional: turn on deploys over WiFi, as described below

The deploy script finds the board and checks it is the MatrixPortal S3 before
going further. It compiles the modules to `.mpy` with the mpy-cross that matches
the board's CircuitPython (downloaded from Adafruit the first time, after
asking), and lists every file it will add, replace or delete. It writes nothing
until you say yes; answer `d` at that prompt to see the diffs first. It backs up
anything it replaces to `.deploy/backups/`, reads every file back to verify, and
offers to install any missing libraries with circup. It never writes
settings.toml, but it warns if WiFi or the location is missing. `--dry-run`
stops after the plan, and `--no-compile` copies `.py` source instead.

The libraries, if installing by hand: `circup install adafruit_display_text adafruit_display_shapes adafruit_httpserver adafruit_bitmap_font adafruit_requests adafruit_connection_manager adafruit_ntp`

### Deploying over WiFi

Once the sign works over USB, later deploys can skip the cable. To turn this on:

1. Add `CIRCUITPY_WEB_API_PASSWORD` to settings.toml, set to a long password of letters and digits.
2. Press the reset button.

Then deploy with:

```bash
python tools/deploy.py --host 192.168.4.234   # the sign's IP address
```

The script asks for the password, or reads it from an environment variable of
the same name. The sign's serial console is in the browser at
`http://<ip>/cp/serial/`.

**The USB drive goes away.** CircuitPython lets only one side write to the
sign's files: a computer, or the sign itself, and deploys over WiFi count as
the sign. So while the password is set, `boot.py` turns the USB drive off at
every reset. Plugging the sign into a computer still powers it and still gives
a serial console.

**To get the drive back**, hold the UP button while pressing reset, and keep
holding it for two seconds. The drive stays until the next reset. To turn
WiFi deploys off for good, do that and then remove the password from
settings.toml.

### What it shows

A top strip carries the time (12-hour, `5:40pm`) on the left and the current
temperature in Fahrenheit on the right, with a small weather icon just left of
it. It is drawn the same way whether or not
anyone is on air, so the readings never move. Below it: the red dot, "On Air"
and the names, as before. The connect-progress dots sit on the left of the
bottom row and the status pixel in its bottom-right corner, out of the strip's
way and clear of the departures. The pixel is amber while connecting and red
after an error, and stays lit for as long as either lasts; green, once the
server is up, goes out after 3 seconds.

While nobody is on air, the bottom text row shows the next few departures from
one transit stop - `N: 17, 34, 45m`. It is the row the names use, so it gives
way the moment someone goes live and comes back when they are done. Leave the
511 settings out and the row stays empty.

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

The same request returns Open-Meteo's weather code and wind, which pick the
icon: rain for drizzle, rain, showers and thunderstorms; otherwise wind streaks
when it is blowing 20 mph or gusting 35 (`WINDY_MPH`, `WINDY_GUST_MPH` in
`weather.py`); otherwise a sun for clear skies (a moon after dark), and a
cloud for everything else - partly cloudy, overcast, fog and snow. The icons are pixel art in `display.py` (`ICONS`), drawn at the
strip's brightness, so `STRIP_LEVEL` dims them along with the readings.

A failed fetch keeps the last reading on screen for half an hour before
blanking it, and a clock that has never reached a server shows `--:--`.

### Transit departures

Times come from the [511 SF Bay Open Data
API](https://511.org/open-data/transit), which covers every Bay Area operator,
Muni included. It needs a free token - request one at
[511.org/open-data/token](https://511.org/open-data/token); it arrives by email
and needs no account. Put it in settings.toml as `MUNI_API_KEY`, with the stop
code in `MUNI_STOP_CODE`:

```toml
MUNI_API_KEY = "your-511-token"
MUNI_STOP_CODE = "13911"        # Carl St & Cole St, inbound
MUNI_LINES = "N,NBUS,NOWL"      # N Judah, plus its bus and owl variants
```

Stop codes are the 5-digit numbers on the stop poles, and each direction has
its own, so the code *is* the direction - 13911 is the inbound platform at Carl
and Cole, 13909 the outbound one across the street. `tools/muni_stops.py` finds
others by name and dumps a stop's live departures so you can tell the two sides
apart:

```bash
python tools/muni_stops.py <511-token> --line N --match "carl st"
python tools/muni_stops.py <511-token> --stop 13911
```

`MUNI_LINES` filters on 511's `LineRef`; leave it blank to count everything
that stops there. `NBUS` is the N running as a bus during subway work and
`NOWL` is the late-night service, so all three are worth listing. The row label
is the first line in the list unless `MUNI_LABEL` says otherwise, and
`MUNI_AGENCY` (default `SF`) switches operators - `BA` for BART, `AC` for AC
Transit, `GG` for Golden Gate.

Three departures is the limit: a fourth overflows 64 pixels.

#### Staying inside the request budget

511 allows **60 requests an hour per token, shared across every endpoint**, so
the device fetches only every 90 seconds and backs off to two minutes after a
failure. Between fetches the countdown keeps running locally: each arrival is
stored as "seconds from the moment 511 answered", measured against that
response's own `ResponseTimestamp`, so the minutes shown never depend on the
device clock being right, and a train that leaves between fetches drops off the
row on its own. A fetch that keeps failing for ten minutes clears the row
rather than counting down numbers nobody should trust.

Two quirks of the API are worth knowing if you touch `muni.py`: responses are
gzipped for anyone who sends `Accept-Encoding: gzip`, which `adafruit_requests`
cannot inflate, and the JSON body starts with a UTF-8 BOM that trips
`response.json()`. So the fetch asks for `identity` and parses
`response.text` with the BOM stripped.

### The font

`fonts/tom-thumb.bdf` is the stock 3x5 Tom Thumb with two glyphs widened and
the space narrowed. **N** is 4 columns instead of 3: at 3 columns the diagonal
has nowhere to go, so the stock N is a solid block that reads as an M.

**m** is 5 columns, which is the narrowest an m can be and still show two
humps hanging off a bar - at 3 it is 11 lit pixels out of 12, a solid block.
It earns its width on the clock's `am`/`pm` and the departures' trailing `m`:

```
stock N    widened N      stock m    widened m
 X.X         X..X           XXX        XXXXX
 XXX         XX.X           XXX        X.X.X
 XXX         X.XX           XXX        X.X.X
 XXX         X..X           X.X        X.X.X
 X.X         X..X
```

The space is narrower too, 2px instead of the monospaced 4. Every glyph in
Tom Thumb is 3 columns in a 4-column cell, so a space on top of the cell's own
blank column left a 6- to 7-pixel hole after a comma or a colon, which read as
a gap between words rather than between numbers.

Those are the only three changes, so everything else still lines up on the 4px
grid. Uppercase M has the same unreadable-diagonal problem as N did, and the
same fix, if it ever matters.

### Changing the layout

`tools/simulator` runs this code on a laptop and renders the panel to PNGs, so
layout work doesn't need the device. See `tools/simulator/readme.md`.
