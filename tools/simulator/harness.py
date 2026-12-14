"""Wires the device code up to fake CircuitPython modules so it runs on a laptop."""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DISPLAY_DIR = ROOT / "display"
SHARED_DIR = ROOT / "shared"
FAKES_DIR = HERE / "fakes"

DEFAULT_SETTINGS = {
    "CIRCUITPY_WIFI_SSID": "fake-network",
    "CIRCUITPY_WIFI_PASSWORD": "fake-password",
    "LOCATION": "78701",
}

_installed = False


def install(settings=None):
    """Put the fakes ahead of everything, then make the device code importable."""
    global _installed
    for path in (str(SHARED_DIR), str(DISPLAY_DIR), str(FAKES_DIR)):
        if path in sys.path:
            sys.path.remove(path)
        sys.path.insert(0, path)

    os.environ.update(DEFAULT_SETTINGS)
    os.environ.update(settings or {})

    if not _installed:
        _patch_font_paths()
        _installed = True


def _patch_font_paths():
    """The device loads '/fonts/tom-thumb.bdf'; here that lives in display/fonts."""
    from adafruit_bitmap_font import bitmap_font

    original = bitmap_font.load_font

    def load_font(path, *args, **kwargs):
        if isinstance(path, str) and path.startswith("/fonts/"):
            path = str(DISPLAY_DIR / path.lstrip("/"))
        return original(path, *args, **kwargs)

    bitmap_font.load_font = load_font


class Rig:
    """A fake panel plus the real Display class driving it."""

    def __init__(self, settings=None):
        install(settings)
        import framebufferio
        from renderer import Renderer
        from display import Display

        self.renderer = Renderer()
        self.frames = []
        self._recording = False
        framebufferio.set_refresh_hook(self._on_refresh)
        self.display = Display()
        self.root_group = self.display._display.root_group

    def _on_refresh(self, group):
        self.root_group = group
        if self._recording:
            self.frames.append(self.renderer.pixels(group))

    def record(self, on=True):
        self._recording = on
        if on:
            self.frames = []

    def image(self, scale=1):
        return self.renderer.image(self.root_group, scale=scale)

    def led_image(self, scale=10):
        return self.renderer.led_image(self.root_group, scale=scale)

    def save(self, path, scale=10):
        path = str(path)
        self.led_image(scale=scale).save(path)
        return path
