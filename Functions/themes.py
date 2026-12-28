#!/usr/bin/env python3
import curses
import json
import os
from pathlib import Path

THEME_FILE = Path("/opt/crux-os/data/themes.json")

DEVICE_NAMES = {
    "192.168.0.12": "MacBook-Neo",
    "192.168.0.162": "Win-Desktop",
    "192.168.0.248": "CRUX-Host",
}

THEMES = [
    {
        "id": "cyber-cyan",
        "name": "CYBER-CYAN",
        "desc": "Electric cyan frames, magenta Gentoo accents, emerald gauges",
        "pairs": {
            1: curses.COLOR_CYAN,     # Primary borders & headers
            2: curses.COLOR_WHITE,    # Standard text
            3: curses.COLOR_GREEN,    # Healthy / active
            4: curses.COLOR_YELLOW,   # Warning / action
            5: curses.COLOR_RED,      # Critical / error
            6: curses.COLOR_MAGENTA,  # Secondary accent / Gentoo swirl
        },
    },
    {
        "id": "gentoo-violet",
        "name": "GENTOO-VIOLET",
        "desc": "Deep purple Portage frames, cyan telemetry, neon green status",
        "pairs": {
            1: curses.COLOR_MAGENTA,
            2: curses.COLOR_WHITE,
            3: curses.COLOR_GREEN,
            4: curses.COLOR_YELLOW,
            5: curses.COLOR_RED,
            6: curses.COLOR_CYAN,
        },
    },
    {
        "id": "matrix-phosphor",
        "name": "MATRIX-PHOSPHOR",
        "desc": "Classic monochrome phosphor green terminal with red criticals",
        "pairs": {
            1: curses.COLOR_GREEN,
            2: curses.COLOR_WHITE,
            3: curses.COLOR_GREEN,
            4: curses.COLOR_YELLOW,
            5: curses.COLOR_RED,
            6: curses.COLOR_GREEN,
        },
    },
    {
        "id": "amber-terminal",
        "name": "AMBER-TERMINAL",
        "desc": "Retro industrial gold/amber CRT console with crisp white text",
        "pairs": {
            1: curses.COLOR_YELLOW,
            2: curses.COLOR_WHITE,
            3: curses.COLOR_YELLOW,
            4: curses.COLOR_CYAN,
            5: curses.COLOR_RED,
            6: curses.COLOR_YELLOW,
        },
    },
    {
        "id": "crimson-ops",
        "name": "CRIMSON-OPS",
        "desc": "Red-team tactical HUD with crimson frames & cyan telemetry",
        "pairs": {
            1: curses.COLOR_RED,
            2: curses.COLOR_WHITE,
            3: curses.COLOR_CYAN,
            4: curses.COLOR_YELLOW,
            5: curses.COLOR_RED,
            6: curses.COLOR_MAGENTA,
        },
    },
    {
        "id": "ice-stealth",
        "name": "ICE-STEALTH",
        "desc": "Cool cobalt blue & high-contrast white for bright screens",
        "pairs": {
            1: curses.COLOR_BLUE,
            2: curses.COLOR_WHITE,
            3: curses.COLOR_CYAN,
            4: curses.COLOR_YELLOW,
            5: curses.COLOR_RED,
            6: curses.COLOR_CYAN,
        },
    },
]

class ThemeManager:
    def __init__(self):
        self.device_id = self._detect_device()
        self.profiles = self._load_profiles()
        saved_id = self.profiles.get(self.device_id, "cyber-cyan")
        self.current_idx = 0
        for idx, t in enumerate(THEMES):
            if t["id"] == saved_id:
                self.current_idx = idx
                break

    def _detect_device(self):
        ssh_client = os.environ.get("SSH_CLIENT", "").strip()
        if not ssh_client:
            # Also inspect parent process SSH_CLIENT if launched via `su -`
            try:
                ppid = os.getppid()
                env_bytes = Path(f"/proc/{ppid}/environ").read_bytes()
                for entry in env_bytes.split(b"\x00"):
                    if entry.startswith(b"SSH_CLIENT="):
                        ssh_client = entry.split(b"=", 1)[1].decode("utf-8", errors="replace").strip()
                        break
            except Exception:
                pass
        if ssh_client:
            ip = ssh_client.split()[0]
            return DEVICE_NAMES.get(ip, f"SSH-{ip}")
        return "Local-Console"

    def _load_profiles(self):
        try:
            if THEME_FILE.exists():
                data = json.loads(THEME_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save_profiles(self):
        try:
            THEME_FILE.parent.mkdir(parents=True, exist_ok=True)
            THEME_FILE.write_text(json.dumps(self.profiles, indent=2) + "\n", encoding="utf-8")
            os.chmod(THEME_FILE, 0o600)
            os.chown(THEME_FILE, 0, 0)
        except OSError:
            pass

    @property
    def current_theme(self):
        return THEMES[self.current_idx]

    def apply(self, idx=None):
        t = THEMES[self.current_idx if idx is None else idx]
        for pair_id, fg in t["pairs"].items():
            curses.init_pair(pair_id, fg, -1)

    def select(self, idx):
        self.current_idx = idx % len(THEMES)
        self.profiles[self.device_id] = THEMES[self.current_idx]["id"]
        self._save_profiles()
        self.apply()
