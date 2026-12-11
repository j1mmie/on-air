#!/usr/bin/env python3
"""Compile the display code and copy it onto the MatrixPortal, carefully.

    python tools/deploy.py               # find the board, show the plan, ask before writing
    python tools/deploy.py --dry-run     # show the plan and stop
    python tools/deploy.py --no-compile  # copy .py source instead of compiling to .mpy
    python tools/deploy.py --drive D:    # use this drive instead of searching

Nothing is written until two things have been confirmed: that the board it
found (board ID, CircuitPython version and UID, read from boot_out.txt) is the
right one, and the list of every file it will add, replace or delete - answer
d at that prompt to see the source diff first. A board that isn't a
MatrixPortal S3 needs its board ID typed out before it goes any further; the
clicker is a QT Py.

Every file it replaces or deletes is copied to .deploy/backups/ first.
settings.toml is never touched: missing settings and libraries are reported,
and circup is offered for the libraries once the copy is done.

Modules go on as .mpy, compiled by the mpy-cross that matches the board's
CircuitPython version; the script downloads it from Adafruit, after asking,
into .deploy/mpy-cross/. code.py stays source, the only form CircuitPython
runs. A module's .py wins over its .mpy at import, so the board's old .py is
deleted when the .mpy goes on (and a stale .mpy when --no-compile puts the
.py back).
"""

from __future__ import annotations

import argparse
import difflib
import os
import platform
import re
import shutil
import string
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DISPLAY_DIR = ROOT / "display"
SHARED_MODULES = [ROOT / "shared" / "network.py"]
STATE_DIR = ROOT / ".deploy"
BACKUP_DIR = STATE_DIR / "backups"
MPY_CROSS_DIR = STATE_DIR / "mpy-cross"
LAST_DEVICE = STATE_DIR / "last-device.txt"

EXPECTED_BOARD = "adafruit_matrixportal_s3"
# CircuitPython runs these by name, as source, so they are never compiled.
SOURCE_ONLY = {"code.py", "main.py", "boot.py"}
# As listed in display/readme.md; circup pulls in their own dependencies.
REQUIRED_LIBS = [
    "adafruit_display_text",
    "adafruit_display_shapes",
    "adafruit_httpserver",
    "adafruit_bitmap_font",
    "adafruit_requests",
    "adafruit_connection_manager",
    "adafruit_ntp",
]
MPY_CROSS_URL = "https://adafruit-circuit-python.s3.amazonaws.com/bin/mpy-cross"
# Top-level entries that belong to the board or the filesystem, never listed.
SYSTEM_ENTRIES = {"boot_out.txt", "System Volume Information"}
TEXT_SUFFIXES = {".py", ".bdf"}

sys.stdout.reconfigure(errors="replace")
COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ
if COLOR and os.name == "nt":
    os.system("")  # switches the Windows console into ANSI mode


def paint(text, code):
    return f"\033[{code}m{text}\033[0m" if COLOR else str(text)


def bold(text): return paint(text, "1")
def dim(text): return paint(text, "2")
def red(text): return paint(text, "31")
def green(text): return paint(text, "32")
def yellow(text): return paint(text, "33")
def cyan(text): return paint(text, "36")


def rel(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def kb(size: int) -> str:
    return f"{size / 1024:.1f} KB"


class Abort(Exception):
    """Stop here. The message says why."""


def ask(question: str, options: str = "y/N") -> str:
    try:
        return input(f"{question} [{options}] ").strip().lower()
    except EOFError:
        print()
        return ""


def confirm(question: str) -> bool:
    return ask(question) in ("y", "yes")


# --- Finding the board -------------------------------------------------------

@dataclass
class Device:
    root: Path
    label: str
    version: str
    board_name: str
    board_id: str
    uid: str

    @property
    def major(self) -> str:
        return self.version.split(".")[0]


def volume_label(root: Path) -> str:
    if os.name != "nt":
        return root.name
    import ctypes
    buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(
        str(root), buf, len(buf), None, None, None, None, 0)
    return buf.value if ok else ""


def read_device(root: Path) -> Device | None:
    try:
        text = (root / "boot_out.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    first = text.splitlines()[0] if text.strip() else ""
    head = re.match(r"Adafruit CircuitPython (\S+) on [^;]*; (.+)", first)

    def field(name):
        match = re.search(rf"^{name}:\s*(\S+)", text, re.M)
        return match.group(1) if match else "unknown"

    return Device(
        root=root,
        label=volume_label(root),
        version=head.group(1) if head else "unknown",
        board_name=head.group(2).strip() if head else (first.strip() or "unknown"),
        board_id=field("Board ID"),
        uid=field("UID"),
    )


def mounted_roots():
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetErrorMode(0x8001)  # no "insert a disk" dialogs from empty card readers
        drives = kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            root = f"{letter}:\\"
            # 2 is removable, 3 fixed: skips network shares and optical drives.
            if drives & (1 << i) and kernel32.GetDriveTypeW(root) in (2, 3):
                yield Path(root)
    elif sys.platform == "darwin":
        yield from Path("/Volumes").iterdir()
    else:
        user = os.environ.get("USER", "")
        for base in (Path("/media", user), Path("/run/media", user), Path("/media"), Path("/mnt")):
            if base.is_dir():
                yield from base.iterdir()


def find_devices() -> list[Device]:
    seen, found = set(), []
    for root in mounted_roots():
        try:
            if root in seen or not (root / "boot_out.txt").is_file():
                continue
        except OSError:
            continue
        seen.add(root)
        device = read_device(root)
        if device:
            found.append(device)
    return found


def drive_path(text: str) -> Path:
    if os.name == "nt" and re.fullmatch(r"[A-Za-z]:?[\\/]?", text):
        return Path(f"{text[0].upper()}:\\")
    return Path(text)


def choose_device(drive: str | None) -> Device:
    if drive:
        root = drive_path(drive)
        device = read_device(root)
        if device is None:
            raise Abort(f"{root} has no boot_out.txt, so it isn't a CircuitPython drive.")
        return device

    devices = find_devices()
    if not devices:
        raise Abort("No CircuitPython board found. Plug it in and wait for the CIRCUITPY "
                    "drive to appear, or pass --drive.")
    if len(devices) == 1:
        return devices[0]

    print(bold(f"{len(devices)} CircuitPython boards are connected:"))
    for n, device in enumerate(devices, 1):
        print(f"  {n}. {device.root}  {device.board_name}  (UID {device.uid})")
    answer = ask("Which one?", f"1-{len(devices)}")
    if not answer.isdigit() or not 1 <= int(answer) <= len(devices):
        raise Abort("No board chosen; nothing was written.")
    return devices[int(answer) - 1]


def last_deploy() -> tuple[str | None, str | None]:
    """UID of the board this checkout last deployed to, and when."""
    try:
        uid, when = LAST_DEVICE.read_text().strip().split("\t")[:2]
        return uid, when
    except (OSError, ValueError):
        return None, None


def remember(device: Device):
    STATE_DIR.mkdir(exist_ok=True)
    LAST_DEVICE.write_text(f"{device.uid}\t{datetime.now():%Y-%m-%d %H:%M}\n")


def confirm_device(device: Device, dry_run: bool):
    board_ok = device.board_id == EXPECTED_BOARD
    last_uid, last_when = last_deploy()
    if last_uid is None:
        history = dim("no earlier deploy from this checkout")
    elif last_uid == device.uid:
        history = green(f"same board as the last deploy, {last_when}")
    else:
        history = yellow(f"a different board from the last deploy ({last_uid}, {last_when})")

    label = f"  ({device.label})" if device.label else ""
    print(bold("Board"))
    print(f"  {'Drive':<14} {device.root}{label}")
    print(f"  {'Board':<14} {device.board_name}")
    print(f"  {'Board ID':<14} {device.board_id}  "
          + (green("the display's board") if board_ok else red(f"expected {EXPECTED_BOARD}")))
    print(f"  {'CircuitPython':<14} {device.version}")
    print(f"  {'UID':<14} {device.uid}  {history}")
    print()

    if dry_run:
        return
    if not board_ok:
        print(red("This isn't a MatrixPortal S3, so it probably isn't the display. "
                  "(The clicker is a QT Py ESP32-S3.)"))
        typed = ask("Type its board ID to deploy to it anyway", "Enter stops")
        if typed != device.board_id.lower():
            raise Abort("Stopped; nothing was written.")
    elif not confirm("Deploy to this board?"):
        raise Abort("Stopped; nothing was written.")
    print()


# --- Compiling ---------------------------------------------------------------

def mpy_cross_assets(version: str) -> list[str]:
    """Adafruit's mpy-cross builds that run on this machine, best first."""
    machine = platform.machine().lower()
    if os.name == "nt":
        return [f"windows/mpy-cross-windows-{version}.static.exe"]
    if sys.platform == "darwin":
        arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
        return [f"macos/mpy-cross-macos-{version}-{arch}",
                f"macos/mpy-cross-macos-{version}-universal"]
    if machine in ("x86_64", "amd64"):
        return [f"linux-amd64/mpy-cross-linux-amd64-{version}.static"]
    if machine in ("aarch64", "arm64"):
        return [f"linux-aarch64/mpy-cross-linux-aarch64-{version}.static-aarch64"]
    return []


def download_mpy_cross(version: str, assets: list[str]) -> Path:
    if version == "unknown" or not assets:
        raise Abort(f"There's no mpy-cross build to fetch for CircuitPython {version} on this "
                    "machine. Pass --mpy-cross PATH, or --no-compile to copy source.")
    print(f"Compiling needs CircuitPython {version}'s mpy-cross, which isn't in "
          f"{rel(MPY_CROSS_DIR)}/ yet.")
    print(f"  {MPY_CROSS_URL}/{assets[0]}")
    if not confirm("Download it from Adafruit?"):
        raise Abort("No compiler; nothing was written. Run with --no-compile to copy the .py "
                    "source instead.")
    for asset in assets:
        try:
            with urllib.request.urlopen(f"{MPY_CROSS_URL}/{asset}", timeout=60) as response:
                data = response.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                continue
            raise Abort(f"Downloading mpy-cross failed: {e}")
        except urllib.error.URLError as e:
            raise Abort(f"Downloading mpy-cross failed: {e.reason}")
        MPY_CROSS_DIR.mkdir(parents=True, exist_ok=True)
        exe = MPY_CROSS_DIR / Path(asset).name
        part = exe.parent / (exe.name + ".part")
        part.write_bytes(data)
        part.chmod(0o755)
        part.replace(exe)
        print(f"Saved {rel(exe)}\n")
        return exe
    raise Abort(f"Adafruit has no mpy-cross {version} build for this machine. Pass "
                "--mpy-cross PATH, or --no-compile to copy source.")


def get_mpy_cross(device: Device, explicit: str | None) -> tuple[Path, str]:
    if explicit:
        exe = Path(explicit)
        if not exe.is_file():
            raise Abort(f"--mpy-cross: {exe} doesn't exist.")
    else:
        assets = mpy_cross_assets(device.version)
        cached = [MPY_CROSS_DIR / Path(a).name for a in assets]
        exe = next((p for p in cached if p.is_file()), None) or download_mpy_cross(
            device.version, assets)

    try:
        result = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Abort(f"Can't run {exe}: {e}")
    said = (result.stdout + result.stderr).strip()
    match = re.search(r"CircuitPython (\d+)\.", said)
    if not match:
        raise Abort(f"{exe} isn't CircuitPython's mpy-cross (it says: {said or 'nothing'}). "
                    "MicroPython's makes .mpy files CircuitPython won't load.")
    if match.group(1) != device.major:
        raise Abort(f"{exe} is for CircuitPython {match.group(1)}.x, but the board runs "
                    f"{device.version}; .mpy files only load on the major version they were "
                    "built for.")
    return exe, said.splitlines()[0]


@dataclass
class Item:
    dest: str           # path on the board, e.g. "display.mpy" or "fonts/tom-thumb.bdf"
    data: bytes
    source: Path        # the repo file it came from
    shadow: str | None  # the module's other form (foo.py / foo.mpy), deleted from the board


def compile_module(mpy_cross: Path, src: Path, out: Path):
    result = subprocess.run([str(mpy_cross), "-o", str(out), "-s", src.name, str(src)],
                            capture_output=True, text=True)
    if result.returncode != 0 or not out.is_file():
        raise Abort(f"mpy-cross couldn't compile {rel(src)}; nothing was written.\n"
                    + (result.stderr or result.stdout).strip())


def syntax_check(src: Path):
    try:
        compile(src.read_bytes(), str(src), "exec")
    except SyntaxError as e:
        raise Abort(f"{rel(src)} line {e.lineno}: {e.msg}; nothing was written.")


def build(mpy_cross: Path | None) -> list[Item]:
    modules = sorted(DISPLAY_DIR.glob("*.py")) + SHARED_MODULES
    items = []
    with tempfile.TemporaryDirectory() as tmp:
        for src in modules:
            source_only = src.name in SOURCE_ONLY
            if mpy_cross is None:
                syntax_check(src)
                items.append(Item(src.name, src.read_bytes(), src,
                                  None if source_only else src.stem + ".mpy"))
                continue
            # code.py is compiled too, and the result thrown away: it is the
            # closest thing to the board's own syntax check.
            out = Path(tmp) / (src.stem + ".mpy")
            compile_module(mpy_cross, src, out)
            if source_only:
                items.append(Item(src.name, src.read_bytes(), src, None))
            else:
                items.append(Item(out.name, out.read_bytes(), src, src.name))
    for font in sorted((DISPLAY_DIR / "fonts").iterdir()):
        if font.is_file():
            items.append(Item(f"fonts/{font.name}", font.read_bytes(), font, None))
    return items


def source_summary() -> str:
    def git(*args):
        result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
        return result.stdout if result.returncode == 0 else None

    try:
        head = git("rev-parse", "--short", "HEAD")
        dirty = git("status", "--porcelain", "--", "display", "shared")
    except OSError:
        head = None
    if head is None:
        return dim("not a git checkout")
    head = head.strip()
    if not dirty.strip():
        return f"commit {head}, no uncommitted changes in display/ or shared/"
    # Porcelain lines are "XY path"; X is often a space, so no stripping first.
    files = ", ".join(line[3:] for line in dirty.splitlines() if line.strip())
    return f"commit {head} " + yellow(f"plus uncommitted changes: {files}")


# --- Planning ----------------------------------------------------------------

@dataclass
class Step:
    action: str             # "add", "replace", "same" or "delete"
    dest: str
    item: Item | None = None
    old_size: int = 0
    note: str = ""


def plan(device: Device, items: list[Item]) -> list[Step]:
    steps = []
    for item in items:
        target = device.root / item.dest
        if target.is_file():
            old = target.read_bytes()
            steps.append(Step("same" if old == item.data else "replace", item.dest, item, len(old)))
        else:
            steps.append(Step("add", item.dest, item))
        shadow = device.root / item.shadow if item.shadow else None
        if shadow and shadow.is_file():
            if item.dest.endswith(".mpy"):
                note = f"left there, it would be imported instead of {item.dest}"
            else:
                note = f"stale compiled copy of {item.dest}"
            steps.append(Step("delete", item.shadow, None, shadow.stat().st_size, note))
    return steps


def untouched(device: Device, steps: list[Step]) -> list[str]:
    """Top-level things on the board this deploy leaves alone."""
    ours = {s.dest.split("/")[0] for s in steps}
    names = []
    for entry in sorted(device.root.iterdir(), key=lambda p: p.name.lower()):
        if entry.name in ours or entry.name in SYSTEM_ENTRIES or entry.name.startswith("."):
            continue
        names.append(entry.name + ("/" if entry.is_dir() else ""))
    return names


def show_plan(device: Device, steps: list[Step], others: list[str]):
    print(bold(f"Plan for {device.root}"))
    colors = {"add": green, "replace": cyan, "delete": red}
    changes = [s for s in steps if s.action != "same"]
    width = max((len(s.dest) for s in changes), default=0)
    for s in changes:
        if s.action == "delete":
            size, note = kb(s.old_size), s.note
        else:
            new = len(s.item.data)
            size = kb(new) if s.action == "add" else f"{kb(s.old_size)} -> {kb(new)}"
            note = ""
            if s.item.source.name != Path(s.dest).name:
                note = f"compiled from {rel(s.item.source)}"
            elif s.item.source.parent not in (DISPLAY_DIR, DISPLAY_DIR / "fonts"):
                note = f"from {rel(s.item.source)}"
        print(f"  {colors[s.action](s.action.ljust(8))} {s.dest.ljust(width)}  "
              f"{size.ljust(18)} {dim(note)}")
    same = [s.dest for s in steps if s.action == "same"]
    if same:
        print(dim(f"  unchanged, skipped: {', '.join(same)}"))
    if others:
        print(dim(f"  left alone: {', '.join(others)}"))
    for name in others:
        if name.endswith((".py", ".mpy")) and name not in SOURCE_ONLY:
            print(yellow(f"  ! {name} isn't part of the display code. It's left alone; "
                         "delete it by hand if it's a leftover."))
    print()


def settings_keys(path: Path) -> set[str]:
    """Names set to something non-empty. Values are never read out."""
    keys = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)", line)
        if match and match.group(2).split("#")[0].strip() not in ("", '""', "''"):
            keys.add(match.group(1))
    return keys


def check_settings(device: Device):
    path = device.root / "settings.toml"
    print(bold("settings.toml") + dim("  (never written by this script)"))
    if not path.is_file():
        print(red("  ! Missing, so the board can't join WiFi. Copy "
                  "display/settings.template.toml onto the drive and fill it in."))
        print()
        return
    keys = settings_keys(path)
    problems = [f"{key} isn't set, so the board can't join WiFi."
                for key in ("WIFI_SSID", "WIFI_PASSWORD") if key not in keys]
    if "LOCATION" not in keys and not {"LATITUDE", "LONGITUDE"} <= keys:
        problems.append("No LOCATION (or LATITUDE + LONGITUDE): no temperature, and the clock "
                        "runs on TZ_OFFSET, or UTC without it.")
    for problem in problems:
        print(yellow(f"  ! {problem}"))
    if not {"MUNI_API_KEY", "MUNI_STOP_CODE"} <= keys:
        print(dim("  MUNI_API_KEY and MUNI_STOP_CODE aren't both set: the departures row "
                  "stays empty."))
    if not problems:
        print(green("  WiFi and location are set."))
    print(dim("  See display/settings.template.toml for every setting."))
    print()


def missing_libs(device: Device) -> list[str]:
    lib = device.root / "lib"
    return [name for name in REQUIRED_LIBS
            if not ((lib / name).is_dir() or (lib / f"{name}.mpy").is_file()
                    or (lib / f"{name}.py").is_file())]


def show_libs(missing: list[str]):
    print(bold("lib/"))
    if missing:
        print(yellow(f"  ! Missing: {', '.join(missing)}. The code won't start without them; "
                     "circup is offered after the copy."))
    else:
        print(green("  Every library the display imports is there."))
    print()


def show_diffs(device: Device, steps: list[Step]):
    for s in steps:
        if s.action not in ("add", "replace") or s.item.source.suffix not in TEXT_SUFFIXES:
            continue
        item = s.item
        # The board's copy of this source: the file itself, or the .py its .mpy replaces.
        old_name = item.shadow if item.dest.endswith(".mpy") else item.dest
        old_path = device.root / old_name
        new_lines = item.source.read_text(encoding="utf-8", errors="replace").splitlines()
        print(bold(f"--- {item.dest}"))
        if old_path.is_file():
            old_lines = old_path.read_text(encoding="utf-8", errors="replace").splitlines()
        elif item.dest.endswith(".mpy") and (device.root / item.dest).is_file():
            print(dim("  The board only has a compiled copy; there's no source to compare.\n"))
            continue
        else:
            old_lines = []
        diff = list(difflib.unified_diff(old_lines, new_lines, f"board/{old_name}",
                                         rel(item.source), lineterm=""))
        if not diff:
            print(dim(f"  Same source as the board's {old_name}; only the compiled form is new.\n"))
            continue
        for line in diff[2:]:
            if line.startswith("@@"):
                print(cyan(line))
            elif line.startswith("+"):
                print(green(line))
            elif line.startswith("-"):
                print(red(line))
            else:
                print(line)
        print()


# --- Writing -----------------------------------------------------------------

def check_space(device: Device, steps: list[Step]):
    # Deletes happen after the writes, so only replaced files free room in time.
    # The 4 KB per file covers rounding up to whole clusters.
    needed = sum(len(s.item.data) + 4096 for s in steps if s.action in ("add", "replace"))
    needed -= sum(s.old_size for s in steps if s.action == "replace")
    free = shutil.disk_usage(device.root).free
    if needed > free:
        raise Abort(f"Not enough room on {device.root}: this needs about {kb(needed)} and "
                    f"{kb(free)} is free. Nothing was written.")


def backup(device: Device, steps: list[Step]) -> Path | None:
    saving = [s for s in steps if s.action in ("replace", "delete")]
    if not saving:
        return None
    folder = BACKUP_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{device.uid}"
    for s in saving:
        target = folder / s.dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(device.root / s.dest, target)
    shutil.copy2(device.root / "boot_out.txt", folder / "boot_out.txt")
    return folder


def write_file(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def apply(device: Device, steps: list[Step], saved: Path | None):
    writes = [s for s in steps if s.action in ("add", "replace")]
    deletes = [s for s in steps if s.action == "delete"]
    # The board restarts whenever a file changes. Modules go first, then the
    # .py files they replace, and code.py last, so the board never runs new
    # code.py on top of old modules.
    order = ([s for s in writes if s.dest not in SOURCE_ONLY] + deletes
             + [s for s in writes if s.dest in SOURCE_ONLY])
    current = None
    try:
        for s in order:
            current = s
            target = device.root / s.dest
            if s.action == "delete":
                target.unlink()
                print(f"  {red('deleted')} {s.dest}")
            else:
                write_file(target, s.item.data)
                print(f"  {green('wrote  ')} {s.dest}")
    except (OSError, KeyboardInterrupt) as e:
        reason = "Interrupted" if isinstance(e, KeyboardInterrupt) else f"Failed on {current.dest}: {e}"
        hint = ""
        if isinstance(e, PermissionError) or getattr(e, "errno", None) == 30:
            hint = ("\nCIRCUITPY may be read-only to this computer: a boot.py that remounts "
                    "storage for the board does that.")
        restore = f" or copy {rel(saved)}/ back onto the drive to undo it" if saved else ""
        raise Abort(f"{reason}{hint}\nThe board is part-way through the update. Run the deploy "
                    f"again to finish it{restore}.")

    if hasattr(os, "sync"):
        os.sync()
    bad = [s.dest for s in writes if (device.root / s.dest).read_bytes() != s.item.data]
    bad += [s.dest for s in deletes if (device.root / s.dest).exists()]
    if bad:
        raise Abort(f"Reading back didn't match for: {', '.join(bad)}. Run the deploy again.")
    print(green(f"  Read back and verified {len(writes)} written, {len(deletes)} deleted."))


def offer_libs(device: Device, missing: list[str]):
    if not missing:
        return
    manual = f"circup --path {device.root} install {' '.join(missing)}"
    circup = shutil.which("circup")
    print()
    if circup is None:
        print(yellow(f"Libraries are still missing. Install circup (pip install circup), then:\n"
                     f"  {manual}"))
        return
    print(f"  {manual}")
    if not confirm(f"Install the {len(missing)} missing libraries with circup now?"):
        print(f"Skipped. The display won't start until they're installed.")
        return
    result = subprocess.run([circup, "--path", str(device.root), "install", *missing])
    if result.returncode != 0:
        print(red(f"circup exited with {result.returncode}. Try again with:\n  {manual}"))


# --- Main --------------------------------------------------------------------

def run(args):
    print(bold("on-air display deploy") + "\n")
    device = choose_device(args.drive)
    confirm_device(device, args.dry_run)

    print(f"{bold('Source'):<14} {source_summary()}")
    if args.no_compile:
        mpy_cross = None
        print(f"{bold('Compiler'):<14} none: copying .py source (--no-compile)")
    else:
        mpy_cross, version = get_mpy_cross(device, args.mpy_cross)
        print(f"{bold('Compiler'):<14} {version}")
    items = build(mpy_cross)
    modules = sum(1 for i in items if i.dest.endswith(".mpy"))
    if modules:
        print(dim(f"  compiled {modules} modules; code.py stays source"))
    print()

    steps = plan(device, items)
    show_plan(device, steps, untouched(device, steps))
    check_settings(device)
    missing = missing_libs(device)
    show_libs(missing)

    if args.dry_run:
        print("Dry run: nothing was written.")
        return

    writes = sum(1 for s in steps if s.action in ("add", "replace"))
    deletes = sum(1 for s in steps if s.action == "delete")
    if writes or deletes:
        check_space(device, steps)
        question = f"Write {writes} file(s)" + (f" and delete {deletes}" if deletes else "")
        while True:
            answer = ask(f"{question} on {device.root}?", "y/N/d = show diffs")
            if answer == "d":
                print()
                show_diffs(device, steps)
                continue
            if answer not in ("y", "yes"):
                raise Abort("Stopped; nothing was written.")
            break
        print()
        saved = backup(device, steps)
        if saved:
            print(f"Backed up what's being replaced or deleted to {rel(saved)}/")
        apply(device, steps, saved)
        remember(device)
    else:
        print(green("The board already has this exact code."))

    offer_libs(device, missing)
    print()
    print(green("Done.") + " The board restarts on its own once the files settle; its serial "
          "console shows it booting.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        epilog="Run with no arguments for the usual interactive deploy.")
    parser.add_argument("--drive", metavar="PATH",
                        help="the board's drive or mount point, e.g. D: or /Volumes/CIRCUITPY")
    parser.add_argument("--no-compile", action="store_true",
                        help="copy .py source instead of compiling modules to .mpy")
    parser.add_argument("--mpy-cross", metavar="PATH",
                        help="use this mpy-cross instead of the one in .deploy/mpy-cross/")
    parser.add_argument("--dry-run", action="store_true", help="show the plan; write nothing")
    args = parser.parse_args()
    try:
        run(args)
    except Abort as e:
        print(red(str(e)), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(red("\nStopped; nothing was written."), file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
