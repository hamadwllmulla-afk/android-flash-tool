#!/usr/bin/env python3
"""Flash firmware and images on Android phones via their download/bootloader mode.

Two backends are supported:

* Samsung Download mode (Odin) through Heimdall. The partition map comes from
  the .pit file that ships in the firmware (or from the phone itself), so no
  model is hard-coded: the same command works on any Galaxy phone or tablet.
* Fastboot, used by most other Android brands (and by Samsung only with an
  unlocked bootloader and a fastboot-capable boot image). Custom images can be
  flashed with `flash-image --backend fastboot`.

Runs on Windows, macOS, and Linux. Typical use:

    # 1. Check what is connected, and in which mode
    python android_flash.py detect

    # 2. See what would be flashed, without touching the phone
    python android_flash.py plan  C:\\Users\\you\\Downloads\\SM-A145P_firmware

    # 3. Flash it
    python android_flash.py flash C:\\Users\\you\\Downloads\\SM-A145P_firmware --yes

    # Flash one custom image (TWRP, Magisk-patched boot, ...)
    python android_flash.py flash-image RECOVERY=twrp.img --yes
    python android_flash.py flash-image BOOT=magisk_patched.img --yes

    # A non-Samsung phone in fastboot
    python android_flash.py flash-image BOOT=boot.img --backend fastboot --yes

Safety rules baked in:
  * `plan` is read-only; `flash` only writes with --yes (and asks you to type
    FLASH unless --force).
  * Images with no matching partition in the PIT are skipped, never guessed.
  * HOME_CSC is preferred so your data is kept; CSC (which wipes) needs --wipe.
  * Nothing is repartitioned unless you explicitly ask with --repartition.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------
# Tool discovery (Heimdall, fastboot, adb, lz4)
# --------------------------------------------------------------------------

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
IS_WINDOWS = os.name == "nt"


def _env_dir(name: str, fallback: Path) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else fallback


if IS_WINDOWS:
    _LOCALAPPDATA = _env_dir("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    _PROGRAMFILES = _env_dir("ProgramFiles", Path(r"C:\Program Files"))
    _PROGRAMFILES_X86 = _env_dir("ProgramFiles(x86)", Path(r"C:\Program Files (x86)"))

    HEIMDALL_CANDIDATES = [
        str(BASE_DIR / "tools" / "heimdall" / "heimdall.exe"),
        str(BASE_DIR / "heimdall.exe"),
        str(Path.home() / "Downloads" / "Heimdall Suite" / "heimdall.exe"),
        str(Path.home() / "Downloads" / "heimdall" / "heimdall.exe"),
        str(_PROGRAMFILES / "Heimdall" / "heimdall.exe"),
        str(_PROGRAMFILES_X86 / "Heimdall" / "heimdall.exe"),
        r"C:\Heimdall\heimdall.exe",
    ]

    FASTBOOT_CANDIDATES = [
        str(BASE_DIR / "tools" / "platform-tools" / "fastboot.exe"),
        str(_LOCALAPPDATA / "Android" / "Sdk" / "platform-tools" / "fastboot.exe"),
        str(Path.home() / "platform-tools" / "fastboot.exe"),
        r"C:\platform-tools\fastboot.exe",
        r"C:\Android\platform-tools\fastboot.exe",
    ]

    ADB_CANDIDATES = [
        str(BASE_DIR / "tools" / "platform-tools" / "adb.exe"),
        str(_LOCALAPPDATA / "Android" / "Sdk" / "platform-tools" / "adb.exe"),
        str(Path.home() / "platform-tools" / "adb.exe"),
        r"C:\platform-tools\adb.exe",
        r"C:\Android\platform-tools\adb.exe",
    ]

    LZ4_CANDIDATES = [
        str(BASE_DIR / "tools" / "lz4" / "lz4.exe"),
        str(BASE_DIR / "lz4.exe"),
        r"C:\Program Files\lz4\lz4.exe",
    ]
else:
    HEIMDALL_CANDIDATES = [
        "/Applications/OdinMac.app/Contents/Resources/heimdall",
        str(Path.home() / "Applications/OdinMac.app/Contents/Resources/heimdall"),
        "/opt/homebrew/bin/heimdall",
        "/usr/local/bin/heimdall",
        str(Path.home() / ".local/bin/heimdall"),
        "/usr/bin/heimdall",
        str(BASE_DIR / "tools" / "heimdall" / "heimdall"),
    ]

    FASTBOOT_CANDIDATES = [
        str(Path.home() / "Library/Android/sdk/platform-tools/fastboot"),
        str(Path.home() / "Android/Sdk/platform-tools/fastboot"),
        "/opt/homebrew/bin/fastboot",
        "/usr/local/bin/fastboot",
        str(Path.home() / ".local/bin/fastboot"),
        "/usr/bin/fastboot",
    ]

    ADB_CANDIDATES = [
        str(Path.home() / "Library/Android/sdk/platform-tools/adb"),
        str(Path.home() / "Android/Sdk/platform-tools/adb"),
        "/opt/homebrew/bin/adb",
        "/usr/local/bin/adb",
        str(Path.home() / ".local/bin/adb"),
        "/usr/bin/adb",
    ]

    LZ4_CANDIDATES = [
        "/usr/local/bin/lz4",
        "/opt/homebrew/bin/lz4",
        str(Path.home() / "bin/lz4"),
        str(BASE_DIR / "tools" / "lz4"),
    ]

IMAGE_SUFFIXES = (".img", ".bin", ".mbn", ".elf", ".rfs", ".dat", ".tar", ".lz4")

# USB vendor/product pairs that identify a phone's current mode.
USB_MODES = {
    (0x04E8, 0x685D): "Samsung Download (Odin/Heimdall)",
    (0x04E8, 0x6860): "Samsung MTP/ADB (normal Android)",
    (0x05C6, 0x9008): "Qualcomm EDL (9008)",
    (0x0E8D, 0x2000): "MediaTek Preloader",
    (0x0E8D, 0x0003): "MediaTek BROM",
    (0x18D1, 0x4EE0): "Fastboot",
    (0x18D1, 0xD00D): "FastbootD (userspace)",
    (0x18D1, 0x4EE1): "Fastboot (alternate)",
    (0x18D1, 0x4EE2): "Fastboot (alternate)",
}


def find_tool(explicit: str | None, candidates: list[str], name: str,
              required: bool = True) -> str | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.exists():
            sys.exit(f"{name} not found at {path}")
        return str(path)
    for candidate in candidates:
        if os.path.isfile(candidate) and (IS_WINDOWS or os.access(candidate, os.X_OK)):
            return candidate
    found = shutil.which(name)
    if found:
        return found
    if not required:
        return None
    if IS_WINDOWS:
        hint = {
            "heimdall": "Download Heimdall Suite for Windows and put heimdall.exe in "
                        "tools\\heimdall or on PATH: https://glassechidna.com.au/heimdall/\n",
            "fastboot": "Install Android platform-tools: winget install Google.PlatformTools\n",
            "adb": "Install Android platform-tools: winget install Google.PlatformTools\n",
        }.get(name, "Install lz4 for Windows and put lz4.exe in tools\\lz4 or on PATH.\n")
    else:
        hint = {
            "heimdall": "Install OdinMac (it bundles Heimdall): "
                        "https://github.com/h4rithd/OdinMac/releases\n",
            "fastboot": "Install Android platform-tools: `brew install android-platform-tools`\n",
            "adb": "Install Android platform-tools: `brew install android-platform-tools`\n",
        }.get(name, "Install lz4, e.g. `brew install lz4`.\n")
    sys.exit(f"{name} was not found.\nLooked in: {', '.join(candidates)}\n{hint}")



# --------------------------------------------------------------------------
# PIT parsing (the partition table that makes this work on every model)
# --------------------------------------------------------------------------

PIT_MAGIC = 0x12349876
PIT_HEADER_SIZE = 0x1C
PIT_ENTRY_SIZE = 132


@dataclass
class PitEntry:
    index: int
    binary_type: int
    device_type: int
    identifier: int
    attributes: int
    update_attribute: int
    block_size: int
    block_count: int
    file_offset: int
    file_size: int
    name: str
    filename: str
    fstype: str


@dataclass
class Pit:
    path: str
    board: str
    entries: list[PitEntry]

    @property
    def by_name(self) -> dict[str, PitEntry]:
        return {e.name.lower(): e for e in self.entries if e.name}

    @property
    def by_filename(self) -> dict[str, PitEntry]:
        return {e.filename.lower(): e for e in self.entries if e.filename and e.name}


def parse_pit(path: str) -> Pit:
    data = Path(path).read_bytes()
    if len(data) < PIT_HEADER_SIZE + PIT_ENTRY_SIZE:
        raise ValueError("file is too small to be a PIT")
    magic, count = int.from_bytes(data[0:4], "little"), int.from_bytes(data[4:8], "little")
    if magic != PIT_MAGIC:
        raise ValueError(f"bad PIT magic 0x{magic:08x}")
    board = data[16:24].split(b"\0")[0].decode(errors="replace")
    entries: list[PitEntry] = []
    for i in range(count):
        off = PIT_HEADER_SIZE + i * PIT_ENTRY_SIZE
        if off + PIT_ENTRY_SIZE > len(data):
            break
        fields = [int.from_bytes(data[off + 4 * j: off + 4 * j + 4], "little") for j in range(9)]
        name = data[off + 36: off + 68].split(b"\0")[0].decode(errors="replace")
        filename = data[off + 68: off + 100].split(b"\0")[0].decode(errors="replace")
        fstype = data[off + 100: off + 132].split(b"\0")[0].decode(errors="replace")
        entries.append(PitEntry(i, *fields, name, filename, fstype))
    if not entries:
        raise ValueError("PIT has no entries")
    return Pit(path, board, entries)


# --------------------------------------------------------------------------
# Firmware discovery and image -> partition mapping
# --------------------------------------------------------------------------

SLOT_ORDER = {"BL": 0, "AP": 1, "CP": 2, "CSC": 3, "CUSTOM": 4, "OTHER": 5}


@dataclass
class FirmwareFile:
    path: Path
    slot: str  # BL / AP / CP / CSC / OTHER


@dataclass
class PlannedImage:
    partition: str
    member: str | None  # name inside the tar, None for a loose file
    archive: Path | None  # None for a loose file
    source: Path  # archive or the loose file itself
    slot: str
    compressed_bytes: int
    pit_index: int
    output: Path | None = None


def classify(path: Path) -> str:
    name = path.name.upper()
    for slot in ("HOME_CSC", "CSC", "BL", "AP", "CP", "USERDATA"):
        if name.startswith(slot + "_") or name == slot:
            return "CSC" if slot == "HOME_CSC" else slot
    return "OTHER"


def collect_firmware(inputs: list[str], wipe: bool, all_files: bool = False) -> list[FirmwareFile]:
    """Expand folders/files into a slot-ordered firmware list."""
    found: list[FirmwareFile] = []
    for item in inputs:
        path = Path(item).expanduser()
        if not path.exists():
            sys.exit(f"not found: {path}")
        if path.is_dir():
            for child in sorted(path.iterdir()):
                if child.is_file() and child.name.lower().endswith((".tar.md5", ".tar")):
                    found.append(FirmwareFile(child, classify(child)))
                elif child.is_dir() and child.name.upper().startswith("AP_"):
                    # Some firmware folders keep AP contents in a subfolder.
                    for grandchild in sorted(child.iterdir()):
                        if grandchild.is_file() and grandchild.name.lower().endswith((".tar.md5", ".tar")):
                            found.append(FirmwareFile(grandchild, classify(grandchild)))
        else:
            slot = classify(path) if path.name.lower().endswith((".tar.md5", ".tar")) else "CUSTOM"
            found.append(FirmwareFile(path, slot))

    if not found:
        sys.exit("no firmware .tar.md5 files found")

    found.sort(key=lambda f: (SLOT_ORDER.get(f.slot, 9), f.path.name))
    if all_files:
        return found
    return choose_csc(found, wipe)


def choose_csc(found: list[FirmwareFile], wipe: bool) -> list[FirmwareFile]:
    """Pick HOME_CSC (keeps data) unless the caller explicitly wants a wipe."""
    has_home = any(f.path.name.upper().startswith("HOME_CSC_") for f in found)
    has_csc = any(f.path.name.upper().startswith("CSC_") for f in found)
    if has_home and has_csc:
        if wipe:
            found = [f for f in found if not f.path.name.upper().startswith("HOME_CSC_")]
            print("Using CSC (this wipes user data, as requested by --wipe).")
        else:
            found = [f for f in found if not f.path.name.upper().startswith("CSC_")]
            print("Using HOME_CSC (keeps user data; pass --wipe to use CSC instead).")
    elif has_csc and not has_home and not wipe:
        print("WARNING: only CSC is present, and CSC performs a factory wipe.")
        print("         Pass --wipe to acknowledge, or add the HOME_CSC file.")
        sys.exit(2)
    return found


def normalize_stem(name: str) -> str:
    name = os.path.basename(name)
    for suffix in (".lz4", ".img", ".bin", ".mbn", ".elf", ".rfs", ".dat", ".tar"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


# Common Odin filenames that do not equal their partition name.
ALIASES = {
    "non_hlos": "apnhlos",
    "nonhlos": "apnhlos",
    "lk_verified": "lk",
    "spmfw_verified": "spmfw",
    "scp_verified": "scp1",
    "sspm_verified": "sspm_1",
    "tee_verified": "tee1",
    "gz_verified": "gz1",
    "md1img": "md1img",
    "modem": "modem",
    "vbmeta_system": "vbmeta_system",
    "vbmeta_vendor": "vbmeta_vendor",
    "up_param": "up_param",
    "sec_efs": "sec_efs",
    "md_udc": "md_udc",
}


def map_partition(name: str, pit: Pit) -> str | None:
    """Find the PIT partition for an image name, or None if it is not one."""
    base = os.path.basename(name)
    by_filename = pit.by_filename
    by_name = pit.by_name

    for candidate in (base, base[:-4] if base.lower().endswith(".lz4") else base):
        hit = by_filename.get(candidate.lower())
        if hit:
            return hit.name

    stem = normalize_stem(base)
    if stem in by_name:
        return by_name[stem].name
    alias = ALIASES.get(stem)
    if alias and alias in by_name:
        return by_name[alias].name
    # e.g. "lk-verified" -> "lk_verified" already handled; try a looser match.
    for part in by_name:
        if stem.startswith(part + "_") or stem.endswith("_" + part):
            return by_name[part].name
    return None


def plan_images(firmware: list[FirmwareFile], pit: Pit, verbose: bool = True) -> list[PlannedImage]:
    selected: dict[str, PlannedImage] = {}
    skipped: list[str] = []

    for fw in firmware:
        if fw.path.name.lower().endswith((".tar.md5", ".tar")):
            try:
                with tarfile.open(fw.path, "r:*") as tar:
                    members = [m for m in tar.getmembers() if m.isfile()]
            except (tarfile.TarError, OSError) as exc:
                sys.exit(f"cannot read {fw.path.name}: {exc}")
            for member in members:
                if not member.name.lower().endswith(IMAGE_SUFFIXES):
                    continue
                partition = map_partition(member.name, pit)
                if not partition:
                    if verbose and member.size > 0:
                        skipped.append(f"{fw.path.name}: {member.name}")
                    continue
                candidate = PlannedImage(
                    partition=partition,
                    member=member.name,
                    archive=fw.path,
                    source=fw.path,
                    slot=fw.slot,
                    compressed_bytes=member.size,
                    pit_index=pit.by_name[partition.lower()].index,
                )
                _consider(selected, candidate, verbose)
        else:
            # Loose image next to the firmware (stock init_boot, TWRP, patched tar).
            if fw.path.suffix.lower() in (".img", ".bin", ".mbn", ".elf", ".lz4"):
                partition = map_partition(fw.path.name, pit)
                if partition:
                    candidate = PlannedImage(
                        partition=partition,
                        member=None,
                        archive=None,
                        source=fw.path,
                        slot=fw.slot,
                        compressed_bytes=fw.path.stat().st_size,
                        pit_index=pit.by_name[partition.lower()].index,
                    )
                    _consider(selected, candidate, verbose)
                elif verbose:
                    skipped.append(f"{fw.path.name}: (loose image, no PIT match)")

    if skipped and verbose:
        print(f"\nSkipped {len(skipped)} file(s) with no matching partition in the PIT:")
        for line in skipped[:8]:
            print("  -", line)
        if len(skipped) > 8:
            print(f"  ... and {len(skipped) - 8} more")

    return sorted(selected.values(), key=lambda i: i.pit_index)


def _consider(selected: dict[str, PlannedImage], candidate: PlannedImage, verbose: bool) -> None:
    existing = selected.get(candidate.partition)
    if existing is None:
        selected[candidate.partition] = candidate
        return
    if existing.slot == candidate.slot:
        # Prefer the bigger image if the same slot has two names for one partition.
        if candidate.compressed_bytes > existing.compressed_bytes:
            if verbose:
                print(f"  ! {candidate.partition}: using {candidate.member} over {existing.member}")
            selected[candidate.partition] = candidate
        return
    # Later slot wins (BL < AP < CP < CSC), matching Odin's order.
    if SLOT_ORDER.get(candidate.slot, 9) >= SLOT_ORDER.get(existing.slot, 9):
        if verbose:
            print(
                f"  ! {candidate.partition}: {candidate.slot} image overrides "
                f"{existing.slot} image"
            )
        selected[candidate.partition] = candidate


def find_pit(firmware: list[FirmwareFile], explicit: str | None, work: Path) -> Pit:
    if explicit:
        return parse_pit(str(Path(explicit).expanduser()))
    # A .pit sitting next to the firmware.
    for fw in firmware:
        beside = fw.path.parent.glob("*.pit")
        for pit_file in beside:
            return parse_pit(str(pit_file))
    # The PIT usually lives inside the CSC archive.
    for fw in firmware:
        if not fw.path.name.lower().endswith((".tar.md5", ".tar")):
            continue
        try:
            with tarfile.open(fw.path, "r:*") as tar:
                for member in tar.getmembers():
                    if member.isfile() and member.name.lower().endswith(".pit"):
                        out = work / os.path.basename(member.name)
                        with tar.extractfile(member) as src, open(out, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        print(f"Read partition table from {fw.path.name}: {member.name}")
                        return parse_pit(str(out))
        except (tarfile.TarError, OSError):
            continue
    sys.exit(
        "no .pit file found in the firmware.\n"
        "Pass --pit /path/to/file.pit, or connect the phone in Download mode and "
        "use `pit --from-device`."
    )


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit != "GB" else f"{n / 1024:.1f} GB"
        n /= 1024
    return f"{n:.0f} B"


# --------------------------------------------------------------------------
# LZ4 frame decompression (built in, so no external lz4 binary is needed)
# --------------------------------------------------------------------------

LZ4_FRAME_MAGIC = 0x184D2204
LZ4_SKIPPABLE_MASK = 0xFFFFFFF0
LZ4_SKIPPABLE_MAGIC = 0x184D2A50
LZ4_WINDOW = 65536


def _lz4_block(src: bytes, history: bytes) -> bytes:
    """Decode one LZ4 block, letting matches reach into the previous window."""
    out = bytearray(history)
    i = 0
    end = len(src)
    while i < end:
        token = src[i]
        i += 1

        literals = token >> 4
        if literals == 15:
            while True:
                extra = src[i]
                i += 1
                literals += extra
                if extra != 255:
                    break
        if i + literals > end:
            raise ValueError("LZ4 block ends inside its literals")
        out += src[i:i + literals]
        i += literals
        if i >= end:
            break

        if i + 2 > end:
            raise ValueError("LZ4 block ends before its match offset")
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError("LZ4 match offset is out of range")

        length = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                extra = src[i]
                i += 1
                length += extra
                if extra != 255:
                    break

        start = len(out) - offset
        if offset >= length:
            out += out[start:start + length]
        else:
            pattern = bytes(out[start:])
            whole, rest = divmod(length, offset)
            out += pattern * whole + pattern[:rest]
    return bytes(out)


def lz4_decompress_file(src: Path, dst: Path) -> None:
    """Decompress an LZ4 frame file without any external program."""
    with open(src, "rb") as reader, open(dst, "wb") as writer:
        history = b""
        while True:
            magic_bytes = reader.read(4)
            if not magic_bytes:
                break
            if len(magic_bytes) < 4:
                raise ValueError("truncated LZ4 frame")
            magic = int.from_bytes(magic_bytes, "little")
            if magic & LZ4_SKIPPABLE_MASK == LZ4_SKIPPABLE_MAGIC:
                size_bytes = reader.read(4)
                if len(size_bytes) < 4:
                    raise ValueError("truncated skippable LZ4 frame")
                skip = int.from_bytes(size_bytes, "little")
                reader.seek(skip, 1)
                continue
            if magic != LZ4_FRAME_MAGIC:
                raise ValueError(f"not an LZ4 frame (magic 0x{magic:08x})")

            descriptor = reader.read(2)
            if len(descriptor) < 2:
                raise ValueError("truncated LZ4 frame header")
            flg, _bd = descriptor[0], descriptor[1]
            if (flg >> 6) != 1:
                raise ValueError("unsupported LZ4 frame version")
            has_block_checksum = bool(flg & 0x10)
            has_content_size = bool(flg & 0x08)
            has_content_checksum = bool(flg & 0x04)
            has_dict_id = bool(flg & 0x01)

            if has_content_size:
                reader.read(8)
            if has_dict_id:
                reader.read(4)
            reader.read(1)  # header checksum

            while True:
                size_bytes = reader.read(4)
                if len(size_bytes) < 4:
                    raise ValueError("truncated LZ4 block header")
                size = int.from_bytes(size_bytes, "little")
                if size == 0:
                    break
                uncompressed = bool(size & 0x80000000)
                size &= 0x7FFFFFFF
                block = reader.read(size)
                if len(block) != size:
                    raise ValueError("truncated LZ4 block")
                if has_block_checksum:
                    reader.read(4)
                if uncompressed:
                    writer.write(block)
                    history = (history + block)[-LZ4_WINDOW:]
                else:
                    decoded = _lz4_block(block, history)
                    writer.write(decoded[len(history):])
                    history = decoded[-LZ4_WINDOW:]
            if has_content_checksum:
                reader.read(4)


def extract_images(images: list[PlannedImage], work: Path, lz4: str | None, force_space: bool) -> None:
    def expanded(image: PlannedImage) -> float:
        name = (image.member or image.source.name).lower()
        return image.compressed_bytes * (2.6 if name.endswith(".lz4") else 1.05)

    need = int(sum(expanded(i) for i in images))
    free = shutil.disk_usage(work).free
    if free < need + 500 * 1024 * 1024:
        message = (
            f"Not enough disk space: need about {human(need)}, have {human(free)} free.\n"
            "Free space, or pass --force-space to try anyway."
        )
        if force_space:
            print("WARNING: " + message)
        else:
            sys.exit(message)

    for n, image in enumerate(images, 1):
        out_dir = work / "images"
        out_dir.mkdir(parents=True, exist_ok=True)
        if image.archive is not None:
            name = os.path.basename(image.member or "image")
            raw = out_dir / f"{image.partition}_{name}"
            print(f"[{n}/{len(images)}] extracting {image.partition:<14} {name} ({human(image.compressed_bytes)})")
            with tarfile.open(image.archive, "r:*") as tar:
                member = tar.getmember(image.member)
                with tar.extractfile(member) as src, open(raw, "wb") as dst:
                    copied = 0
                    next_mark = 0.05
                    while True:
                        chunk = src.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        dst.write(chunk)
                        copied += len(chunk)
                        if member.size > 400 * 1024 * 1024:
                            pct = copied / member.size
                            if pct >= next_mark:
                                print(f"           {pct * 100:3.0f}%", flush=True)
                                next_mark += 0.05
        else:
            raw = out_dir / image.source.name
            shutil.copyfile(image.source, raw)

        if raw.name.lower().endswith(".lz4"):
            final = raw.with_suffix("")
            print(f"           decompressing {raw.name} -> {final.name}")
            if lz4:
                with open(final, "wb") as handle:
                    result = subprocess.run(
                        [lz4, "-dc", str(raw)],
                        stdout=handle,
                        stderr=subprocess.PIPE,
                    )
                if result.returncode != 0:
                    sys.exit(f"lz4 failed: {result.stderr.decode(errors='replace').strip()}")
            else:
                try:
                    lz4_decompress_file(raw, final)
                except ValueError as exc:
                    sys.exit(f"Could not decompress {raw.name}: {exc}")
            raw.unlink()
            image.output = final
        else:
            image.output = raw


# --------------------------------------------------------------------------
# Heimdall calls
# --------------------------------------------------------------------------

def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    if IS_WINDOWS and "creationflags" not in kwargs:
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


# --------------------------------------------------------------------------
# Detecting which mode the connected phone is in
# --------------------------------------------------------------------------

def usb_modes() -> list[tuple[int, int, str]]:
    """List USB devices as (vendor, product, name), cross-platform."""
    entries: list[tuple[int, int, str]] = []
    if sys.platform == "darwin":
        try:
            out = run(["ioreg", "-p", "IOUSB", "-l", "-w", "0"],
                      capture_output=True, text=True).stdout
        except OSError:
            return entries
        # Each +-o line starts a new device; its properties follow it.
        for block in re.split(r"\n(?=\s*\|?\s*\+-o )", out):
            vid = re.search(r'"idVendor"\s*=\s*(\d+)', block)
            pid = re.search(r'"idProduct"\s*=\s*(\d+)', block)
            if not (vid and pid):
                continue
            name = re.search(r'"USB Product Name"\s*=\s*"([^"]*)"', block)
            entries.append((int(vid.group(1)), int(pid.group(1)),
                            name.group(1) if name else ""))
    elif sys.platform == "win32":
        script = (
            "$ErrorActionPreference='SilentlyContinue';"
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            "Get-CimInstance Win32_PnPEntity | "
            "Where-Object { $_.DeviceID -match 'VID_[0-9A-Fa-f]{4}&PID_[0-9A-Fa-f]{4}' } | "
            "ForEach-Object { $_.DeviceID + '|' + $_.Name }"
        )
        try:
            out = run(["powershell", "-NoProfile", "-NonInteractive",
                       "-ExecutionPolicy", "Bypass", "-Command", script],
                      capture_output=True, text=True, encoding="utf-8",
                      errors="replace").stdout
        except OSError:
            return entries
        for line in out.splitlines():
            match = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})\|(.*)", line)
            if match:
                entries.append((int(match.group(1), 16), int(match.group(2), 16),
                                match.group(3).strip()))
    elif sys.platform.startswith("linux"):
        try:
            out = run(["lsusb"], capture_output=True, text=True).stdout
        except OSError:
            return entries
        for line in out.splitlines():
            match = re.search(r"ID ([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*(.*)", line)
            if match:
                entries.append((int(match.group(1), 16), int(match.group(2), 16),
                                match.group(3).strip()))
    # De-duplicate while keeping order.
    seen = set()
    unique = []
    for entry in entries:
        if entry[:2] not in seen:
            seen.add(entry[:2])
            unique.append(entry)
    return unique


def fastboot_devices(fastboot: str) -> list[str]:
    result = run([fastboot, "devices"], capture_output=True, text=True)
    serials = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if parts:
            serials.append(parts[0])
    return serials


def adb_devices(adb: str) -> list[tuple[str, str]]:
    result = run([adb, "devices"], capture_output=True, text=True)
    found = []
    for line in result.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[0] != "List":
            found.append((parts[0], parts[1]))
    return found


def print_usb_modes() -> bool:
    """Print attached USB devices and return True if a phone mode was seen."""
    modes = usb_modes()
    print("USB devices:")
    if not modes:
        print("  (none found)")
        return False
    found = False
    for vid, pid, name in modes:
        mode = USB_MODES.get((vid, pid), "")
        line = f"  {vid:04x}:{pid:04x}  {name or '(unnamed device)'}"
        if mode:
            line += f"  ->  {mode}"
            found = True
        print(line)
    return found


def cmd_detect(args, heimdall: str | None, lz4: str | None = None) -> int:
    found = print_usb_modes()

    if heimdall:
        print("\nSamsung Download mode (Heimdall):")
        if detect(heimdall):
            found = True
    else:
        print("\nHeimdall not found; Samsung Download mode cannot be checked.")

    fastboot = find_tool(args.fastboot, FASTBOOT_CANDIDATES, "fastboot", required=False)
    if fastboot:
        print("\nFastboot:")
        devices = fastboot_devices(fastboot)
        if devices:
            found = True
            for serial in devices:
                print(f"  {serial}")
        else:
            print("  (no fastboot device)")
    else:
        print("\nFastboot not installed (optional, for non-Samsung phones).")

    adb = find_tool(args.adb, ADB_CANDIDATES, "adb", required=False)
    if adb:
        print("\nADB (normal boot / recovery / sideload):")
        devices = adb_devices(adb)
        if devices:
            found = True
            for serial, state in devices:
                print(f"  {serial}  {state}")
        else:
            print("  (no ADB device)")
    else:
        print("\nADB not installed (optional).")

    print("\nHow to reach a flashing mode:")
    print("  Samsung: power off, hold Volume Up + Volume Down, connect USB, then press Volume Up.")
    print("  Most other brands: power off, hold Volume Down + Power (or Volume Up + Power).")
    if not found:
        print("\nNo phone detected. Connect a USB data cable (not charge-only).")
        print("If the screen is cyan and says '[Reboot Device - D2]', USB is disabled:")
        print("  that is Samsung's D2 lock, not Download mode. See README.md (The cyan D2 screen).")
    return 0 if found else 1



def detect(heimdall: str) -> bool:
    result = run([heimdall, "detect"], capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    ok = result.returncode == 0
    print(("Device detected: " if ok else "No download-mode device: ") + (output or "(no output)"))
    return ok


def wait_for_device(heimdall: str, seconds: int) -> bool:
    if seconds <= 0:
        return detect(heimdall)
    print("Waiting for a phone in Download mode…")
    print("  Power off, hold Volume Up + Volume Down, connect USB,")
    print("  then press Volume Up to confirm. Ctrl-C to stop.")
    deadline = time.time() + seconds
    while time.time() < deadline:
        if run([heimdall, "detect"], capture_output=True).returncode == 0:
            print("Device detected.")
            return True
        time.sleep(3)
    print("Timed out waiting for a device.")
    return False


def download_device_pit(heimdall: str, work: Path) -> Pit:
    out = work / "device.pit"
    result = run([heimdall, "download-pit", "--output", str(out), "--no-reboot"],
                 capture_output=True, text=True)
    if result.returncode != 0 or not out.exists():
        sys.exit("could not read the device PIT:\n" + (result.stdout + result.stderr).strip())
    return parse_pit(str(out))


def print_pit(pit: Pit) -> None:
    print(f"PIT: {pit.path}")
    print(f"Board/chipset: {pit.board or '(unknown)'}   Partitions: {len(pit.entries)}")
    print(f"{'#':>3}  {'partition':<18} {'file':<26} {'blocks':>10}")
    for e in pit.entries:
        if not e.name:
            continue
        print(f"{e.index:>3}  {e.name:<18} {e.filename:<26} {e.block_count:>10}")


def print_plan(images: list[PlannedImage], pit: Pit) -> None:
    origin = f" (from PIT with {len(pit.entries)} entries)" if pit.entries else ""
    print(f"\nPlan for {len(images)} partition(s){origin}:")
    print(f"  {'partition':<18} {'source':<26} {'slot':<5} {'size':>10}")
    for image in images:
        name = image.member or image.source.name
        print(f"  {image.partition:<18} {name:<26} {image.slot:<5} {human(image.compressed_bytes):>10}")
    total = sum(i.compressed_bytes for i in images)
    print(f"  {'':<18} {'':<26} {'':<5} {human(total):>10} compressed")


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def cmd_pit(args, heimdall: str | None, lz4: str | None = None) -> int:
    with tempfile.TemporaryDirectory(prefix="odin-pit-") as tmp:
        work = Path(tmp)
        if args.file:
            pit = parse_pit(str(Path(args.file).expanduser()))
        elif args.from_device:
            if not heimdall:
                sys.exit("Heimdall is required to download the PIT from a phone.")
            if not wait_for_device(heimdall, args.wait):
                return 1
            pit = download_device_pit(heimdall, work)
        else:
            firmware = collect_firmware(args.firmware, wipe=False, all_files=True) if args.firmware else []
            pit = find_pit(firmware, args.pit, work)
        print_pit(pit)
        if args.save:
            shutil.copyfile(pit.path, args.save)
            print(f"\nSaved PIT to {args.save}")
    return 0


def _prepare(args, heimdall: str, lz4: str, work: Path):
    all_firmware = collect_firmware(args.firmware, wipe=args.wipe, all_files=True)
    pit = find_pit(all_firmware, args.pit, work)
    firmware = choose_csc(all_firmware, args.wipe)
    images = plan_images(firmware, pit, verbose=True)
    if not images:
        sys.exit("nothing in this firmware maps to a partition on this PIT")
    if args.only:
        wanted = {p.strip().lower() for p in args.only.split(",") if p.strip()}
        images = [i for i in images if i.partition.lower() in wanted]
        if not images:
            sys.exit("--only did not match any planned partition")
    return pit, images


def cmd_plan(args, heimdall: str) -> int:
    with tempfile.TemporaryDirectory(prefix="odin-plan-") as tmp:
        pit, images = _prepare(args, heimdall, "", Path(tmp))
        print_plan(images, pit)
        print("\nRead-only plan. Run the same command with `flash` and --yes to write it.")
    return 0


def cmd_flash(args, heimdall: str | None, lz4: str) -> int:
    if not heimdall:
        sys.exit("Heimdall is required for Samsung firmware flashing.")
    work = Path(tempfile.mkdtemp(prefix="odin-flash-")) if not args.keep else Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    try:
        pit, images = _prepare(args, heimdall, lz4, work)
        print_plan(images, pit)
        if not args.yes:
            print("\nDry run: nothing was written. Add --yes to flash.")
            return 0

        if not wait_for_device(heimdall, args.wait):
            print("\nNothing was written. Connect the phone and run again.")
            return 1

        resume = args.resume
        if args.check_device:
            device_pit = download_device_pit(heimdall, work)
            missing = sorted(i.partition for i in images
                             if i.partition.lower() not in device_pit.by_name)
            if missing:
                print("This firmware has partitions the phone's PIT does not:")
                print("  " + ", ".join(missing))
                print("Refusing to flash; use a firmware for this exact model.")
                return 2
            print(f"Device PIT looks compatible ({len(device_pit.entries)} partitions).")
            resume = True

        if not args.force:
            answer = input("\nType FLASH to write these partitions to the phone: ").strip()
            if answer != "FLASH":
                print("Cancelled.")
                return 1

        print()
        extract_images(images, work, lz4, args.force_space)

        cmd = [heimdall, "flash"]
        if args.repartition:
            if not args.pit:
                print("--repartition requires --pit FILE (never guessed).")
                return 2
            cmd += ["--repartition", "--pit", str(Path(args.pit).expanduser())]
        for image in images:
            cmd += [f"--{image.partition}", str(image.output)]
        if args.no_reboot:
            cmd.append("--no-reboot")
        if resume:
            cmd.append("--resume")

        print("Running:", " ".join(cmd))
        print("Do not unplug the phone.\n")
        result = run(cmd)
        if result.returncode != 0:
            print(
                "\nFlash failed.\n"
                "The phone is still in Download mode. Check the cable, then retry the "
                "remaining partitions with:\n"
                f"  python3 {Path(sys.argv[0]).name} flash {args.firmware} --yes "
                f"--only {','.join(i.partition for i in images)}"
            )
            return result.returncode
        print("\nDone. The phone will reboot." if not args.no_reboot else "\nDone (still in Download mode).")
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f"Kept extracted files in {work}")


def wait_for_fastboot(fastboot: str, seconds: int) -> bool:
    devices = fastboot_devices(fastboot)
    if devices:
        print("Fastboot device: " + ", ".join(devices))
        return True
    if seconds <= 0:
        print("No fastboot device found.")
        return False
    print("Waiting for a phone in fastboot mode…")
    print("  Power off, hold Volume Down + Power (or Volume Up + Power),")
    print("  and connect the USB cable. Ctrl-C to stop.")
    deadline = time.time() + seconds
    while time.time() < deadline:
        if fastboot_devices(fastboot):
            print("Fastboot device detected.")
            return True
        time.sleep(3)
    print("Timed out waiting for a fastboot device.")
    return False


def choose_backend(args, heimdall: str | None, fastboot: str | None) -> str:
    if args.backend != "auto":
        backend = args.backend
    else:
        backend = ""
        if heimdall and run([heimdall, "detect"], capture_output=True).returncode == 0:
            backend = "heimdall"
        elif fastboot and fastboot_devices(fastboot):
            backend = "fastboot"
    if backend == "heimdall" and heimdall:
        return "heimdall"
    if backend == "fastboot" and fastboot:
        return "fastboot"
    if backend:
        sys.exit(f"the {backend} backend is not installed.")
    # Nothing is connected: use whichever tool exists so the dry run still works.
    if heimdall:
        return "heimdall"
    if fastboot:
        return "fastboot"
    sys.exit("Neither Heimdall nor fastboot is installed.")


def cmd_flash_image(args, heimdall: str | None, lz4: str | None) -> int:
    pairs = []
    for item in args.pairs:
        if "=" not in item:
            sys.exit(f"expected PARTITION=FILE, got {item!r}")
        part, path = item.split("=", 1)
        part = part.strip()
        if part.isupper():
            part = part.lower()
        path = str(Path(path).expanduser())
        if not Path(path).exists():
            sys.exit(f"file not found: {path}")
        pairs.append((part.strip(), path))
    if not pairs:
        sys.exit("pass at least one PARTITION=FILE")

    fastboot = getattr(args, "fastboot_path", None)
    backend = choose_backend(args, heimdall, fastboot)

    work = Path(tempfile.mkdtemp(prefix="odin-image-"))
    try:
        images = []
        for n, (part, path) in enumerate(pairs):
            src = Path(path)
            if src.name.lower().endswith((".tar", ".tar.md5")):
                # A firmware-style tar (Magisk patch, TWRP package): pull one image out.
                with tarfile.open(src, "r:*") as tar:
                    members = [m for m in tar.getmembers()
                               if m.isfile() and m.name.lower().endswith(IMAGE_SUFFIXES)]
                if not members:
                    sys.exit(f"{src.name} contains no image")
                chosen = None
                for member in members:
                    if normalize_stem(member.name) == part.lower():
                        chosen = member
                        break
                if chosen is None and len(members) == 1:
                    chosen = members[0]
                if chosen is None:
                    names = ", ".join(m.name for m in members)
                    sys.exit(f"cannot tell which image in {src.name} maps to {part} "
                             f"(contains: {names}); pass the .img file directly")
                images.append(PlannedImage(
                    partition=part, member=chosen.name, archive=src, source=src,
                    slot="CUSTOM", compressed_bytes=chosen.size, pit_index=n,
                ))
            else:
                images.append(PlannedImage(
                    partition=part, member=None, archive=None, source=src,
                    slot="CUSTOM", compressed_bytes=src.stat().st_size, pit_index=n,
                ))
        print(f"\nBackend: {backend}")
        print_plan(images, Pit("(custom)", "", []))
        if not args.yes:
            print("\nDry run: nothing was written. Add --yes to flash.")
            return 0

        if backend == "heimdall":
            if not wait_for_device(heimdall, args.wait):
                return 1
        else:
            if not wait_for_fastboot(fastboot, args.wait):
                return 1

        if not args.force and input("\nType FLASH to write: ").strip() != "FLASH":
            print("Cancelled.")
            return 1

        extract_images(images, work, lz4, args.force_space)

        if backend == "heimdall":
            cmd = [heimdall, "flash"]
            for image in images:
                cmd += [f"--{image.partition}", str(image.output)]
            if args.no_reboot:
                cmd.append("--no-reboot")
            print("Running:", " ".join(cmd))
            return run(cmd).returncode

        for image in images:
            cmd = [fastboot, "flash", image.partition, str(image.output)]
            print("Running:", " ".join(cmd))
            result = run(cmd)
            if result.returncode != 0:
                print(f"Fastboot failed while writing {image.partition}.")
                return result.returncode
        if not args.no_reboot:
            print("Running:", fastboot, "reboot")
            run([fastboot, "reboot"])
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            setattr(sys, stream_name, open(os.devnull, "w", encoding="utf-8"))
        else:
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass
    parser = argparse.ArgumentParser(
        description="Flash Android phones via Samsung Download mode or fastboot.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--heimdall", help="path to the heimdall binary")
    parser.add_argument("--fastboot", help="path to the fastboot binary")
    parser.add_argument("--adb", help="path to the adb binary")
    parser.add_argument("--lz4", help="path to the lz4 binary")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("detect", help="show connected phones and their mode")
    p.set_defaults(func=cmd_detect)

    p = sub.add_parser("pit", help="read and print a partition table")
    p.add_argument("firmware", nargs="*", help="firmware folder(s) containing a .pit")
    p.add_argument("--pit", help="use this .pit file")
    p.add_argument("--file", help="parse this .pit file directly")
    p.add_argument("--from-device", action="store_true", help="download the PIT from the phone")
    p.add_argument("--save", help="copy the PIT to this path")
    p.add_argument("--wait", type=int, default=0, help="seconds to wait for a device")
    p.set_defaults(func=cmd_pit)

    for name, func in (("plan", cmd_plan), ("flash", cmd_flash)):
        p = sub.add_parser(name, help="show the plan" if name == "plan" else "write the planned partitions")
        p.add_argument("firmware", nargs="+", help="firmware folder(s) or .tar.md5 files")
        p.add_argument("--pit", help="use this .pit instead of the one in the firmware")
        p.add_argument("--wipe", action="store_true", help="use CSC (factory wipe) instead of HOME_CSC")
        p.add_argument("--only", help="comma-separated partitions to flash")
        p.add_argument("--wait", type=int, default=0, help="seconds to wait for the phone")
        p.add_argument("--yes", action="store_true", help="actually write (otherwise dry run)")
        p.add_argument("--force", action="store_true", help="skip the typed FLASH confirmation")
        p.add_argument("--no-reboot", action="store_true", help="stay in Download mode afterwards")
        p.add_argument("--resume", action="store_true", help="continue a --no-reboot session")
        p.add_argument("--check-device", action="store_true",
                       help="read the phone's own PIT first and refuse if it does not match")
        p.add_argument("--keep", action="store_true", help="keep extracted images")
        p.add_argument("--work-dir", default=str(Path.home() / "Downloads" / "odin-work"),
                       help="where --keep puts extracted images")
        p.add_argument("--force-space", action="store_true", help="ignore the disk-space check")
        p.add_argument("--repartition", action="store_true", help="DANGEROUS: repartition (needs --pit)")
        if name == "plan":
            p.set_defaults(func=lambda a, h, l: cmd_plan(a, h))
        else:
            p.set_defaults(func=cmd_flash)

    p = sub.add_parser("flash-image", help="flash custom PARTITION=FILE images")
    p.add_argument("pairs", nargs="+", metavar="PARTITION=FILE")
    p.add_argument("--backend", choices=("auto", "heimdall", "fastboot"), default="auto",
                   help="which tool to use (default: auto-detect)")
    p.add_argument("--wait", type=int, default=0, help="seconds to wait for the phone")
    p.add_argument("--yes", action="store_true", help="actually write")
    p.add_argument("--force", action="store_true", help="skip the typed FLASH confirmation")
    p.add_argument("--no-reboot", action="store_true", help="stay in the current mode")
    p.add_argument("--force-space", action="store_true", help="ignore the disk-space check")
    p.set_defaults(func=cmd_flash_image)

    args = parser.parse_args(argv)
    heimdall = find_tool(args.heimdall, HEIMDALL_CANDIDATES, "heimdall",
                         required=args.command == "flash")
    args.fastboot_path = find_tool(args.fastboot, FASTBOOT_CANDIDATES, "fastboot",
                                   required=False)
    lz4 = find_tool(args.lz4, LZ4_CANDIDATES, "lz4", required=False)
    return args.func(args, heimdall, lz4)


if __name__ == "__main__":
    raise SystemExit(main())
