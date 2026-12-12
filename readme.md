# On Air Sign

Project files for an S3 ESP32 drive LED matrix display that
serves two purposes:

1. General purpose info (time, temperature, public transit (currently only [SFMTA Muni](https://511.org/travel/transit/agencies/sfmta-muni))
2. "On Air" mode that activates when people are in meetings

<img src="docs/images/constructed-on-air.jpg" width="600" alt="The finished sign on air, with the time, the weather, a red dot, On Air and a name">

More photos and renders are in the [gallery](docs/gallery.md).

## How it works

The sign connects to your Wi-Fi. Other devices on the same network tell it when
someone goes on or off air. A script on your computer can do this for you when
you join a Discord voice channel or a Zoom meeting. A small wireless button can
do it by hand. Everything is configured via a `settings.toml` file on the device itself.

## Parts

| | Part |
| --- | --- |
| <img src="docs/images/matrix-s3-portal.jpg" width="120" alt="Matrix Portal S3 board"> | [Adafruit Matrix Portal S3](https://www.adafruit.com/product/5778) |
| <img src="docs/images/64x32-led-matrix-2.5-pitch-front.jpg" width="120" alt="LED matrix front, with its cables"> <img src="docs/images/64x32-led-matrix-2.5-pitch-back.jpg" width="120" alt="LED matrix back"> | [64×32 RGB LED Matrix, 2.5 mm pitch](https://www.adafruit.com/product/5036) |
| | A USB-C cable and power supply. Neither comes with the board. |
| | Four M3 bolts and four M3 nuts, for the case. See [`enclosure/`](enclosure/readme.md). |

## Folders

| Folder | What it holds |
| --- | --- |
| [`display/`](display/readme.md) | Code for the sign, which runs on an Adafruit Matrix Portal S3 with a 64 × 32 LED matrix. |
| [`enclosure/`](enclosure/readme.md) | 3D-printable case for the sign, with a parts list and assembly steps. |
| `desktop/` | Scripts for Mac and Windows that watch Discord and Zoom and turn the sign on and off. Setup steps are at the top of each script. |
| [`clicker/`](clicker/readme.md) | Code for the optional button, which runs on an Adafruit QT Py ESP32-S3. |
| `shared/` | Wi-Fi code used by both the sign and the button. |
| `graphics/` | Project icon, and the script that draws it. |
| `tools/` | Helpers for developers, for copying code to the sign, previewing the screen on a laptop, and exporting the 3D model. |

## Getting started

1. Print and assemble the case. See [`enclosure/`](enclosure/readme.md).
2. Set up the sign. See [`display/`](display/readme.md).
3. Set up at least one way to turn it on: a desktop script or the button.
