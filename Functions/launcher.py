#!/usr/bin/env python3
import os
from pathlib import Path
import shutil
import subprocess

APPS = [
    {
        "id": "vscode",
        "name": "Visual Studio Code",
        "desc": "Launch VS Code on /opt/crux-os (KDE Wayland as char4life)",
        "type": "gui",
        "bin": "code",
        "cmd": "code /opt/crux-os",
    },
    {
        "id": "firefox",
        "name": "Firefox Web Browser",
        "desc": "Open Firefox (http://127.0.0.1:3000 Grafana ready)",
        "type": "gui",
        "bin": "firefox-bin",
        "cmd": "firefox-bin http://127.0.0.1:3000",
    },
    {
        "id": "konsole",
        "name": "KDE Konsole Terminal",
        "desc": "Open a desktop terminal window as char4life",
        "type": "gui",
        "bin": "konsole",
        "cmd": "konsole",
    },
    {
        "id": "dolphin",
        "name": "Dolphin File Manager",
        "desc": "Browse /opt/crux-os and /home/char4life visually",
        "type": "gui",
        "bin": "dolphin",
        "cmd": "dolphin /opt/crux-os",
    },
    {
        "id": "kali",
        "name": "Kali Linux 2026.4 Lab VM",
        "desc": "Attach to headless Kali KVM console (2048M)",
        "type": "tui_kali",
        "bin": "qemu-system-x86_64",
        "cmd": "/opt/crux-os/bin/kali-vm start",
    },
    {
        "id": "tmux",
        "name": "Persistent Root Tmux Shell",
        "desc": "Drop into /root inside saved tmux session (crux-shell)",
        "type": "tui_tmux",
        "bin": "tmux",
        "cmd": "tmux new-session -A -s crux-shell -c /root",
    },
]

class AppLauncher:
    def __init__(self):
        self.apps = APPS

    def is_installed(self, app):
        return shutil.which(app["bin"]) is not None

    def _detect_wayland_display(self):
        run_dir = Path("/run/user/1000")
        if run_dir.exists():
            socks = sorted(run_dir.glob("wayland-[0-9]"))
            if socks:
                return socks[0].name
        return "wayland-0"

    def launch_gui(self, app):
        if not self.is_installed(app):
            return False, f"'{app['bin']}' is not installed on this host."
        w_disp = self._detect_wayland_display()
        has_gui = Path(f"/run/user/1000/{w_disp}").exists() or Path("/tmp/.X11-unix/X0").exists()
        if not has_gui:
            return False, "No active local KDE Wayland/X11 session on /run/user/1000 (log in on local monitor first)."

        shell_cmd = (
            f"XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY={w_disp} DISPLAY=:0 "
            f"setsid -f {app['cmd']} >/dev/null 2>&1"
        )
        try:
            subprocess.Popen(["su", "-s", "/bin/sh", "char4life", "-c", shell_cmd])
            return True, f"Launched {app['name']} as char4life ({w_disp})"
        except Exception as e:
            return False, f"Launch failed: {e}"
