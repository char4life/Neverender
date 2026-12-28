#!/usr/bin/env python3
"""Universal Cross-Platform App Scanner & Launcher (macOS, Windows, Linux)."""

import os
import platform
import shutil
import subprocess
from pathlib import Path

OS_NAME = platform.system()

class AppLauncher:
    def __init__(self):
        self.apps = self._discover_all_apps()

    def _discover_all_apps(self):
        found = []
        seen = set()

        def add_app(app_id, name, desc, app_type, bin_path, cmd):
            key = name.lower()
            if key in seen:
                return
            seen.add(key)
            found.append({
                "id": app_id,
                "name": name[:26],
                "desc": desc[:42],
                "type": app_type,
                "bin": bin_path,
                "cmd": cmd,
            })

        if OS_NAME == "Darwin":
            app_dirs = [
                Path("/Applications"),
                Path("/System/Applications"),
                Path("/System/Applications/Utilities"),
                Path.home() / "Applications",
            ]
            for d in app_dirs:
                if not d.exists():
                    continue
                for item in sorted(d.glob("*.app")):
                    name = item.stem
                    add_app(name.lower(), name, f"macOS App ({d.name})", "gui", str(item), ["open", "-a", str(item)])

        elif OS_NAME == "Windows":
            start_dirs = [
                Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
                Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            ]
            for d in start_dirs:
                if not d.exists():
                    continue
                for lnk in sorted(d.rglob("*.lnk")):
                    name = lnk.stem
                    if any(skip in name.lower() for skip in ("uninstall", "help", "readme", "website")):
                        continue
                    add_app(name.lower(), name, "Windows Start Menu App", "gui", str(lnk), str(lnk))

        else:
            if Path("/opt/neverender/bin/kali-vm").exists():
                add_app("kali", "Kali Linux Lab VM", "Headless Kali KVM console", "tui_kali", "qemu-system-x86_64", "/opt/neverender/bin/kali-vm start")
            if shutil.which("tmux"):
                add_app("tmux", "Persistent Tmux Shell", "Attach saved tmux session", "tui_tmux", "tmux", "tmux new-session -A -s neverender-shell")

            desktop_dirs = [
                Path("/usr/share/applications"),
                Path("/usr/local/share/applications"),
                Path.home() / ".local/share/applications",
            ]
            for d in desktop_dirs:
                if not d.exists():
                    continue
                for df in sorted(d.glob("*.desktop")):
                    name, exec_cmd, no_disp = None, None, False
                    try:
                        for line in df.read_text(encoding="utf-8", errors="ignore").splitlines():
                            if line.startswith("Name=") and not name:
                                name = line.split("=", 1)[1].strip()
                            elif line.startswith("Exec=") and not exec_cmd:
                                exec_cmd = line.split("=", 1)[1].strip()
                            elif line.strip() in ("NoDisplay=true", "Hidden=true"):
                                no_disp = True
                        if name and exec_cmd and not no_disp:
                            clean_cmd = " ".join(p for p in exec_cmd.split() if not p.startswith("%"))
                            bin_name = clean_cmd.split()[0]
                            add_app(df.stem, name, f"Linux App ({bin_name})", "gui", bin_name, clean_cmd)
                    except Exception:
                        pass

        # Also add detected developer/terminal CLI tools across all OSes
        for tool, desc in [("code", "Visual Studio Code"), ("git", "Git CLI"), ("python3", "Python 3 Runtime"), ("htop", "Interactive Process Viewer"), ("vim", "Vim Editor")]:
            w = shutil.which(tool)
            if w and tool == "code":
                add_app("vscode", "Visual Studio Code", "Open workspace in VS Code", "gui", w, [w, str(Path.home() / ".neverender")])

        return sorted(found, key=lambda a: a["name"].lower()) or [
            {"id": "shell", "name": "System Shell", "desc": "Default OS Terminal", "type": "gui", "bin": "sh", "cmd": "sh"}
        ]

    def is_installed(self, app):
        b = app.get("bin", "")
        return Path(b).exists() or shutil.which(b) is not None

    def launch_gui(self, app):
        if not self.is_installed(app):
            return False, f"'{app['name']}' is not installed."
        try:
            if OS_NAME == "Darwin":
                subprocess.Popen(app["cmd"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True, f"Opened {app['name']} on macOS"
            elif OS_NAME == "Windows":
                os.startfile(app["cmd"])
                return True, f"Launched {app['name']} on Windows"
            else:
                cmd = app["cmd"] if isinstance(app["cmd"], str) else " ".join(app["cmd"])
                if os.geteuid() == 0 and Path("/run/user/1000").exists():
                    w_socks = sorted(Path("/run/user/1000").glob("wayland-[0-9]"))
                    w_disp = w_socks[0].name if w_socks else "wayland-0"
                    shell_cmd = f"XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY={w_disp} DISPLAY=:0 setsid -f {cmd} >/dev/null 2>&1"
                    subprocess.Popen(["su", "-s", "/bin/sh", "char4life", "-c", shell_cmd])
                else:
                    subprocess.Popen(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return True, f"Launched {app['name']}"
        except Exception as exc:
            return False, f"Launch failed: {exc}"
