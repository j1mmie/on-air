# Display simulator

Runs `display/*.py` on a laptop and renders what the 64x32 panel would show, so
layout changes can be checked without copying files to the device.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r tools/simulator/requirements.txt

python tools/simulator/selftest.py                 # behaviour checks, incl. a full code.py boot
python tools/simulator/run.py --out previews       # every scene -> PNGs + GIF + contact sheet
python tools/simulator/run.py --list               # scene names
python tools/simulator/run.py --scene idle --scale 16
```

Blinka prints `WARNING: GENERIC_X86 is not fully supported` on import. Expected.

### How it works

`displayio`, `terminalio`, `adafruit_display_text`, `adafruit_display_shapes` and
`adafruit_bitmap_font` all have real CPython builds, and `terminalio.FONT` is the
same `ter-u12n` font CircuitPython uses, so text metrics match the device. Only
the hardware-specific modules are faked, in `fakes/`:

| fake | stands in for |
| --- | --- |
| `board`, `rgbmatrix` | matrix pins and framebuffer |
| `framebufferio` | hands every `refresh()` to the renderer instead of the panel |
| `wifi`, `socketpool` | a radio that connects instantly |
| `adafruit_ntp` | a clock the scenes set to any time of day |
| `adafruit_requests` | canned Open-Meteo / Zippopotam / 511 responses |
| `adafruit_httpserver` | records routes so tests can call `/on` and `/off` directly |

`renderer.py` walks the real displayio group through the real compositor, then
undoes the panel's green/blue swap so previews show true colors.

### Real API responses

The canned weather data is a copy of the documented response shape, not a live
capture. To check the real thing:

```bash
ON_AIR_SIM_LIVE=1 python tools/simulator/run.py --scene idle
```

That makes `fakes/adafruit_requests.py` call the real endpoints over `urllib`,
with whatever `LOCATION` is in your environment. For 511 it also needs
`MUNI_API_KEY` and `MUNI_STOP_CODE` set; mind the 60-requests-an-hour budget.

The canned 511 response reproduces the two things that bite in practice - the
UTF-8 BOM and `MonitoredStopVisit` collapsing to a bare object when there is
only one visit - and `muni_siri_wrapper` toggles between 511's actual
`ServiceDelivery`-at-the-top shape and the spec's `Siri` wrapper.

### Adding a scene

Add a function to `run.py` with a `@scene("name")` decorator; it builds a `Rig`,
drives `rig.display`, and returns it. `rig.led_image()` / `rig.save(path)` render
it. `harness.Rig` is also usable from a REPL for one-off poking.
