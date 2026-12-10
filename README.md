# Android Flash Tool

## About

A model-independent Android flashing and rescue toolkit for macOS and Linux,
with a GUI and a CLI.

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
- Decompresses Samsung's `.lz4` images automatically.
- Detects the connected mode by USB ID (Download, fastboot, ADB, and chip-level
  service ports).
- D2 rescue watcher that reports the instant a usable USB port appears.
- No Python packages beyond the standard library.

## Requirements

- Python 3.9+ with tkinter (the python.org installer includes it).
- **Samsung:** [Heimdall](https://github.com/Benjamin-Dobell/Heimdall). If
  [OdinMac](https://github.com/h4rithd/OdinMac/releases) is installed, its
  bundled binary is found automatically at
  `/Applications/OdinMac.app/Contents/Resources/heimdall`.
- **Other brands:** Android platform-tools for `fastboot` (and optional `adb`):
  `brew install android-platform-tools`.
- **`lz4`** for compressed Samsung images: `brew install lz4`.
- A USB **data** cable.

## Quick start

```bash
git clone https://github.com/hamadwllmulla-afk/android-flash-tool.git
cd android-flash-tool

# Desktop window
python3 android_flash_gui.py

# Or the CLI
python3 android_flash.py detect
```

### macOS app bundles

The [latest release](https://github.com/hamadwllmulla-afk/android-flash-tool/releases/latest)
includes `Android-Flash-macOS.zip` with two double-clickable apps:

- **Android Flash** — the flashing window
- **D2 Rescue** — the USB watcher

They are unsigned, so the first launch needs **right-click → Open** (or
System Settings → Privacy & Security → Open Anyway). Rebuild them with:

```bash
bash packaging/make_apps.sh
```

## The two windows

### Android Flash

```bash
python3 android_flash_gui.py
```

- **Samsung firmware** tab: pick the firmware folder, preview the plan, then
  flash. Options for factory reset, phone-PIT check, `--only`, and waiting for
  the phone.
- **Custom image** tab: add `partition = file` rows and pick `auto`,
  `heimdall`, or `fastboot`.
- **Detect phone** lists every attached USB device and its mode.
- The output panel streams the real CLI; **Stop** ends a running job.

Every write asks for confirmation.

### D2 Rescue

```bash
python3 d2_rescue_gui.py
```

For a Samsung phone showing the cyan `[Reboot Device - D2]` screen. It watches
USB while you try the button sequences and says the moment a usable port
appears. It only reads USB IDs — it never writes to the phone.

The CLI version is useful over SSH:

```bash
python3 d2_rescue.py --seconds 900
```

## CLI

```bash
python3 android_flash.py detect
python3 android_flash.py plan  ~/Downloads/FIRMWARE
python3 android_flash.py flash ~/Downloads/FIRMWARE --yes --check-device

# One custom image
python3 android_flash.py flash-image RECOVERY=twrp.img --yes
python3 android_flash.py flash-image INIT_BOOT=magisk.tar --yes

# Non-Samsung phone in fastboot
python3 android_flash.py flash-image BOOT=boot.img --backend fastboot --yes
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

## License

MIT — see [LICENSE](LICENSE).
