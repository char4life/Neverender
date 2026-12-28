#!/usr/bin/env python3
"""Neverender v1.1.0 - Tab 3 (Process Manager) & Tab 4 (Plugin Runner)."""

import curses
import os
import signal
import subprocess
from datetime import datetime
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None


class ExtraTabsMixin:
    def init_v11_tabs(self):
        self.proc_cursor = 0
        self.proc_scroll = 0
        self.proc_sort = "ram"
        self.proc_confirm_kill = None
        self.proc_status_msg = "Select a process and press [S] Sort, [X] Terminate"
        self.plugin_cursor = 0
        self.plugin_output = ["Select a plugin and press [ENTER]/[T] to run, [R] Reload, [N] New Sample"]

    def _get_process_list(self):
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
        elif os.path.exists("/proc"):
            for entry in os.scandir("/proc"):
                if not entry.name.isdigit():
                    continue
                try:
                    comm = Path(entry.path, "comm").read_text().strip()
                    rss_kb = 0
                    for ln in Path(entry.path, "status").read_text().splitlines():
                        if ln.startswith("VmRSS:"):
                            rss_kb = int(ln.split()[1])
                            break
                    procs.append({
                        "pid": int(entry.name),
                        "name": comm[:26],
                        "user": "linux",
                        "cpu": 0.0,
                        "ram_mb": rss_kb / 1024.0,
                        "status": "running",
                    })
                except Exception:
                    pass
        key_fn = (lambda x: x["cpu"]) if self.proc_sort == "cpu" else (lambda x: x["ram_mb"])
        return sorted(procs, key=key_fn, reverse=True)

    def draw_processes_view(self, stdscr, h, w, usable_w):
        box_h = max(8, h - 5)
        sort_tag = f" SORT: {self.proc_sort.upper()} ([S]) "
        self.draw_box(stdscr, 4, 1, box_h, usable_w, "PROCESS & RESOURCE MANAGER  //  [↑/↓] Select  [S] Sort  [X] Terminate", right_tag=sort_tag, focused=True)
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
            elif key in (ord("n"), ord("N"), 27):
                self.proc_confirm_kill = None
                self.proc_status_msg = "Termination cancelled."
            return
        if key in (curses.KEY_DOWN, ord("j"), ord("J")) and procs:
            self.proc_cursor = min(len(procs) - 1, self.proc_cursor + 1)
        elif key in (curses.KEY_UP, ord("k"), ord("K")) and procs:
            self.proc_cursor = max(0, self.proc_cursor - 1)
        elif key in (ord("s"), ord("S")):
            self.proc_sort = "cpu" if self.proc_sort == "ram" else "ram"
            self.proc_status_msg = f"Sorted by {self.proc_sort.upper()}"
        elif key in (ord("x"), ord("X")) and procs:
            sel = procs[self.proc_cursor]
            self.proc_confirm_kill = (sel["pid"], sel["name"])

    def _get_plugin_files(self):
        p_dir = Path(os.environ.get("NEVERENDER_HOME", "/opt/neverender" if Path("/opt/neverender").exists() else str(Path.home() / ".neverender"))) / "plugins"
        p_dir.mkdir(parents=True, exist_ok=True)
        return sorted(p_dir.glob("*.py")), p_dir

    def draw_plugins_view(self, stdscr, h, w, usable_w):
        total_h = max(10, h - 5)
        top_h = max(6, total_h // 2)
        bot_h = total_h - top_h
        files, p_dir = self._get_plugin_files()
        self.draw_box(stdscr, 4, 1, top_h, usable_w, "PLUGIN MANAGER & AUTOMATION  //  [ENTER/T] Run  [R] Reload  [N] New Sample", right_tag=f" COUNT: {len(files)} ", focused=True)
        if not files:
            self.safe(stdscr, 6, 3, f"No plugins found in {p_dir}. Press [N] to create a sample plugin.", curses.color_pair(4))
        else:
            self.plugin_cursor = max(0, min(self.plugin_cursor, len(files) - 1))
            for idx, fpath in enumerate(files[:max(1, top_h - 3)]):
                st = fpath.stat()
                mod_time = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                line = f"  [{idx + 1}] {fpath.name:<28} {st.st_size:>6} B   Updated: {mod_time}"
                attr = (curses.color_pair(3) | curses.A_REVERSE | curses.A_BOLD) if idx == self.plugin_cursor else curses.color_pair(2)
                self.safe(stdscr, 6 + idx, 2, line, attr, width=usable_w - 4)

        self.draw_box(stdscr, 4 + top_h, 1, bot_h, usable_w, "PLUGIN EXECUTION OUTPUT", right_tag=" LIVE ", focused=False)
        for idx, line in enumerate(self.plugin_output[:max(1, bot_h - 2)]):
            self.safe(stdscr, 5 + top_h + idx, 3, line, curses.color_pair(2), width=usable_w - 6)

    def handle_plugins_key(self, key):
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
                res = subprocess.run(["python3", str(target)], capture_output=True, text=True, timeout=5)
                out = (res.stdout or res.stderr or "(completed with no output)").strip().splitlines()
                self.plugin_output = [f"[{ts}] Executed {target.name} (exit {res.returncode}):"] + out[:8]
            except Exception as exc:
                self.plugin_output = [f"[{ts}] Error running {target.name}: {exc}"]
