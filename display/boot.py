"""Runs once at each reset, before USB starts and before code.py.

CircuitPython lets only one side write to the CIRCUITPY drive: a computer
over USB, or the board itself, and deploys over WiFi count as the board.
Once settings.toml has CIRCUITPY_WEB_API_PASSWORD, this turns the USB drive
off so that WiFi deploys can write. Holding the UP button while pressing
reset keeps the drive on for that boot, for USB deploys or editing
settings.toml.

Without the password nothing changes, so a new board is set up over USB as
usual. Safe mode skips this file, so it also brings the drive back.
"""

import os
import board
import digitalio
import storage


def up_held() -> bool:
    button = digitalio.DigitalInOut(board.BUTTON_UP)
    button.switch_to_input(pull=digitalio.Pull.UP)
    held = not button.value  # pressed pulls the pin low
    button.deinit()
    return held


if not os.getenv("CIRCUITPY_WEB_API_PASSWORD"):
    print("USB drive on: CIRCUITPY_WEB_API_PASSWORD isn't set.")
elif up_held():
    print("USB drive on: UP was held at reset. WiFi deploys can't write until the next reset.")
else:
    storage.disable_usb_drive()
    print("USB drive off, so WiFi deploys can write. Hold UP while pressing reset to keep it.")
