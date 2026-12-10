# Android Flash Tool

## About

A model-independent Android flashing and rescue toolkit for **Windows**, with
macOS and Linux support, and both a GUI and a CLI.

It works with **every Samsung Galaxy phone** — whatever the chip inside it —
and with **any other Android brand** that uses fastboot. Nothing is tied to one
model, one chip, or one brand.

It handles the boot modes phones actually expose:

- **Samsung Download mode** (Odin) through Heimdall. The partition map comes
  from the `.pit` file in the firmware or from the phone itself, so no model is
  hard-coded.
- **Fastboot**, used by most other Android brands.

It also detects and labels chip-level service ports (Qualcomm EDL, MediaTek
BROM/Preloader, and the like), and includes a **D2 rescue watcher** for Samsung
Galaxy phones stuck on the cyan `[Reboot Device - D2]` screen.

## Features

- Works on any Samsung Galaxy model, on any chipset — the PIT drives every
  image-to-partition decision.
- Flashes full firmware folders (BL / AP / CP / CSC / HOME_CSC).
- Flashes single images (`boot`, `recovery`, `init_boot`, `vbmeta`, ...) from
  `.img`, `.lz4`, or Magisk/TWRP `.tar` files.
- Fastboot backend for non-Samsung phones.
- Read-only plan before any write.
- Mandatory confirmation, with an optional phone-PIT compatibility check.
- Decompresses Samsung's `.lz4` images automatically, built in — no `lz4.exe`
  install needed.
- Detects the connected mode by USB ID (Download, fastboot, ADB, and chip-level
  service ports).
- D2 rescue watcher that reports the instant a usable USB port appears.
- No Python packages beyond the standard library.

## Requirements

- **Windows 10 or 11.** Everything else is installed by `setup.bat`.
- **Python 3.9+** from [python.org](https://www.python.org/downloads/windows/) —
  tick **Add python.exe to PATH** during the install. The python.org installer
  includes tkinter, which the windows need.
- A USB **data** cable.

`setup.bat` downloads:

- **Android platform-tools** (`fastboot`, `adb`) into `tools\platform-tools`.
- **Heimdall** into `tools\heimdall`, for Samsung Download mode. Heimdall for
  Windows also needs the
  [Microsoft Visual C++ 2012 redistributable](https://www.microsoft.com/en-us/download/details.aspx?id=30679).

macOS and Linux work from source with the same commands; see
[Run from source](#run-from-source).

## Quick start on Windows

1. Download **`Android-Flash-Windows.zip`** from the
   [latest release](https://github.com/hamadwllmulla-afk/android-flash-tool/releases/latest).
2. Extract it anywhere, for example `C:\Android-Flash`.
3. Double-click **`setup.bat`** once. It checks Python and installs
   platform-tools and Heimdall.
4. Double-click **`Android Flash.bat`** (the flashing window) or
   **`D2 Rescue.bat`** (the USB watcher).

No console window stays open; the windows log every command they run.

If you downloaded the **exe** build from a release, skip steps 1–3 and just run
`AndroidFlash.exe` or `D2Rescue.exe`. To build your own exe on Windows, run
`build_exe.bat`.

### Run from source

On Windows (after `setup.bat`), macOS, or Linux:

```bash
# Desktop windows
python android_flash_gui.py
python d2_rescue_gui.py

# CLI
python android_flash.py detect
```

On macOS and Linux, install the tools yourself:

- **Samsung:** [Heimdall](https://github.com/Benjamin-Dobell/Heimdall). If
  [OdinMac](https://github.com/h4rithd/OdinMac/releases) is installed, its
  bundled binary is found automatically.
- **Other brands:** Android platform-tools for `fastboot`/`adb`
  (`brew install android-platform-tools`).

The built-in LZ4 decoder means `lz4` is optional everywhere.

## The two windows

### Android Flash

Start it with **`Android Flash.bat`** (or `python android_flash_gui.py`).

- **Samsung firmware** tab: pick the firmware folder, preview the plan, then
  flash. Options for factory reset, phone-PIT check, `--only`, and waiting for
  the phone.
- **Custom image** tab: add `partition = file` rows and pick `auto`,
  `heimdall`, or `fastboot`.
- **Detect phone** lists every attached USB device and its mode.
- The output panel streams the real CLI; **Stop** ends a running job.

Every write asks for confirmation.

### D2 Rescue

Start it with **`D2 Rescue.bat`** (or `python d2_rescue_gui.py`).

For a Samsung phone showing the cyan `[Reboot Device - D2]` screen. It watches
USB while you try the button sequences and says the moment a usable port
appears. It only reads USB IDs — it never writes to the phone.

The CLI version is useful in a terminal:

```bash
python d2_rescue.py --seconds 900
```

## CLI

```bat
python android_flash.py detect
python android_flash.py plan  "C:\Users\you\Downloads\FIRMWARE"
python android_flash.py flash "C:\Users\you\Downloads\FIRMWARE" --yes --check-device

REM One custom image
python android_flash.py flash-image RECOVERY=twrp.img --yes
python android_flash.py flash-image INIT_BOOT=magisk.tar --yes

REM Non-Samsung phone in fastboot
python android_flash.py flash-image BOOT=boot.img --backend fastboot --yes
```

| Command | What it does |
|---|---|
| `detect` | Lists attached USB devices and their mode. |
| `pit --from-device` | Downloads and prints the phone's partition table. |
| `pit --file X.pit` | Parses a PIT file offline. |
| `plan FIRMWARE` | Maps every image to a partition. **Read-only.** |
| `flash FIRMWARE --yes` | Extracts, decompresses, and flashes the firmware. |
| `flash-image PART=FILE --yes` | Flashes one or more custom images. |

Useful flags:

```
--wipe            use CSC (factory reset) instead of HOME_CSC (keeps data)
--only BOOT,SUPER flash just these partitions
--check-device    read the phone's PIT first and refuse a mismatched firmware
--no-reboot       stay in the current mode afterwards
--wait 600        wait up to 10 minutes for the phone
--backend X       auto (default), heimdall, or fastboot
```

Without `--yes`, every command is a dry run. With `--yes`, it prints the plan
and asks you to type `FLASH`; `--force` skips that prompt.

## Entering the right mode

- **Samsung:** power off, hold **Volume Up + Volume Down** together, connect
  USB, then press **Volume Up** at the warning screen.
  **Volume Down + Power is only the force-reboot shortcut — it is not Samsung
  Download mode.**
- **Most other brands:** power off, hold **Volume Down + Power** (some use
  **Volume Up + Power**) to reach fastboot/bootloader.
- **Chip-level service ports** (Qualcomm EDL `05c6:9008`, MediaTek
  Preloader/BROM `0e8d:2000` / `0e8d:0003`) are detected and labelled, but
  flashing those needs a loader specific to the phone's chip and, usually, a
  repair shop. This tool does not ship one.

`detect` shows the USB IDs and names, so you can confirm the mode before doing
anything else.

## The cyan D2 screen

```
[Reboot Device - D2]
Volume Down + Power key for 7 seconds
```

That is **not Download mode**. It is Samsung's D2 lock, and **USB is disabled**
while it is on screen — Heimdall, Odin, fastboot, and this tool cannot see the
phone. No cable or host-side command changes that.

What can actually help:

1. **Boot Android normally.** Force a reboot with Volume Down + Power for
   10–15 seconds, then wait. If Android starts, remove the screen lock
   (Settings → Lock screen → Screen lock type → None) or turn on
   Settings → Device care → **Maintenance mode**. Download mode works again
   after either change.
2. **Try stock recovery.** Force it off, then hold **Volume Up + Power**.
   *Wipe data/factory reset* removes the lock screen, then Download mode can
   open. This erases the phone.
3. **If neither works**, the phone needs a **chip-level service flash** through
   its test point — whichever chip the Galaxy model uses (Qualcomm EDL,
   MediaTek BROM, Exynos EUB) — or Samsung service. A repair shop with
   Chimera/UnlockTool or a Samsung center can restore it. No host-side software
   can do it while USB is off.

## How the Samsung mapping works

1. Find the `.pit` inside the firmware's CSC archive (or download it from the
   phone).
2. Parse the PIT: each entry names a partition and the image Odin expects for
   it (`boot.img`, `init_boot.img`, `md1img.img`, `lk-verified.img`, ...).
3. Match each file in BL / AP / CP / CSC to that table. Anything with no
   matching partition is skipped, never guessed.
4. Decompress `.lz4`, then send every partition in **one** Heimdall session.

Because the table comes from the device or firmware, there is no per-model
code. If a firmware targets a different model, `--check-device` sees the
mismatch and refuses to write.

## Backing up data

Samsung Download/Odin mode and fastboot are effectively **write-only**: they
can flash partitions and read the PIT, but they cannot dump `userdata` or your
photos.

- If the phone boots, use ADB or normal USB file transfer.
- If it does not, flash a matching TWRP to `RECOVERY` (unlocked bootloader
  required) and copy files from there.
- A full raw storage dump needs a device-specific BROM/EDL loader.

Back up anything important before flashing. `CSC` instead of `HOME_CSC`, or
`--repartition`, can erase the phone.

## Safety

- Use firmware for the exact model and region. `--check-device` catches a PIT
  mismatch, not a wrong CSC.
- Do not unplug the phone while `super`, a bootloader partition, or `boot` is
  writing.
- `--repartition` is off by default and needs an explicit PIT. Avoid it.
- Fastboot on a locked bootloader will reject writes; that is the phone
  protecting itself.

## Building the release files

Windows (from macOS or Linux):

```bash
bash packaging/make_windows_zip.sh   # dist/Android-Flash-Windows.zip
```

Windows exe builds run on a tag through
`.github/workflows/windows.yml`, which attaches `AndroidFlash.exe` and
`D2Rescue.exe` to the release. You can also run `build_exe.bat` on Windows.

macOS app bundles (optional, for Mac users):

```bash
bash packaging/make_apps.sh          # dist/Android Flash.app, dist/D2 Rescue.app
```

## License

MIT — see [LICENSE](LICENSE).
