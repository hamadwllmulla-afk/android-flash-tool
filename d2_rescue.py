#!/usr/bin/env python3
"""Watch USB while trying to revive a phone stuck on Samsung's D2 screen.

D2 turns the phone's USB off, so nothing can flash it while that screen is up.
This script watches for the few ports that *can* appear, and tells you the
moment one does.

    python3 d2_rescue.py               # watch for 5 minutes
    python3 d2_rescue.py --seconds 900 # watch for 15 minutes

Run it, then try the button sequences it prints. If nothing ever appears, the
phone needs a chip-level service flash (Qualcomm EDL, MediaTek BROM, or Exynos
EUB depending on the model) at a repair shop, or Samsung service.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from android_flash import (  # noqa: E402
    ADB_CANDIDATES,
    FASTBOOT_CANDIDATES,
    HEIMDALL_CANDIDATES,
    USB_MODES,
    adb_devices,
    fastboot_devices,
    find_tool,
    run,
    usb_modes,
)

SAMSUNG_DOWNLOAD = (0x04E8, 0x685D)
QUALCOMM_EDL = (0x05C6, 0x9008)
MTK_PORTS = {(0x0E8D, 0x2000), (0x0E8D, 0x0003)}


def stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def intro() -> None:
    print("D2 rescue watcher")
    print("=" * 60)
    print("Keep this running while you try, in this order:\n")
    print("  1. Normal boot      Hold Power alone for 2 seconds.")
    print("  2. Force reboot     Hold Volume Down + Power for 10-15 seconds,")
    print("                      then release and wait 30 seconds.")
    print("  3. Recovery         Hold Volume Up + Power (USB connected helps).")
    print("  4. Download mode    Power off, hold Volume Up + Volume Down,")
    print("                      plug USB, then press Volume Up.")
    print("  5. Chip-level       BROM / EDL / EUB: hold Volume Up + Volume Down,")
    print("                      plug USB (Samsung often needs a test point).\n")
    print("The watcher only reads USB IDs. It never writes to the phone.\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Watch for a usable USB port on a D2 phone.")
    parser.add_argument("--seconds", type=int, default=300,
                        help="how long to watch (0 = until Ctrl-C, default 300)")
    parser.add_argument("--heimdall", help="path to heimdall")
    parser.add_argument("--fastboot", help="path to fastboot")
    parser.add_argument("--adb", help="path to adb")
    args = parser.parse_args()

    intro()

    heimdall = find_tool(args.heimdall, HEIMDALL_CANDIDATES, "heimdall", required=False)
    fastboot = find_tool(args.fastboot, FASTBOOT_CANDIDATES, "fastboot", required=False)
    adb = find_tool(args.adb, ADB_CANDIDATES, "adb", required=False)

    seen: dict[tuple[int, int], str] = {}
    s_heimdall = s_fastboot = s_adb = -5.0
    found_download = False
    found_chip = False
    start = time.time()
    last_report = 0.0

    print(f"Watching USB… (Ctrl-C to stop)  {stamp()}\n")
    try:
        while args.seconds == 0 or time.time() - start < args.seconds:
            now = time.time()
            ports = {(vid, pid): name for vid, pid, name in usb_modes()}
            for (vid, pid), name in ports.items():
                if (vid, pid) in seen:
                    continue
                seen[(vid, pid)] = name
                mode = USB_MODES.get((vid, pid), "")
                print(f"[{stamp()}] {vid:04x}:{pid:04x}  {name or '(unnamed)'}")
                if mode:
                    print(f"           -> {mode}")
                if (vid, pid) == SAMSUNG_DOWNLOAD:
                    found_download = True
                    print("           Samsung Download mode is LIVE.")
                    print("           Flash with:")
                    print("             python3 android_flash.py flash <firmware-folder> --yes --check-device")
                elif (vid, pid) in MTK_PORTS:
                    found_chip = True
                    print("           MediaTek BROM/Preloader is LIVE.")
                    print("           Keep it connected: a chip-level rescue can now reach it.")
                elif (vid, pid) == QUALCOMM_EDL:
                    found_chip = True
                    print("           Qualcomm EDL (9008) is LIVE.")
                    print("           Keep it connected: a firehose-based rescue can now reach it.")
                print()

            if heimdall and now - s_heimdall >= 5:
                s_heimdall = now
                if run([heimdall, "detect"], capture_output=True).returncode == 0:
                    if ("samsung", "download") not in seen:
                        seen[("samsung", "download")] = "Heimdall"
                        found_download = True
                        print(f"[{stamp()}] Heimdall sees a Samsung Download device.")
                        print("           python3 android_flash.py flash <firmware-folder> --yes --check-device\n")

            if fastboot and now - s_fastboot >= 5:
                s_fastboot = now
                for serial in fastboot_devices(fastboot):
                    if ("fastboot", serial) not in seen:
                        seen[("fastboot", serial)] = "fastboot"
                        print(f"[{stamp()}] Fastboot device: {serial}")
                        print("           python3 android_flash.py flash-image PART=file --backend fastboot --yes\n")

            if adb and now - s_adb >= 5:
                s_adb = now
                for serial, state in adb_devices(adb):
                    if ("adb", serial) not in seen:
                        seen[("adb", serial)] = state
                        print(f"[{stamp()}] ADB device: {serial} ({state})")
                        if state == "device":
                            print("           Android is booting. Remove the lock screen or enable")
                            print("           Maintenance mode, then download mode will open.\n")

            if now - last_report >= 30:
                last_report = now
                remaining = "-" if args.seconds == 0 else f"{int(args.seconds - (now - start))}s"
                print(f"[{stamp()}] still watching… {remaining} left, {len(seen)} port(s) seen")

            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopped.")

    print("\n" + "=" * 60)
    if found_download:
        print("A Samsung Download port appeared. Flash the matching firmware now.")
        return 0
    if found_chip:
        print("A chip-level port appeared (Qualcomm EDL or MediaTek BROM/Preloader).")
        print("A repair shop with a firehose loader, Chimera/UnlockTool, or mtkclient")
        print("can restore the boot chain. Do not disconnect the phone during that work.")
        return 0
    print("No usable USB port appeared.")
    print("That confirms the D2 lock: the phone is not exposing USB, so no Mac")
    print("software can flash it. Next step is stock recovery (wipe data), then a")
    print("repair shop for a chip-level BROM/EDL/test-point flash, or Samsung service.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
