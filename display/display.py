import time
import board
import rgbmatrix
import framebufferio
import displayio
import terminalio
from adafruit_bitmap_font import bitmap_font
from adafruit_display_text import label
from adafruit_display_shapes.circle import Circle
from scroller import Scroller
from progress import ProgressBar


def panel(rgb: int) -> int:
    """Green and Blue are swapped on the RGBMatrix, so swap them back."""
    return (rgb & 0xFF0000) | ((rgb & 0x00FF00) >> 8) | ((rgb & 0x0000FF) << 8)


AMBER = panel(0xFF8000)
GREEN = panel(0x00FF00)
RED   = panel(0xFF0000)

TIME_COLOR  = panel(0x585858)
NAMES_COLOR = 0x404040
TRANSIT_COLOR = panel(0x1E5078)  # Muni metro blue, dimmed to match the strip

# Temperature tints, coldest first: (upper bound in F, color)
TEMP_BANDS = (
    (32,  panel(0x2A4A6E)),  # freezing - ice blue
    (60,  panel(0x1C5E58)),  # cool     - teal
    (80,  panel(0x2A5E2A)),  # mild     - green
    (999, panel(0x6E3C08)),  # hot      - amber
)


class Display:
    def __init__(self):
        displayio.release_displays()
        matrix = rgbmatrix.RGBMatrix(
            width=64, height=32, bit_depth=4,
            rgb_pins=[
                board.MTX_R1, board.MTX_G1, board.MTX_B1,
                board.MTX_R2, board.MTX_G2, board.MTX_B2,
            ],
            addr_pins=[board.MTX_ADDRA, board.MTX_ADDRB, board.MTX_ADDRC, board.MTX_ADDRD],
            clock_pin=board.MTX_CLK,
            latch_pin=board.MTX_LAT,
            output_enable_pin=board.MTX_OE,
        )
        self._display = framebufferio.FramebufferDisplay(matrix, auto_refresh=False)

        names_font = bitmap_font.load_font("/fonts/tom-thumb.bdf")

        self._names_label = label.Label(
            names_font,
            text=" ",
            color=NAMES_COLOR,
            x=0,
            y=28,
        )

        # Transit countdown, on the same row as the names: the names only
        # appear when someone is on air, and this only when nobody is.
        self._transit_label = label.Label(
            names_font,
            text="",
            color=TRANSIT_COLOR,
            x=1,
            y=28,
        )
        self._transit_text = ""
        self._on_air = False

        self._pixel_bmp = displayio.Bitmap(1, 1, 1)
        self._pixel_palette = displayio.Palette(1)
        self._pixel_palette[0] = AMBER
        # Bottom right, mirroring the 2px margin the connect dots leave on the
        # left - and out from under the departures row, which starts at x=1.
        self._pixel_tile = displayio.TileGrid(self._pixel_bmp, pixel_shader=self._pixel_palette, x=61, y=31)
        self._pixel_in_group = True

        self._circle = None
        self._status_label = None

        self._group = displayio.Group()
        self._group.append(self._names_label)
        self._group.append(self._transit_label)
        self._group.append(self._pixel_tile)

        # Time and temperature live in the top strip, on air or not, so they
        # never move when the badge appears.
        self._clock_label = label.Label(
            names_font,
            text="--:--",
            color=TIME_COLOR,
            anchor_point=(0.0, 0.5),
            anchored_position=(1, 3),
        )
        # Both readings sit 1px in from their edge. The label's box takes in
        # the blank column every glyph carries on its right, so anchoring the
        # box at the panel's far edge leaves exactly that 1px gap after the F.
        self._temp_label = label.Label(
            names_font,
            text="",
            color=TEMP_BANDS[1][1],
            anchor_point=(1.0, 0.5),
            anchored_position=(64, 3),
        )
        self._group.append(self._clock_label)
        self._group.append(self._temp_label)

        self._display.root_group = self._group

        self._scroller = Scroller()
        self._scroll_active = False

        self._progress_bar = ProgressBar(self._group)

    def connecting(self) -> None:
        self._pixel_palette[0] = AMBER
        self._progress_bar.stop()
        self.refresh(False, [])

    def start_countdown(self, duration) -> None:
        self._progress_bar.start_countdown(duration)
        self._display.refresh()

    def server_ready(self) -> None:
        self._progress_bar.stop()
        self._pixel_palette[0] = GREEN
        if not self._pixel_in_group:
            self._group.append(self._pixel_tile)
            self._pixel_in_group = True
        self._display.refresh()

    def show_error(self) -> None:
        if self._circle is not None:
            self._group.remove(self._circle)
            self._circle = None
        if self._status_label is not None:
            self._group.remove(self._status_label)
            self._status_label = None
        self._pixel_palette[0] = RED
        if not self._pixel_in_group:
            self._group.append(self._pixel_tile)
            self._pixel_in_group = True
        self._names_label.text = " "
        self._scroll_active = False
        self._on_air = False
        self._apply_transit()
        self._display.refresh()

    def set_time(self, text: str) -> None:
        """text is already formatted, e.g. '9:40'."""
        if text == self._clock_label.text:
            return
        self._clock_label.text = text
        self._display.refresh()

    def set_temperature(self, temp_f) -> None:
        """Fahrenheit, or None to blank the reading."""
        text = "" if temp_f is None else "%d°F" % round(temp_f)
        if text == self._temp_label.text:
            return
        self._temp_label.text = text
        self._temp_label.color = _temp_color(temp_f)
        self._display.refresh()

    def set_transit(self, text) -> None:
        """Next departures, e.g. 'N: 17, 34, 45m'. '' blanks the row."""
        text = text or ""
        if text == self._transit_text:
            return
        self._transit_text = text
        if self._apply_transit():
            self._display.refresh()

    def _apply_transit(self) -> bool:
        """Draw the countdown, or nothing while the names have the row."""
        text = "" if self._on_air else self._transit_text
        if text == self._transit_label.text:
            return False
        self._transit_label.text = text
        return True

    def refresh(self, is_on_air: bool, names: list) -> None:
        self._on_air = is_on_air
        self._apply_transit()
        if is_on_air:
            if self._circle is None:
                self._circle = Circle(10, 15, 5, fill=0xFF0000)
                self._group.append(self._circle)
            if self._status_label is None:
                self._status_label = label.Label(
                    terminalio.FONT,
                    text="On Air",
                    color=0xFFFFFF,
                    anchor_point=(0, 0.5),
                    anchored_position=(20, 16),
                )
                self._group.append(self._status_label)
            if self._pixel_in_group:
                self._group.remove(self._pixel_tile)
                self._pixel_in_group = False
        else:
            if self._circle is not None:
                self._group.remove(self._circle)
                self._circle = None
            if self._status_label is not None:
                self._group.remove(self._status_label)
                self._status_label = None
            if not self._pixel_in_group:
                self._group.append(self._pixel_tile)
                self._pixel_in_group = True

        text = ",".join(names)
        self._names_label.text = text or " "
        text_width = self._names_label.bounding_box[2]
        self._scroll_active = bool(text) and text_width > 64
        if self._scroll_active:
            self._names_label.x = self._scroller.reset(text_width)
        else:
            self._names_label.x = (64 - text_width) // 2

        self._display.refresh()

    def tick(self) -> None:
        needs_refresh = False
        if self._scroll_active:
            new_x = self._scroller.tick()
            if new_x is not None:
                self._names_label.x = new_x
                needs_refresh = True
        if self._progress_bar.tick():
            needs_refresh = True
        if needs_refresh:
            self._display.refresh()


def _temp_color(temp_f):
    if temp_f is None:
        return TEMP_BANDS[1][1]
    for limit, color in TEMP_BANDS:
        if temp_f < limit:
            return color
    return TEMP_BANDS[-1][1]
