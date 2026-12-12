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


def dim(rgb: int, level: float) -> int:
    """Scale each channel by level (0.0-1.0)."""
    r = round(((rgb >> 16) & 0xFF) * level)
    g = round(((rgb >> 8) & 0xFF) * level)
    b = round((rgb & 0xFF) * level)
    return (r << 16) | (g << 8) | b


AMBER = panel(0xFF8000)
GREEN = panel(0x00FF00)
RED   = panel(0xFF0000)

# Green only confirms the server came up, so it goes out after this long.
# Amber (connecting) and red (error) stay lit for as long as they apply.
GREEN_SECONDS = 3

# Brightness of the time and temperature, relative to the colors below. The
# panel's own brightness setting is only on or off, so dimming happens here.
STRIP_LEVEL = 0.5

# The time and temperature's baseline: digits take rows 1-5, a 1px margin
# above them, and descenders drop to row 6.
STRIP_BASELINE = 6

TIME_COLOR  = panel(dim(0x585858, STRIP_LEVEL))
NAMES_COLOR = 0x404040
TRANSIT_COLOR = panel(0x1E5078)  # Muni metro blue, dimmed to match the strip

# Temperature tints, coldest first: (upper bound in F, color)
TEMP_BANDS = (
    (32,  panel(dim(0x2A4A6E, STRIP_LEVEL))),  # freezing - ice blue
    (60,  panel(dim(0x1C5E58, STRIP_LEVEL))),  # cool     - teal
    (80,  panel(dim(0x2A5E2A, STRIP_LEVEL))),  # mild     - green
    (999, panel(dim(0x6E3C08, STRIP_LEVEL))),  # hot      - amber
)

# Weather icon, left of the temperature. Each is drawn right-aligned in a 9x7
# cell, so the gap before the temperature is the same whichever is up; blank
# columns on an icon's right add to that gap. The
# cell spans rows 0-6, centred on the temperature's digits (rows 1-5).
ICON_W, ICON_H = 9, 7
ICON_GAP = 2  # blank columns between the icon and the temperature

ICON_COLORS = (
    # A solid 5x5 block, so far dimmer than the outlines. This low, the panel
    # has few steps per channel: a straight quarter (0x201C00) turns orange.
    ("Y", 0x2B2500),  # sun
    ("C", 0x606060),  # cloud
    ("c", 0x383838),  # cloud's underside
    ("B", 0x2060B0),  # rain
    ("M", 0x605C40),  # moon
    ("W", 0x587480),  # wind
)

ICONS = (
    ("sun", (
        ".....",
        ".YYY.",
        "YYYYY",
        "YYYYY",
        "YYYYY",
        ".YYY.",
        ".....",
    )),
    ("moon", (
        "....",
        ".MM.",
        "MM..",
        "MM..",
        "MM..",
        ".MM.",
        "....",
    )),
    ("cloud", (
        ".........",
        "....CCC..",
        ".CCCCCCC.",
        "CCCCCCCCC",
        "CCCCCCCCC",
        ".ccccccc.",
        ".........",
    )),
    ("rain", (
        "....CCC..",
        ".CCCCCCC.",
        "CCCCCCCCC",
        ".ccccccc.",
        ".........",
        ".B..B..B.",
        "B..B..B..",
    )),
    ("wind", (
        ".....WWW.",
        "........W",
        "..WWWWWW.",
        ".........",
        "WWWWWWW..",
        ".........",
        "...WWWW..",
    )),
)


class Display:
    def __init__(self):
        displayio.release_displays()
        matrix = rgbmatrix.RGBMatrix(
            # 6 bits gives 64 steps per channel: enough low steps that the
            # dimmed strip keeps its tints instead of collapsing to grey.
            width=64, height=32, bit_depth=6,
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
            y=29,
        )

        # Transit countdown, on the same row as the names: the names only
        # appear when someone is on air, and this only when nobody is.
        self._transit_label = label.Label(
            names_font,
            text="",
            color=TRANSIT_COLOR,
            x=1,
            y=29,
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
        # Whether the status wants the pixel lit (on air hides it regardless),
        # and when a green pixel should go out.
        self._pixel_lit = True
        self._pixel_out_at = None

        self._circle = None
        self._status_label = None

        self._group = displayio.Group()
        self._group.append(self._names_label)
        self._group.append(self._transit_label)
        self._group.append(self._pixel_tile)

        # Time and temperature live in the top strip, on air or not, so they
        # never move when the badge appears. Both sit on a fixed baseline, not
        # an anchor: an anchor centres the text's ink, and the p in "pm" hangs
        # a row lower than the digits, which would lift a pm time 1px. On the
        # baseline the digits are always rows 1-5 and the p's tail takes row 6.
        self._clock_label = label.Label(
            names_font,
            text="--:--",
            color=TIME_COLOR,
            base_alignment=True,
            x=1,
            y=STRIP_BASELINE,
        )
        # Both readings sit 1px in from their edge: the temperature is
        # right-aligned in set_temperature().
        self._temp_label = label.Label(
            names_font,
            text="",
            color=TEMP_BANDS[1][1],
            base_alignment=True,
            y=STRIP_BASELINE,
        )
        self._icon, self._icon_tiles = _icon_grid()
        self._icon_name = None
        self._group.append(self._clock_label)
        self._group.append(self._temp_label)
        self._group.append(self._icon)

        self._display.root_group = self._group

        self._scroller = Scroller()
        self._scroll_active = False

        self._progress_bar = ProgressBar(self._group)

    def connecting(self) -> None:
        self._set_status(AMBER)
        self._progress_bar.stop()
        self.refresh(False, [])

    def start_countdown(self, duration) -> None:
        self._progress_bar.start_countdown(duration)
        self._display.refresh()

    def server_ready(self) -> None:
        self._progress_bar.stop()
        self._set_status(GREEN)
        self._pixel_out_at = time.monotonic() + GREEN_SECONDS
        self._show_pixel(not self._on_air)
        self._display.refresh()

    def show_error(self) -> None:
        if self._circle is not None:
            self._group.remove(self._circle)
            self._circle = None
        if self._status_label is not None:
            self._group.remove(self._status_label)
            self._status_label = None
        self._set_status(RED)
        self._show_pixel(True)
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

    def set_temperature(self, temp_f, icon=None) -> None:
        """Fahrenheit, or None to blank the reading (and the icon with it).

        icon is one of the names in ICONS, or None for no icon.
        """
        text = "" if temp_f is None else "%d°" % round(temp_f)
        if icon not in self._icon_tiles or not text:
            icon = None
        if text == self._temp_label.text and icon == self._icon_name:
            return
        self._temp_label.text = text
        self._temp_label.color = _temp_color(temp_f)
        # The label's box takes in the blank column every glyph carries on its
        # right, so ending the box at the panel's edge leaves exactly 1px.
        box = self._temp_label.bounding_box
        self._temp_label.x = 64 - box[0] - box[2]
        self._place_icon(icon)
        self._display.refresh()

    def _place_icon(self, name) -> None:
        """Show the named icon ICON_GAP columns left of the temperature."""
        self._icon_name = name
        if name is None:
            self._icon.hidden = True
            return
        self._icon[0] = self._icon_tiles[name]
        # The temperature is anchored at the right edge, so its box's width
        # is how far in from that edge its first column sits.
        left = 64 - self._temp_label.bounding_box[2]
        self._icon.x = left - ICON_GAP - ICON_W
        self._icon.hidden = False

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
            self._show_pixel(False)
        else:
            if self._circle is not None:
                self._group.remove(self._circle)
                self._circle = None
            if self._status_label is not None:
                self._group.remove(self._status_label)
                self._status_label = None
            self._show_pixel(self._pixel_lit)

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
        if self._pixel_out_at is not None and time.monotonic() >= self._pixel_out_at:
            self._pixel_out_at = None
            self._pixel_lit = False
            if self._pixel_in_group:
                self._show_pixel(False)
                needs_refresh = True
        if needs_refresh:
            self._display.refresh()

    def _set_status(self, color) -> None:
        """Light the status pixel in color; only green has a timer on it."""
        self._pixel_palette[0] = color
        self._pixel_lit = True
        self._pixel_out_at = None

    def _show_pixel(self, visible: bool) -> None:
        if visible and not self._pixel_in_group:
            self._group.append(self._pixel_tile)
            self._pixel_in_group = True
        elif not visible and self._pixel_in_group:
            self._group.remove(self._pixel_tile)
            self._pixel_in_group = False


def _icon_grid():
    """One TileGrid over a sheet of every icon; returns it and {name: tile}."""
    sheet = displayio.Bitmap(ICON_W * len(ICONS), ICON_H, len(ICON_COLORS) + 1)
    palette = displayio.Palette(len(ICON_COLORS) + 1)
    palette.make_transparent(0)
    shade = {}
    for index, (char, rgb) in enumerate(ICON_COLORS, 1):
        palette[index] = panel(dim(rgb, STRIP_LEVEL))
        shade[char] = index

    tiles = {}
    for tile, (name, rows) in enumerate(ICONS):
        tiles[name] = tile
        for y, row in enumerate(rows):
            left = tile * ICON_W + ICON_W - len(row)
            for x, char in enumerate(row):
                if char != ".":
                    sheet[left + x, y] = shade[char]

    grid = displayio.TileGrid(
        sheet, pixel_shader=palette,
        width=1, height=1, tile_width=ICON_W, tile_height=ICON_H,
        x=0, y=0,
    )
    grid.hidden = True
    return grid, tiles


def _temp_color(temp_f):
    if temp_f is None:
        return TEMP_BANDS[1][1]
    for limit, color in TEMP_BANDS:
        if temp_f < limit:
            return color
    return TEMP_BANDS[-1][1]
