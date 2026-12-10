#!/usr/bin/env python3
"""Android Flash — a desktop front-end for android_flash.py.

    python3 android_flash_gui.py

Two tabs:

* Samsung firmware: pick a folder of BL/AP/CP/CSC files, preview the plan,
  then flash it through Heimdall.
* Custom image: flash one or more PARTITION=FILE images with Heimdall or
  fastboot (for non-Samsung phones).

Everything the buttons run is the same CLI you can call by hand; the GUI only
streams its output. Writes always go through a confirmation dialog.
"""

from __future__ import annotations

import os
import queue
import re
import shlex
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

BASE = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent)
SCRIPT = BASE / "android_flash.py"
PYTHON = sys.executable or "python"
FROZEN = bool(getattr(sys, "frozen", False))
IS_WINDOWS = os.name == "nt"


def cli_prefix() -> list[str]:
    """How to start the CLI: the script itself, or this exe in --cli mode."""
    if FROZEN:
        return [sys.executable, "--cli"]
    return [PYTHON, str(SCRIPT)]


# --------------------------------------------------------------------------
# Command builders (pure, so they are easy to test)
# --------------------------------------------------------------------------

def firmware_command(action: str, folder: str, wipe: bool = False,
                     check_device: bool = False, only: str = "",
                     wait: int = 0) -> list[str]:
    cmd = [*cli_prefix(), action, str(Path(folder).expanduser())]
    if wipe:
        cmd.append("--wipe")
    if only.strip():
        cmd += ["--only", only.strip()]
    if action == "flash":
        if check_device:
            cmd.append("--check-device")
        if wait:
            cmd += ["--wait", str(int(wait))]
        # The GUI has already asked for confirmation, so skip the typed prompt.
        cmd += ["--yes", "--force"]
    return cmd


def image_command(action: str, pairs: list[str], backend: str = "auto",
                  wait: int = 0) -> list[str]:
    cmd = [*cli_prefix(), "flash-image", *pairs]
    if backend and backend != "auto":
        cmd += ["--backend", backend]
    if action == "flash":
        if wait:
            cmd += ["--wait", str(int(wait))]
        cmd += ["--yes", "--force"]
    return cmd


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------

class FlashWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Android Flash")
        self.root.geometry("900x760")
        self.root.minsize(780, 640)

        self.queue: queue.Queue = queue.Queue()
        self.proc: subprocess.Popen | None = None
        self.busy = False
        self.current_kind = ""
        self.current_lines: list[str] = []
        self.action_buttons: list[tk.Button] = []
        self.rows: list[tuple[tk.Frame, tk.StringVar, tk.StringVar]] = []

        self._build_ui()
        self.root.after(80, self._drain)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------------------------------------------------------------- UI ----
    def _build_ui(self):
        head = tk.Frame(self.root, padx=14, pady=10)
        head.pack(fill="x")
        tk.Label(head, text="Android Flash", font=("TkDefaultFont", 17, "bold")).pack(anchor="w")
        tk.Label(
            head,
            text="Any Samsung Galaxy through Download mode, any other Android brand through fastboot.",
            anchor="w",
        ).pack(fill="x")

        dev = tk.Frame(self.root, padx=14)
        dev.pack(fill="x", pady=(0, 6))
        self.device_label = tk.Label(dev, text="No phone checked yet.", anchor="w")
        self.device_label.pack(side="left", fill="x", expand=True)
        self.detect_btn = tk.Button(dev, text="Detect phone", command=self.detect)
        self.detect_btn.pack(side="right")
        self.action_buttons.append(self.detect_btn)

        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="x", padx=14, pady=(0, 8))
        self._build_firmware_tab(notebook)
        self._build_image_tab(notebook)

        self._build_log()

        self.status = tk.Label(self.root, text="Ready. Start with Detect phone.", anchor="w",
                               padx=14, pady=6)
        self.status.pack(fill="x")

    def _build_firmware_tab(self, notebook: ttk.Notebook):
        tab = tk.Frame(notebook, padx=12, pady=10)
        notebook.add(tab, text="Samsung firmware")

        tk.Label(tab, text="Firmware folder (contains BL_, AP_, CP_, CSC_ .tar.md5 files)",
                 anchor="w").pack(fill="x")
        row = tk.Frame(tab)
        row.pack(fill="x", pady=(2, 8))
        self.folder_var = tk.StringVar()
        tk.Entry(row, textvariable=self.folder_var).pack(side="left", fill="x", expand=True,
                                                         padx=(0, 6))
        tk.Button(row, text="Browse…", command=self._browse_folder).pack(side="left")

        opts = tk.Frame(tab)
        opts.pack(fill="x", pady=(0, 8))
        self.wipe_var = tk.BooleanVar(value=False)
        self.check_var = tk.BooleanVar(value=True)
        tk.Checkbutton(opts, text="Factory reset (CSC, wipes data)",
                       variable=self.wipe_var).pack(side="left")
        tk.Checkbutton(opts, text="Check the phone's PIT first",
                       variable=self.check_var).pack(side="left", padx=(12, 0))

        row = tk.Frame(tab)
        row.pack(fill="x", pady=(0, 8))
        tk.Label(row, text="Only partitions").pack(side="left")
        self.only_var = tk.StringVar()
        tk.Entry(row, textvariable=self.only_var, width=24).pack(side="left", padx=(6, 14))
        tk.Label(row, text="Wait (s)").pack(side="left")
        self.wait_var = tk.StringVar(value="0")
        tk.Spinbox(row, from_=0, to=900, increment=10, width=5,
                   textvariable=self.wait_var).pack(side="left", padx=6)

        actions = tk.Frame(tab)
        actions.pack(fill="x")
        plan_btn = tk.Button(actions, text="Show plan (read-only)",
                             command=self.plan_firmware)
        plan_btn.pack(side="left", padx=(0, 8))
        flash_btn = tk.Button(actions, text="Flash firmware…", command=self.flash_firmware)
        flash_btn.pack(side="left")
        self.action_buttons += [plan_btn, flash_btn]

        tk.Label(tab, anchor="w", fg="#666",
                 text="HOME_CSC is used by default so your data is kept. "
                      "Unknown images are skipped, never guessed.").pack(fill="x", pady=(8, 0))

    def _build_image_tab(self, notebook: ttk.Notebook):
        tab = tk.Frame(notebook, padx=12, pady=10)
        notebook.add(tab, text="Custom image")

        row = tk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        tk.Label(row, text="Backend").pack(side="left")
        self.backend_var = tk.StringVar(value="auto")
        ttk.Combobox(row, textvariable=self.backend_var, state="readonly", width=12,
                     values=("auto", "heimdall", "fastboot")).pack(side="left", padx=(6, 14))
        tk.Label(row, text="Wait (s)").pack(side="left")
        self.image_wait_var = tk.StringVar(value="0")
        tk.Spinbox(row, from_=0, to=900, increment=10, width=5,
                   textvariable=self.image_wait_var).pack(side="left", padx=6)
        tk.Button(row, text="+ Add image", command=self._add_row).pack(side="right")

        self.rows_frame = tk.Frame(tab)
        self.rows_frame.pack(fill="x", pady=(4, 8))
        self._add_row("boot", "")

        tk.Label(tab, anchor="w", fg="#666",
                 text="Partition names go straight to the tool: boot, recovery, system, "
                      "init_boot…  A .tar or .tar.md5 (Magisk/TWRP) has its image pulled out.").pack(
            fill="x", pady=(0, 8))

        actions = tk.Frame(tab)
        actions.pack(fill="x")
        plan_btn = tk.Button(actions, text="Show plan (read-only)", command=self.plan_image)
        plan_btn.pack(side="left", padx=(0, 8))
        flash_btn = tk.Button(actions, text="Flash image…", command=self.flash_image)
        flash_btn.pack(side="left")
        self.action_buttons += [plan_btn, flash_btn]

    def _build_log(self):
        logf = tk.Frame(self.root, padx=14, pady=4)
        logf.pack(fill="both", expand=True)

        bar = tk.Frame(logf)
        bar.pack(fill="x")
        tk.Label(bar, text="Output").pack(side="left")
        self.stop_btn = tk.Button(bar, text="■ Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="right")
        tk.Button(bar, text="Clear", command=self.clear_log).pack(side="right", padx=(0, 6))

        wrap = tk.Frame(logf)
        wrap.pack(fill="both", expand=True, pady=(2, 0))
        scroll = tk.Scrollbar(wrap)
        scroll.pack(side="right", fill="y")
        self.log = tk.Text(wrap, height=12, font=("Consolas", 9), wrap="word",
                           yscrollcommand=scroll.set, state="disabled")
        self.log.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.log.yview)

    # ------------------------------------------------------------ actions ----
    def detect(self):
        self._run([PYTHON, str(SCRIPT), "detect"], "Detecting phone", "detect")

    def plan_firmware(self):
        folder = self._folder()
        if not folder:
            return
        cmd = firmware_command("plan", folder, wipe=self.wipe_var.get(),
                               only=self.only_var.get())
        self._run(cmd, "Planning firmware", "plan")

    def flash_firmware(self):
        folder = self._folder()
        if not folder:
            return
        cmd = firmware_command(
            "flash", folder,
            wipe=self.wipe_var.get(),
            check_device=self.check_var.get(),
            only=self.only_var.get(),
            wait=self._wait(self.wait_var),
        )
        lines = [f"Firmware: {folder}", "", f"Command: {shlex.join(cmd)}", ""]
        if self.wipe_var.get():
            lines.append("WARNING: CSC will erase all user data on the phone.")
        if self.check_var.get():
            lines.append("The phone's own partition table will be checked first.")
        lines += ["", "Put the phone in Download mode before continuing.", "Flash now?"]
        if not messagebox.askyesno("Flash firmware?", "\n".join(lines), icon="warning"):
            return
        self._run(cmd, "Flashing firmware", "flash")

    def plan_image(self):
        pairs = self._pairs()
        if pairs is None:
            return
        cmd = image_command("plan", pairs, self.backend_var.get())
        self._run(cmd, "Planning image flash", "plan")

    def flash_image(self):
        pairs = self._pairs()
        if pairs is None:
            return
        cmd = image_command(
            "flash", pairs,
            backend=self.backend_var.get(),
            wait=self._wait(self.image_wait_var),
        )
        text = "\n".join([f"Backend: {self.backend_var.get()}"] +
                         [f"  {pair}" for pair in pairs] +
                         ["", f"Command: {shlex.join(cmd)}", "",
                          "Make sure this image matches the phone.", "Flash now?"])
        if not messagebox.askyesno("Flash image?", text, icon="warning"):
            return
        self._run(cmd, "Flashing image", "flash")

    def stop(self):
        if self.proc is not None:
            self._log("Stopping…")
            try:
                self.proc.terminate()
            except OSError:
                pass

    def clear_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", tk.END)
        self.log.config(state="disabled")

    # ------------------------------------------------------------ helpers ----
    def _folder(self) -> str | None:
        text = self.folder_var.get().strip()
        if not text:
            messagebox.showerror("Pick a folder", "Choose the folder that contains the firmware files.")
            return None
        path = Path(text).expanduser()
        if not path.is_dir():
            messagebox.showerror("Folder not found", f"{path} is not a folder.")
            return None
        return str(path)

    def _pairs(self) -> list[str] | None:
        pairs = []
        for _row, part_var, file_var in self.rows:
            part = part_var.get().strip()
            file = file_var.get().strip()
            if not part and not file:
                continue
            if not part:
                messagebox.showerror("Missing partition", "Every image needs a partition name.")
                return None
            if not re.fullmatch(r"[A-Za-z0-9_]+", part):
                messagebox.showerror("Bad partition", f"{part!r} is not a valid partition name.")
                return None
            path = Path(file).expanduser()
            if not path.is_file():
                messagebox.showerror("Image not found", f"{path} does not exist.")
                return None
            pairs.append(f"{part}={path}")
        if not pairs:
            messagebox.showerror("No images", "Add at least one partition and image file.")
            return None
        return pairs

    def _wait(self, var: tk.StringVar) -> int:
        try:
            return max(0, int(var.get() or 0))
        except ValueError:
            return 0

    def _browse_folder(self):
        start = Path(self.folder_var.get()).expanduser() if self.folder_var.get() else Path.home() / "Downloads"
        chosen = filedialog.askdirectory(title="Firmware folder",
                                         initialdir=str(start) if start.is_dir() else str(Path.home()))
        if chosen:
            self.folder_var.set(chosen)

    def _browse_image(self, var: tk.StringVar):
        chosen = filedialog.askopenfilename(
            title="Choose an image",
            initialdir=str(Path.home() / "Downloads"),
            filetypes=[("Android images", "*.img *.img.lz4 *.bin *.tar *.tar.md5"),
                       ("All files", "*.*")],
        )
        if chosen:
            var.set(chosen)

    def _add_row(self, part: str = "", path: str = ""):
        row = tk.Frame(self.rows_frame)
        row.pack(fill="x", pady=2)
        part_var = tk.StringVar(value=part)
        file_var = tk.StringVar(value=path)

        tk.Label(row, text="Partition", width=9, anchor="w").pack(side="left")
        tk.Entry(row, textvariable=part_var, width=13).pack(side="left")
        tk.Entry(row, textvariable=file_var).pack(side="left", fill="x", expand=True, padx=6)
        tk.Button(row, text="Browse…", command=lambda v=file_var: self._browse_image(v)).pack(side="left")
        tk.Button(row, text="✕", width=2, command=lambda: self._remove_row(row)).pack(side="left", padx=(6, 0))

        self.rows.append((row, part_var, file_var))

    def _remove_row(self, row: tk.Frame):
        row.destroy()
        self.rows = [entry for entry in self.rows if entry[0] is not row]

    # ---------------------------------------------------------- subprocess ----
    def _run(self, cmd: list[str], label: str, kind: str):
        if self.busy:
            messagebox.showinfo("Still working", "Wait for the current job to finish.")
            return
        self.busy = True
        self.current_kind = kind
        self.current_lines = []
        if kind == "detect":
            self.device_label.config(text="Checking…")
        self.status.config(text=label + "…")
        self._set_actions("disabled")
        self.stop_btn.config(state="normal")
        self._log("")
        self._log("$ " + shlex.join(cmd))
        threading.Thread(target=self._worker, args=(cmd,), daemon=True).start()

    def _worker(self, cmd: list[str]):
        code = -1
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=str(BASE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0,
            )
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                self._ui(self._append_output, line.rstrip("\n"))
            code = self.proc.wait()
        except Exception as exc:  # noqa: BLE001 - show it in the log
            self._ui(self._append_output, f"ERROR: {exc}")
        finally:
            self.proc = None
            self._ui(self._finished, code)

    def _append_output(self, line: str):
        self.current_lines.append(line)
        self._log(line)

    def _finished(self, code: int):
        self.busy = False
        self._set_actions("normal")
        self.stop_btn.config(state="disabled")
        self.status.config(text="Done." if code == 0 else f"Stopped or failed (exit {code}).")
        if self.current_kind == "detect":
            text = "\n".join(self.current_lines)
            if "No phone detected" in text:
                self.device_label.config(text="No phone detected — check the cable and mode.")
            else:
                modes = [line.strip() for line in self.current_lines if "->" in line]
                self.device_label.config(
                    text="; ".join(modes) if modes else "Phone detected — see output below.")
        self.current_kind = ""

    def _set_actions(self, state: str):
        for button in self.action_buttons:
            try:
                button.config(state=state)
            except tk.TclError:
                pass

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
        self.root.after(80, self._drain)

    def _log(self, message: str):
        self.log.config(state="normal")
        self.log.insert(tk.END, message + "\n")
        self.log.see(tk.END)
        self.log.config(state="disabled")

    def _on_close(self):
        if self.busy and self.proc is not None:
            if not messagebox.askyesno("Quit?", "A job is still running. Stop it and quit?"):
                return
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.root.destroy()


def main() -> int:
    if "--cli" in sys.argv[1:]:
        argv = [arg for arg in sys.argv[1:] if arg != "--cli"]
        from android_flash import main as cli_main
        return cli_main(argv)

    if not FROZEN and not SCRIPT.exists():
        raise SystemExit(f"android_flash.py not found next to this GUI ({SCRIPT})")
    root = tk.Tk()
    FlashWindow(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
