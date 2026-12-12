"""Renders a displayio group to a PIL image, the way the LED panel would show it."""

from functools import lru_cache

import displayio
from displayio._area import Area
from displayio._displaycore import _DisplayCore
from PIL import Image, ImageDraw

WIDTH = 64
HEIGHT = 32

# Dim colors look far brighter on the panel than the same values on a monitor,
# while full-brightness ones already match. Previews lift a dark pixel by up to
# DARK_GAIN, easing off to 1x at full brightness. All three channels scale
# alike, so the hue holds. pixels() stays raw, for the tests.
DARK_GAIN = 6.0
_KNEE = 4  # how sharply the gain eases off; higher holds the full gain longer


def unswap(color: int) -> int:
    """Undo the hardware's green/blue swap so previews show true colors."""
    return (color & 0xFF0000) | ((color & 0x00FF00) >> 8) | ((color & 0x0000FF) << 8)


def _soft_clip(t: float) -> float:
    return t / (1 + t ** _KNEE) ** (1 / _KNEE)


@lru_cache(maxsize=None)
def as_seen(rgb: tuple) -> tuple:
    """A panel color as it looks in the room: darks lifted, brights unchanged."""
    peak = max(rgb)
    if peak == 0:
        return rgb
    x = peak / 255
    scale = _soft_clip(DARK_GAIN * x) / _soft_clip(DARK_GAIN) / x
    return tuple(min(255, round(c * scale)) for c in rgb)


class Renderer:
    def __init__(self, width: int = WIDTH, height: int = HEIGHT):
        self.width = width
        self.height = height
        self._core = _DisplayCore(
            bus=None,
            width=width,
            height=height,
            ram_width=width,
            ram_height=height,
            colstart=0,
            rowstart=0,
            rotation=0,
            color_depth=32,
            grayscale=False,
            pixels_in_byte_share_row=True,
            bytes_per_cell=1,
            reverse_pixels_in_byte=False,
            reverse_bytes_in_word=False,
            column_command=0,
            row_command=0,
            set_current_column_command=0,
            set_current_row_command=0,
            data_as_commands=False,
            always_toggle_chip_select=False,
            sh1107_addressing=False,
            address_little_endian=False,
        )

    def pixels(self, group: displayio.Group) -> list:
        """Flat list of (r, g, b) tuples, row-major, as the panel would light up."""
        if self._core.current_group is not group:
            self._core.current_group = None
            self._core.set_root_group(group)
        group._update_transform(self._core.transform)

        count = self.width * self.height
        buffer = memoryview(bytearray(count * 4)).cast("I")
        mask = memoryview(bytearray((count // 32 + 1) * 4)).cast("I")
        self._core.fill_area(Area(0, 0, self.width, self.height), mask, buffer)

        out = []
        for index in range(count):
            lit = mask[index // 32] & (1 << (index % 32))
            color = unswap(buffer[index] & 0xFFFFFF) if lit else 0
            out.append(((color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF))
        return out

    def image(self, group, scale: int = 1) -> Image.Image:
        img = Image.new("RGB", (self.width, self.height))
        img.putdata([as_seen(p) for p in self.pixels(group)])
        if scale > 1:
            img = img.resize((self.width * scale, self.height * scale), Image.NEAREST)
        return img

    def led_image(self, group, scale: int = 10, gap: int = 1, glow: int = 1) -> Image.Image:
        """A chunkier preview: round LEDs on black, closer to looking at the panel."""
        raw = [as_seen(p) for p in self.pixels(group)]
        img = Image.new("RGB", (self.width * scale, self.height * scale), (8, 8, 10))
        draw = ImageDraw.Draw(img)
        radius = (scale - gap) / 2.0
        for y in range(self.height):
            for x in range(self.width):
                r, g, b = raw[y * self.width + x]
                cx = x * scale + scale / 2.0
                cy = y * scale + scale / 2.0
                if r or g or b:
                    if glow:
                        halo = (r // 5, g // 5, b // 5)
                        draw.ellipse(
                            [cx - radius - glow, cy - radius - glow,
                             cx + radius + glow, cy + radius + glow],
                            fill=halo,
                        )
                    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                                 fill=(r, g, b))
                else:
                    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                                 fill=(22, 22, 26))
        return img
