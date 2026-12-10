#!/usr/bin/env python3
"""D2 Rescue — a window that watches USB while you try to revive the phone.

    python3 d2_rescue_gui.py

Samsung's D2 screen turns USB off, so nothing can flash the phone while it is
showing. This window watches for the few moments a usable port appears and
tells you immediately when one does. It never writes to the phone.
"""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

BASE = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent)
PYTHON = sys.executable or "python"
FROZEN = bool(getattr(sys, "frozen", False))

sys.path.insert(0, str(BASE))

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


class D2RescueWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("D2 Rescue")
        self.root.geometry("780x780")
        self.root.minsize(700, 680)

        self.queue: queue.Queue = queue.Queue()
        self.watching = False
        self.seen: dict[tuple, str] = {}
        self.started_at = time.time()
        self.thread: threading.Thread | None = None

        self._build_ui()
        self.root.after(100, self._drain)
        self.root.after(1000, self._tick)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.start()

    # ---------------------------------------------------------------- UI ----
    def _build_ui(self):
        head = tk.Frame(self.root, padx=16, pady=10)
        head.pack(fill="x")
        tk.Label(head, text="D2 Rescue", font=("TkDefaultFont", 17, "bold")).pack(anchor="w")
        tk.Label(head, text="Watches USB while you try the button sequences.",
                 anchor="w").pack(fill="x")

        card = tk.Frame(self.root, bg="#f2f2f5", padx=14, pady=12)
        card.pack(fill="x", padx=16, pady=(0, 8))
        self.dot = tk.Canvas(card, width=20, height=20, bg="#f2f2f5",
                             highlightthickness=0)
        self.dot_id = self.dot.create_oval(5, 5, 15, 15, fill="#e0a000", outline="")
        self.dot.pack(side="left", padx=(0, 10))

        text = tk.Frame(card, bg="#f2f2f5")
        text.pack(side="left", fill="x", expand=True)
        self.status_title = tk.Label(text, text="Watching for a suitable USB port…",
                                     font=("TkDefaultFont", 12, "bold"),
                                     bg="#f2f2f5", anchor="w")
        self.status_title.pack(fill="x")
        self.status_detail = tk.Label(
            text, text="The phone may take a minute to show anything.", bg="#f2f2f5",
            anchor="w", wraplength=620, justify="left")
        self.status_detail.pack(fill="x")

        self.elapsed = tk.Label(card, text="00:00", bg="#f2f2f5", fg="#666",
                                font=("Consolas", 10))
        self.elapsed.pack(side="right", padx=(10, 0))

        steps = tk.LabelFrame(self.root, text="Try these, in order", padx=12, pady=8)
        steps.pack(fill="x", padx=16, pady=(0, 8))
        rows = [
            ("1. Normal boot", "Hold Power alone for 2 seconds."),
            ("2. Force reboot", "Hold Volume Down + Power for 10–15 seconds, release, wait 30 s."),
            ("3. Recovery", "Hold Volume Up + Power. If it opens, wipe data/factory reset."),
            ("4. Download mode", "Power off, hold Volume Up + Volume Down, plug USB, press Volume Up."),
            ("5. Chip-level port", "Both volume keys + USB. Samsung often needs a test point."),
        ]
        for title, detail in rows:
            row = tk.Frame(steps)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=title, width=17, anchor="w",
                     font=("TkDefaultFont", 10, "bold")).pack(side="left")
            tk.Label(row, text=detail, anchor="w").pack(side="left", fill="x", expand=True)

        devf = tk.LabelFrame(self.root, text="USB devices seen", padx=10, pady=6)
        devf.pack(fill="x", padx=16, pady=(0, 8))
        cols = ("time", "id", "name", "mode")
        self.devices = ttk.Treeview(devf, columns=cols, show="headings", height=5)
        for col, width, title in (("time", 70, "Time"), ("id", 100, "USB ID"),
                                  ("name", 220, "Name"), ("mode", 300, "Mode")):
            self.devices.heading(col, text=title)
            self.devices.column(col, width=width, anchor="w")
        self.devices.pack(fill="x")

        cmd = tk.Frame(self.root, padx=16)
        cmd.pack(fill="x", pady=(0, 6))
        self.command_var = tk.StringVar(value="No usable port yet.")
        tk.Label(cmd, text="Flash command", width=12, anchor="w").pack(side="left")
        self.command = tk.Entry(cmd, textvariable=self.command_var, state="readonly",
                                font=("Consolas", 9))
        self.command.pack(side="left", fill="x", expand=True)

        buttons = tk.Frame(self.root, padx=16)
        buttons.pack(fill="x", pady=(0, 6))
        self.start_btn = tk.Button(buttons, text="▶  Start watching", command=self.start)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.stop_btn = tk.Button(buttons, text="■  Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(0, 8))
        tk.Button(buttons, text="Open flash window…", command=self.open_flash_gui).pack(side="left")
        tk.Button(buttons, text="Clear", command=self.clear).pack(side="right")

        logf = tk.LabelFrame(self.root, text="Log", padx=8, pady=6)
        logf.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        scroll = tk.Scrollbar(logf)
        scroll.pack(side="right", fill="y")
        self.log = tk.Text(logf, height=10, font=("Consolas", 9), wrap="word",
                           yscrollcommand=scroll.set, state="disabled")
        self.log.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.log.yview)

        tk.Label(self.root, fg="#666", anchor="w", padx=16,
                 text="If no port ever appears: recovery wipe, then a repair shop with "
                      "chip-level BROM/EDL/test-point tools, or Samsung service.").pack(fill="x", pady=(0, 8))

    # ------------------------------------------------------------ control ----
    def start(self):
        if self.watching:
            return
        self.watching = True
        self.started_at = time.time()
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self._set_status("Watching for a suitable USB port…",
                         "The phone may take a minute to show anything.", "#e0a000")
        self._log("Watching USB. Try the sequences above.")
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def stop(self):
        if not self.watching:
            return
        self.watching = False
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        self._set_status("Stopped.", "Press Start watching to resume.", "#999999")
        self._log("Watcher stopped.")

    def clear(self):
        self.devices.delete(*self.devices.get_children())
        self.log.config(state="normal")
        self.log.delete("1.0", tk.END)
        self.log.config(state="disabled")

    def open_flash_gui(self):
        sibling = BASE / ("AndroidFlash.exe" if sys.platform == "win32" else "AndroidFlash")
        gui = BASE / "android_flash_gui.py"
        if FROZEN and sibling.exists():
            cmd = [str(sibling)]
            cwd = str(BASE)
        elif gui.exists():
            cmd = [PYTHON, str(gui)]
            cwd = str(BASE)
        else:
            self._log(f"Not found: {gui}")
            return
        try:
            subprocess.Popen(cmd, cwd=cwd)
            self._log("Opened the Android Flash window.")
        except Exception as exc:  # noqa: BLE001
            self._log(f"Could not open it: {exc}")

    # ------------------------------------------------------------- watcher ----
    def _watch(self):
        heimdall = find_tool(None, HEIMDALL_CANDIDATES, "heimdall", required=False)
        fastboot = find_tool(None, FASTBOOT_CANDIDATES, "fastboot", required=False)
        adb = find_tool(None, ADB_CANDIDATES, "adb", required=False)
        last = {"heimdall": 0.0, "fastboot": 0.0, "adb": 0.0}

        while self.watching:
            now = time.time()
            try:
                ports = usb_modes()
            except Exception:
                ports = []

            for vid, pid, name in ports:
                key = (vid, pid)
                if key in self.seen:
                    continue
                self.seen[key] = name
                self._ui(self._device, vid, pid, name)

            if heimdall and now - last["heimdall"] >= 5:
                last["heimdall"] = now
                if run([heimdall, "detect"], capture_output=True).returncode == 0:
                    if "heimdall" not in self.seen:
                        self.seen["heimdall"] = "download"
                        self._ui(self._device, 0x04E8, 0x685D, "Samsung Download (Heimdall)")

            if fastboot and now - last["fastboot"] >= 5:
                last["fastboot"] = now
                for serial in fastboot_devices(fastboot):
                    if ("fastboot", serial) not in self.seen:
                        self.seen[("fastboot", serial)] = "fastboot"
                        self._ui(self._fastboot, serial)

            if adb and now - last["adb"] >= 5:
                last["adb"] = now
                for serial, state in adb_devices(adb):
                    if ("adb", serial) not in self.seen:
                        self.seen[("adb", serial)] = state
                        self._ui(self._adb, serial, state)

            time.sleep(1)

    # --------------------------------------------------------------- events ----
    def _device(self, vid: int, pid: int, name: str):
        mode = USB_MODES.get((vid, pid), "")
        stamp = datetime.now().strftime("%H:%M:%S")
        self.devices.insert("", "end", values=(stamp, f"{vid:04x}:{pid:04x}",
                                               name or "(unnamed)", mode or "unknown"))
        self._log(f"{vid:04x}:{pid:04x}  {name or '(unnamed)'}"
                  + (f"  ->  {mode}" if mode else ""))

        if (vid, pid) == SAMSUNG_DOWNLOAD:
            self._set_status("Samsung Download mode is live!",
                             "Open the flash window and use flash or flash-image.",
                             "#25a244")
            self.command_var.set(
                f"python3 android_flash.py flash <firmware-folder> --yes --check-device")
            self._log("This port can be flashed. Do not unplug it.")
        elif (vid, pid) in MTK_PORTS:
            self._set_status("MediaTek BROM/Preloader detected.",
                             "A shop can restore the boot chain at chip level. Keep it connected.",
                             "#1d6fd8")
            self._log("BROM/Preloader is live. Chip-level rescue is possible now.")
        elif (vid, pid) == QUALCOMM_EDL:
            self._set_status("Qualcomm EDL (9008) detected.",
                             "A shop with a firehose loader can restore it. Keep it connected.",
                             "#1d6fd8")
            self._log("EDL is live. A firehose-based chip-level rescue is possible now.")

    def _fastboot(self, serial: str):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.devices.insert("", "end", values=(stamp, "fastboot", serial, "Fastboot"))
        self._log(f"Fastboot device: {serial}")
        self._set_status("Fastboot device detected.",
                         "You can flash boot/recovery images with the custom-image tab.",
                         "#25a244")
        self.command_var.set("python3 android_flash.py flash-image BOOT=boot.img --backend fastboot --yes")

    def _adb(self, serial: str, state: str):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.devices.insert("", "end", values=(stamp, "ADB", serial, state))
        self._log(f"ADB device: {serial} ({state})")
        if state == "device":
            self._set_status("Android is booting.",
                             "Remove the lock screen or enable Maintenance mode, then Download mode opens.",
                             "#25a244")

    def _set_status(self, title: str, detail: str, color: str):
        self.status_title.config(text=title)
        self.status_detail.config(text=detail)
        self.dot.itemconfig(self.dot_id, fill=color)

    def _log(self, message: str):
        self.log.config(state="normal")
        self.log.insert(tk.END, f"{datetime.now().strftime('%H:%M:%S')}  {message}\n")
        self.log.see(tk.END)
        self.log.config(state="disabled")

    def _tick(self):
        if self.watching:
            elapsed = int(time.time() - self.started_at)
            self.elapsed.config(text=f"{elapsed // 60:02d}:{elapsed % 60:02d}")
        self.root.after(1000, self._tick)

    def _ui(self, func, *args, **kwargs):
        self.queue.put((func, args, kwargs))

    def _drain(self):
        while True:
            try:
                func, args, kwargs = self.queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args, **kwargs)
            except tk.TclError:
                pass
        self.root.after(100, self._drain)

    def _close(self):
        self.watching = False
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    D2RescueWindow(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
