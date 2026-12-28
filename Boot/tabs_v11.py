#!/usr/bin/env python3
"""Neverender v1.1.1 - Tab 3 (Process Manager) & Tab 4 (Plugin Runner + [H] Help)."""

import curses
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

PLUGIN_HELP_TEXT = [
    "=== WHAT ARE NEVERENDER PLUGINS? ===",
    "Plugins are small Python (.py) scripts inside your plugins/ folder that add custom",
    "checks, automations, or monitors to Neverender without editing the main app.",
    "",
    "1. HOW TO TRY ONE RIGHT NOW:",
    "   - Press [N] to auto-create 'sample_health_check.py' in your plugins folder.",
    "   - Press [ENTER] or [T] to run the highlighted plugin and see its output here.",
    "",
    "2. HOW TO WRITE YOUR OWN PLUGIN:",
    "   - Drop any .py file into ~/.neverender/plugins/ (or /opt/neverender/plugins/).",
    "   - Define a `def run():` function that returns a short status string (or prints text).",
    "   - Press [R] in Neverender to hot-reload your new plugin without restarting!",
]

class ExtraTabsMixin:
    def init_v11_tabs(self):
        self.proc_cursor = 0
        self.proc_scroll = 0
        self.proc_sort = "ram"
        self.proc_paused = False
        self.proc_cache = []
        self.proc_last_fetch = 0.0
        self.proc_confirm_kill = None
        self.proc_status_msg = "[↑/↓] Select (Auto-Pauses)  [P] Resume/Pause  [S] Sort  [X] Kill"
        self.plugin_cursor = 0
        self.plugin_help = False
        self.plugin_output = ["Press [H] for Plugin Guide | [N] Create Sample | [ENTER/T] Run | [R] Reload"]

    def _get_process_list(self, force=False):
        now = time.monotonic()
        if not force and self.proc_cache and (self.proc_paused or self.proc_confirm_kill or (now - self.proc_last_fetch < 3.0)):
            return self.proc_cache
        procs = []
        if psutil:
            for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_info", "status"]):
                try:
                    info = p.info
                    rss_mb = (info["memory_info"].rss if info.get("memory_info") else 0) / (1024 * 1024)
                    cpu_pct = float(info.get("cpu_percent") or 0.0)
                    user = (info.get("username") or "sys").split("\\")[-1][:12]
                    procs.append({
                        "pid": info["pid"],
                        "name": (info.get("name") or "unknown")[:26],
                        "user": user,
                        "cpu": cpu_pct,
                        "ram_mb": rss_mb,
                        "status": (info.get("status") or "run")[:10],
                    })
                except Exception:
                    pass
        key_fn = (lambda x: x["cpu"]) if self.proc_sort == "cpu" else (lambda x: x["ram_mb"])
        self.proc_cache = sorted(procs, key=key_fn, reverse=True)
        self.proc_last_fetch = now
        return self.proc_cache

    def draw_processes_view(self, stdscr, h, w, usable_w):
        box_h = max(8, h - 5)
        state_lbl = "PAUSED" if self.proc_paused else "LIVE 3s"
        self.draw_box(stdscr, 4, 1, box_h, usable_w, "PROCESS & RESOURCE MANAGER  //  [↑/↓] Select  [P] Pause  [S] Sort  [X] Kill", right_tag=f" {state_lbl} | {self.proc_sort.upper()} ", focused=True)
        procs = self._get_process_list()
        if not procs:
            self.safe(stdscr, 6, 3, "No process telemetry available.", curses.color_pair(4))
            return
        self.proc_cursor = max(0, min(self.proc_cursor, len(procs) - 1))
        visible_rows = max(1, box_h - 5)
        if self.proc_cursor < self.proc_scroll:
            self.proc_scroll = self.proc_cursor
        elif self.proc_cursor >= self.proc_scroll + visible_rows:
            self.proc_scroll = self.proc_cursor - visible_rows + 1

        header = f"  {'PID':<8} {'USER':<13} {'CPU%':>6} {'RAM (MiB)':>11} {'STATUS':<11} PROCESS"
        self.safe(stdscr, 5, 2, header, curses.color_pair(1) | curses.A_BOLD, width=usable_w - 4)
        for idx in range(visible_rows):
            p_idx = self.proc_scroll + idx
            if p_idx >= len(procs):
                break
            pr = procs[p_idx]
            line = f"  {pr['pid']:<8} {pr['user']:<13} {pr['cpu']:>5.1f}% {pr['ram_mb']:>10.1f}M {pr['status']:<11} {pr['name']}"
            if p_idx == self.proc_cursor:
                attr = curses.color_pair(5 if self.proc_confirm_kill else 1) | curses.A_REVERSE | curses.A_BOLD
            else:
                attr = curses.color_pair(4 if pr["ram_mb"] > 1024 else 2)
            self.safe(stdscr, 6 + idx, 2, line, attr, width=usable_w - 4)

        footer_y = 4 + box_h - 2
        if self.proc_confirm_kill:
            k_pid, k_name = self.proc_confirm_kill
            self.safe(stdscr, footer_y, 3, f"CONFIRM TERMINATE PID {k_pid} ({k_name})? Press [Y] to Kill or [N] to Cancel", curses.color_pair(5) | curses.A_BOLD, width=usable_w - 6)
        else:
            self.safe(stdscr, footer_y, 3, f"TOTAL: {len(procs)} tasks  |  {self.proc_status_msg}", curses.color_pair(3), width=usable_w - 6)

    def handle_processes_key(self, key):
        procs = self._get_process_list()
        if self.proc_confirm_kill:
            k_pid, k_name = self.proc_confirm_kill
            if key in (ord("y"), ord("Y")):
                try:
                    psutil.Process(k_pid).terminate() if psutil else os.kill(k_pid, signal.SIGTERM)
                    self.proc_status_msg = f"Sent SIGTERM to PID {k_pid} ({k_name})"
                    self.emit(f"PROC [WARNING] Terminated PID {k_pid} ({k_name})")
                except Exception as exc:
                    self.proc_status_msg = f"Failed to kill PID {k_pid}: {exc}"
                self.proc_confirm_kill = None
                self._get_process_list(force=True)
            elif key in (ord("n"), ord("N"), 27):
                self.proc_confirm_kill = None
                self.proc_status_msg = "Termination cancelled."
            return
        if key in (curses.KEY_DOWN, ord("j"), ord("J")) and procs:
            self.proc_paused = True
            self.proc_cursor = min(len(procs) - 1, self.proc_cursor + 1)
            self.proc_status_msg = "Auto-paused while browsing ([P] to resume live updates)"
        elif key in (curses.KEY_UP, ord("k"), ord("K")) and procs:
            self.proc_paused = True
            self.proc_cursor = max(0, self.proc_cursor - 1)
            self.proc_status_msg = "Auto-paused while browsing ([P] to resume live updates)"
        elif key in (ord("p"), ord("P")):
            self.proc_paused = not self.proc_paused
            self.proc_status_msg = "Paused." if self.proc_paused else "Resumed live 3s updates."
            if not self.proc_paused:
                self._get_process_list(force=True)
        elif key in (ord("s"), ord("S")):
            self.proc_sort = "cpu" if self.proc_sort == "ram" else "ram"
            self.proc_status_msg = f"Sorted by {self.proc_sort.upper()}"
            self._get_process_list(force=True)
        elif key in (ord("x"), ord("X")) and procs:
            self.proc_paused = True
            sel = procs[self.proc_cursor]
            self.proc_confirm_kill = (sel["pid"], sel["name"])

    def _get_plugin_files(self):
        p_dir = Path(os.environ.get("NEVERENDER_HOME", "/opt/neverender" if Path("/opt/neverender").exists() else str(Path.home() / ".neverender"))) / "plugins"
        p_dir.mkdir(parents=True, exist_ok=True)
        return sorted(p_dir.glob("*.py")), p_dir

    def draw_plugins_view(self, stdscr, h, w, usable_w):
        total_h = max(12, h - 5)
        if self.plugin_help:
            self.draw_box(stdscr, 4, 1, total_h, usable_w, "NEVERENDER PLUGIN GUIDE  //  Press [H] or [ESC] to Return", right_tag=" TUTORIAL ", focused=True)
            for idx, line in enumerate(PLUGIN_HELP_TEXT[:max(1, total_h - 2)]):
                attr = (curses.color_pair(1) | curses.A_BOLD) if line.startswith(("===", "1.", "2.")) else curses.color_pair(2)
                self.safe(stdscr, 5 + idx, 3, line, attr, width=usable_w - 6)
            return
        top_h = max(6, total_h // 2)
        bot_h = total_h - top_h
        files, p_dir = self._get_plugin_files()
        self.draw_box(stdscr, 4, 1, top_h, usable_w, "PLUGIN MANAGER  //  [H] Help Guide  [N] New Sample  [ENTER/T] Run  [R] Reload", right_tag=f" COUNT: {len(files)} ", focused=True)
        if not files:
            self.safe(stdscr, 6, 3, f"No plugins yet in {p_dir}. Press [H] for guide or [N] to create a sample!", curses.color_pair(4))
        else:
            self.plugin_cursor = max(0, min(self.plugin_cursor, len(files) - 1))
            for idx, fpath in enumerate(files[:max(1, top_h - 3)]):
                st = fpath.stat()
                mod_time = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                line = f"  [{idx + 1}] {fpath.name:<28} {st.st_size:>6} B   Updated: {mod_time}"
                attr = (curses.color_pair(3) | curses.A_REVERSE | curses.A_BOLD) if idx == self.plugin_cursor else curses.color_pair(2)
                self.safe(stdscr, 6 + idx, 2, line, attr, width=usable_w - 4)
        self.draw_box(stdscr, 4 + top_h, 1, bot_h, usable_w, "PLUGIN EXECUTION OUTPUT", right_tag=" [H] HELP ", focused=False)
        for idx, line in enumerate(self.plugin_output[:max(1, bot_h - 2)]):
            self.safe(stdscr, 5 + top_h + idx, 3, line, curses.color_pair(2), width=usable_w - 6)

    def handle_plugins_key(self, key):
        if key in (ord("h"), ord("H")) or (self.plugin_help and key == 27):
            self.plugin_help = not self.plugin_help
            return
        if self.plugin_help:
            return
        files, p_dir = self._get_plugin_files()
        if key in (curses.KEY_DOWN, ord("j"), ord("J")) and files:
            self.plugin_cursor = min(len(files) - 1, self.plugin_cursor + 1)
        elif key in (curses.KEY_UP, ord("k"), ord("K")) and files:
            self.plugin_cursor = max(0, self.plugin_cursor - 1)
        elif key in (ord("r"), ord("R")):
            try:
                self.plugins.reload()
            except Exception:
                pass
            self.plugin_output = [f"[{datetime.now().strftime('%H:%M:%S')}] Reloaded {len(files)} plugin(s) from {p_dir}"]
        elif key in (ord("n"), ord("N")):
            sample = p_dir / "sample_health_check.py"
            sample.write_text('#!/usr/bin/env python3\nimport platform, time\ndef run():\n    return f"Sample check OK on {platform.node()} ({platform.system()}) @ {time.strftime(\'%H:%M:%S\')}"\nif __name__ == "__main__":\n    print(run())\n', encoding="utf-8")
            self.plugin_output = [f"Created starter plugin: {sample}", "Press [ENTER] or [T] to execute it now!"]
        elif key in (curses.KEY_ENTER, 10, 13, ord("t"), ord("T")) and files:
            target = files[self.plugin_cursor]
            ts = datetime.now().strftime("%H:%M:%S")
            try:
                res = subprocess.run([sys.executable, str(target)], capture_output=True, text=True, timeout=5)
                out = (res.stdout or res.stderr or "(completed with no output)").strip().splitlines()
                self.plugin_output = [f"[{ts}] Executed {target.name} (exit {res.returncode}):"] + out[:8]
            except Exception as exc:
                self.plugin_output = [f"[{ts}] Error running {target.name}: {exc}"]
