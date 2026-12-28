#!/usr/bin/env python3
from collections import deque
import curses
from datetime import datetime
import os
import subprocess
import sys
import textwrap
import time

sys.path.insert(0, "/opt/neverender")

from core.ai_copilot import AICopilot
from core.alerts import AlertRouter
from core.audit_watch import AuditWatch
from core.events import EventStore, FILTER_MODES
from core.netwatch import NetWatch
from core.ssh_guard import SSHGuard
from core.system import SystemCore
from core.themes import ThemeManager, THEMES
from core.plugin_loader import PluginManager
import platform
from core.launcher import AppLauncher
from core.tabs_v11 import ExtraTabsMixin

ROOT = "/opt/neverender"
AUTO_LOG = os.path.join(ROOT, "data", "auto.log")
SPARK_CHARS = "▁▂▃▄▅▆▇█"

def fmt_bytes(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:5.1f}{unit}"
        n /= 1024

class CommandDashboard(ExtraTabsMixin):
    def __init__(self):
        self.store = EventStore()
        self.router = AlertRouter(self.store)
        self.core = SystemCore()
        self.netwatch = NetWatch()
        self.sentinel = SSHGuard()
        self.audit = AuditWatch()
        self.copilot = AICopilot()
        self.themes = ThemeManager()
        self.plugins = PluginManager()
        self.launcher = AppLauncher()
        self.launch_modal = False
        self.launch_cursor = 0
        self.theme_modal = False
        self.theme_cursor = self.themes.current_idx

        self.active_tab = "matrix"
        self.init_v11_tabs()
        self.filter_idx = 0
        self.scroll_offset = 0
        self.selected_panel = 1
        self.detail_panel = None
        self.detail_scroll = 0
        self.cpu_history = deque([0.0] * 24, maxlen=24)

        self.ai_input = ""
        self.ai_scroll = 0
        self.spinner_idx = 0
        self.auth_stage = None
        self.auth_buf = ""
        self.auth_temp_pw = ""

    def log_auto(self, line):
        try:
            with open(AUTO_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def emit(self, raw_alert, default_source="sys"):
        rec = self.router.ingest(raw_alert, default_source=default_source)
        if rec:
            self.log_auto(self.store.format_line(rec))

    def safe(self, stdscr, y, x, text, attr=0, width=None):
        h, w = stdscr.getmaxyx()
        if y < 0 or y >= h or x < 0 or x >= w:
            return
        max_w = w - x - 1
        if width is not None:
            max_w = min(max_w, width)
        if max_w <= 0:
            return
        try:
            stdscr.addnstr(y, x, str(text), max_w, attr)
        except curses.error:
            pass

    def sparkline(self, values, width=10):
        vals = list(values)[-width:]
        if not vals:
            return ""
        return "".join(
            SPARK_CHARS[int(round((max(0.0, min(100.0, v)) / 100.0) * (len(SPARK_CHARS) - 1)))]
            for v in vals
        )

    def draw_box(self, stdscr, y, x, h, w, title, right_tag="", focused=False):
        if h < 4 or w < 10:
            return
        border_attr = (curses.color_pair(1) | curses.A_BOLD) if focused else curses.color_pair(6)
        title_attr = (curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD) if focused else (curses.color_pair(1) | curses.A_BOLD)
        tl, tr, bl, br, hz, vt = ("┏", "┓", "┗", "┛", "━", "┃") if focused else ("╭", "╮", "╰", "╯", "─", "│")

        self.safe(stdscr, y, x, tl + hz * (w - 2) + tr, border_attr)
        label = f" ▸ {title} " if focused else f" {title} "
        self.safe(stdscr, y, x + 2, label, title_attr, width=w - 4)
        if right_tag and w > len(label) + len(right_tag) + 6:
            self.safe(stdscr, y, x + w - len(right_tag) - 3, f" {right_tag} ", curses.color_pair(2), width=len(right_tag) + 2)

        for row in range(y + 1, y + h - 1):
            self.safe(stdscr, row, x, vt, border_attr)
            self.safe(stdscr, row, x + w - 1, vt, border_attr)
        self.safe(stdscr, y + h - 1, x, bl + hz * (w - 2) + br, border_attr)

    def draw_bar(self, stdscr, y, x, width, pct, warn=70.0, crit=85.0):
        if width < 4:
            return
        pct = max(0.0, min(100.0, pct))
        filled = int(round((pct / 100.0) * width))
        if pct >= crit:
            attr = curses.color_pair(5) | curses.A_BOLD
        elif pct >= warn:
            attr = curses.color_pair(4)
        else:
            attr = curses.color_pair(3)
        self.safe(stdscr, y, x, "▰" * filled, attr)
        self.safe(stdscr, y, x + filled, "▱" * (width - filled), curses.color_pair(6))

    def event_attr(self, severity):
        if severity == "CRITICAL":
            return curses.color_pair(5) | curses.A_BOLD
        if severity == "HIGH":
            return curses.color_pair(5)
        if severity == "WARNING":
            return curses.color_pair(4)
        return curses.color_pair(3)

    def is_kali_running(self):
        try:
            return subprocess.run(["tmux", "has-session", "-t", "kali-vm"], capture_output=True, timeout=1).returncode == 0
        except Exception:
            return False

    def open_tmux_shell(self, stdscr):
        curses.def_prog_mode()
        curses.endwin()
        os.system("clear")
        print("=== CRUX//OS PERSISTENT TMUX SHELL (/root | session: crux-shell) ===")
        print("=== Press Ctrl+B then D to detach & save, or 'exit' to close. ===")
        try:
            subprocess.run(["tmux", "new-session", "-A", "-s", "crux-shell", "-c", "/root"], cwd="/root")
        except FileNotFoundError:
            subprocess.run(["/bin/bash", "-l"], cwd="/root")
        curses.reset_prog_mode()
        stdscr.clear()
        stdscr.refresh()

    def open_kali_vm(self, stdscr):
        curses.def_prog_mode()
        curses.endwin()
        os.system("clear")
        print("=== CRUX//OS KALI 2026.4 LAB VM (session: kali-vm | 2048M KVM) ===")
        print("=== Press Ctrl+B then D to detach & keep Kali running. ===")
        try:
            subprocess.run(["/opt/neverender/bin/kali-vm", "start"])
        except Exception as e:
            print(f"Failed to launch kali-vm: {e}")
            time.sleep(2)
        curses.reset_prog_mode()
        stdscr.clear()
        stdscr.refresh()

    def get_gentoo_logo_lines(self):
        try:
            res = subprocess.run(
                ["fastfetch", "--logo", "gentoo", "--structure", "none", "--pipe", "true"],
                capture_output=True, text=True, timeout=2
            )
            if res.returncode == 0:
                lines = [ln.rstrip() for ln in res.stdout.splitlines() if ln.strip()]
                if lines:
                    return lines[:18]
        except Exception:
            pass
        return [
            "         -/oyddmdhs+:.                ",
            "     -odNMMMMMMMMNNmhy+-`             ",
            "   -yNMMMMMMMMMMMNNNmmdhy+-           ",
            " `omMMMMMMMMMMMMNmdmmmmddhhy/`        ",
            " omMMMMMMMMMMMNhhyyyohmdddhhhdo`      ",
            ".ydMMMMMMMMMMdhs++so/smdddhhhhdm+`    ",
            " oyhdmNMMMMMMMNdyooydmddddhhhhyhNd.   ",
            "  :oyhhdNNMMMMMMMNNNmmdddhhhhhyymMh   ",
            "    .:+sydNMMMMMNNNmmmdddhhhhhhmMmy   ",
            "       /mMMMMMMNNNmmmdddhhhhhmMNhs:   ",
            "    `oNMMMMMMMNNNmmmddddhhdmMNhs+`    ",
            "  `sNMMMMMMMMNNNmmmdddddmNMmhs/.      ",
            " /NMMMMMMMMNNNNmmmdddmNMNdso:`        ",
            "+MMMMMMMNNNNNmmmmdmNMNdso/-           ",
            "yMMNNNNNNNmmmmmNNMmhs+/-`             ",
            "/hMMNNNNNNNNMNdhs++/-`                ",
            "`/ohdmmddhys+++/:.`                   ",
            "  `-//////:--.                        ",
        ]

    def build_detail_lines(self, panel_id, sys_data, net_data):
        if panel_id in (1, 2, 5):
            return self.core.get_panel_details(panel_id)
        if panel_id == 3:
            return self.netwatch.get_detail_lines(sys_data)
        if panel_id == 4:
            lines = [
                f"VictoriaMetrics : {sys_data['services'].get('crux-victoriametrics', 'unknown').upper()} (TSDB: {sys_data['vm_health']})",
                f"Grafana         : {sys_data['services'].get('grafana', 'unknown').upper()} (127.0.0.1:3000)",
                f"Node Exporter   : {sys_data['services'].get('node_exporter', 'unknown').upper()} (127.0.0.1:9100)",
                f"SSHD Sentinel   : {self.sentinel.last_status_text}",
                f"Auditd Watcher  : {self.audit.status_text}",
                "",
                "ACTIVE KERNEL AUDIT RULES (auditctl -l):",
            ]
            try:
                res = subprocess.run(["auditctl", "-l"], capture_output=True, text=True, timeout=2)
                lines.extend("  " + l for l in res.stdout.splitlines())
            except Exception as e:
                lines.append(f"  auditctl error: {e}")
            return lines
        if panel_id == 6:
            running = self.is_kali_running()
            return [
                f"Kali VM State : {'RUNNING (tmux: kali-vm)' if running else 'STOPPED (press [K] to boot)'}",
                "Resources     : 2 vCPUs (host KVM) | 2048 MiB RAM cap",
                "Disk Overlay  : /opt/neverender/vms/kali/kali-work.qcow2",
                "Loopback SSH  : 127.0.0.1:2222 (run 'kali ssh')",
            ]
        if panel_id == 7:
            recs, _, _ = self.store.get_filtered(min_rank=1, limit=150, offset=0)
            return [self.store.format_line(r) for r in recs] or ["No recorded events."]
        posture, _ = self.store.get_posture()
        logo = self.get_gentoo_logo_lines()
        return [
            "  ▄▀▀ █▀▄ █ █ ▀▄▀   //   GENTOO LINUX WORKSTATION",
            "  ▀▄▄ █▀▄ ▀▄█ █ █   //   TACTICAL SECURITY COMMAND CENTER",
            "",
            *logo,
            "",
            f"  Posture     : {posture} (press [A] on Matrix to acknowledge alerts)",
            f"  AI Co-Pilot : {self.copilot.current_mode['label']} ({'UNLOCKED' if self.copilot.unlocked else 'LOCKED'})",
            f"  AI Memories : {len(self.copilot.memories_db)} facts in /opt/neverender/data/ai-memory.json",
            "  Hotkeys     : [Arrows/1-8] Select | [D] Details | [G] Root Tmux | [K] Kali VM | [TAB] AI",
            "",
            *self.plugins.get_all_details(),
        ]

    def draw_launch_modal(self, stdscr, h, w, usable_w):
        apps = self.launcher.apps
        total = len(apps)
        box_w = min(82, usable_w - 4)
        max_visible = max(4, h - 12)
        visible_count = min(total, max_visible)
        box_h = visible_count + 6
        bx = max(2, (w - box_w) // 2)
        by = max(4, (h - box_h) // 2)

        scroll = getattr(self, "launch_scroll", 0)
        if self.launch_cursor < scroll:
            scroll = self.launch_cursor
        elif self.launch_cursor >= scroll + visible_count:
            scroll = self.launch_cursor - visible_count + 1
        self.launch_scroll = scroll

        end_idx = min(total, scroll + visible_count)
        tag = f" {scroll + 1}-{end_idx} of {total} APPS "
        self.draw_box(
            stdscr, by, bx, box_h, box_w,
            "NEVERENDER UNIVERSAL LAUNCHER  //  [↑/↓] Scroll  [ENTER] Launch",
            right_tag=tag,
            focused=True,
        )
        for row_i, idx in enumerate(range(scroll, end_idx)):
            app = apps[idx]
            selected = (idx == self.launch_cursor)
            installed = self.launcher.is_installed(app)
            marker = "▸" if selected else " "
            st = "[READY]" if installed else "[MISSING]"
            row_txt = f" {marker} {app['name']:<26} {st:<10} {app['desc']}"
            attr = (curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD) if selected else curses.color_pair(3 if installed else 6)
            self.safe(stdscr, by + 2 + row_i, bx + 2, row_txt, attr, width=box_w - 4)

        self.safe(
            stdscr, by + box_h - 2, bx + 2,
            "[↑/↓] Browse All Apps  |  [ENTER] Launch  |  [ESC / L] Close",
            curses.color_pair(4), width=box_w - 4,
        )

    def draw_theme_modal(self, stdscr, h, w, usable_w):
        box_w = min(68, usable_w - 4)
        box_h = len(THEMES) + 7
        bx = max(2, (w - box_w) // 2)
        by = max(4, (h - box_h) // 2)

        self.draw_box(
            stdscr, by, bx, box_h, box_w,
            f"THEME PICKER  //  DEVICE: {self.themes.device_id}",
            right_tag="[↑/↓] Preview  [ENTER] Save",
            focused=True,
        )
        self.safe(
            stdscr, by + 1, bx + 2,
            f"Saved profile for '{self.themes.device_id}' in /opt/neverender/data/themes.json:",
            curses.color_pair(2), width=box_w - 4,
        )
        for idx, t in enumerate(THEMES):
            selected = (idx == self.theme_cursor)
            active = (idx == self.themes.current_idx)
            marker = "▸" if selected else " "
            badge = " [SAVED]" if active else ""
            row_txt = f" {marker} {t['name']:<16} — {t['desc']}{badge}"
            attr = (curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD) if selected else curses.color_pair(2)
            self.safe(stdscr, by + 3 + idx, bx + 2, row_txt, attr, width=box_w - 4)

        self.safe(
            stdscr, by + box_h - 2, bx + 2,
            "[ENTER] Apply & Save for this Device   |   [ESC / T] Cancel",
            curses.color_pair(4), width=box_w - 4,
        )

    def draw_detail_modal(self, stdscr, h, w, usable_w, sys_data, net_data):
        titles = {
            1: "01 // CORE RESOURCES", 2: "02 // WORKLOAD & VS CODE",
            3: "03 // NETWATCH & INCOMING", 4: "04 // SENTINEL & AUDITD",
            5: "05 // STORAGE & KERNEL", 6: "06 // KALI 2026.4 LAB VM",
            7: "07 // FULL EVENT STREAM", 8: "08 // CRUX//OS x GENTOO",
        }
        pid = self.detail_panel
        lines = self.build_detail_lines(pid, sys_data, net_data)
        box_h = max(10, h - 5)
        vis_h = max(1, box_h - 2)
        self.detail_scroll = max(0, min(self.detail_scroll, max(0, len(lines) - vis_h)))
        tag = f"{self.detail_scroll + 1}-{min(len(lines), self.detail_scroll + vis_h)}/{len(lines)}"
        self.draw_box(stdscr, 4, 1, box_h, usable_w, titles.get(pid, "DETAILS"), right_tag=tag, focused=True)
        for idx, line in enumerate(lines[self.detail_scroll : self.detail_scroll + vis_h]):
            attr = curses.color_pair(6) | curses.A_BOLD if (pid == 8 and 3 <= idx <= 20) else curses.color_pair(2)
            self.safe(stdscr, 5 + idx, 3, line, attr, width=usable_w - 5)

    def draw_compact_view(self, stdscr, h, w, usable_w, sys_data, net_data):
        sel = self.selected_panel
        kali_on = self.is_kali_running()
        cpu = sys_data["cpu"]
        ram_g, tot_g = sys_data["ram_used"] / 1048576.0, sys_data["ram_total"] / 1048576.0
        temp = sys_data["temp"]
        t_str = f"{temp:.1f}C" if temp else "N/A"
        filter_name, min_rank = FILTER_MODES[self.filter_idx]
        c = self.store.counts

        # Top compact telemetry card
        top_h = min(8, max(5, (h - 5) // 2))
        self.draw_box(stdscr, 4, 1, top_h, usable_w, f"NEVERENDER COMPACT HUD  [PANEL 0{sel}]", f"CPU {cpu:.0f}%", focused=(sel <= 6))
        rows = [
            (f"CORE : CPU {cpu:4.0f}% | RAM {ram_g:.1f}/{tot_g:.0f}G | TEMP {t_str} | LOAD {sys_data['load'].split()[0]}", curses.color_pair(2)),
            (f"NET  : ▼{fmt_bytes(sys_data['rx'])}/s ▲{fmt_bytes(sys_data['tx'])}/s | IN:{net_data.get('incoming_count', 0)} SSH:{net_data['ssh_sessions']}", curses.color_pair(3)),
            (f"SEC  : SSHD [{self.sentinel.last_status_text}] | AUDIT [{self.audit.status_text}] | VM [{sys_data['vm_health']}]", curses.color_pair(1)),
            (f"LAB  : Kali KVM [{'UP' if kali_on else 'OFF'}] ([K]) | Tmux ([G]) | Apps ([L]) | Theme ([T])", curses.color_pair(4)),
            (f"AI   : [{'UNLOCKED' if self.copilot.unlocked else 'LOCKED'}] {self.copilot.current_mode['label']} ([TAB])", curses.color_pair(6)),
        ]
        for idx, (txt, attr) in enumerate(rows[: max(1, top_h - 2)]):
            self.safe(stdscr, 5 + idx, 3, txt, attr, width=usable_w - 4)

        # Bottom compact event stream
        bot_y = 4 + top_h
        bot_h = h - bot_y - 1
        if bot_h >= 4:
            feed_rows = max(1, bot_h - 2)
            filtered, _, actual_off = self.store.get_filtered(min_rank=min_rank, limit=feed_rows, offset=self.scroll_offset)
            self.scroll_offset = actual_off
            self.draw_box(stdscr, bot_y, 1, bot_h, usable_w, f"EVENTS [{filter_name}]", f"C:{c['CRITICAL']} H:{c['HIGH']}", focused=(sel >= 7))
            if not filtered:
                self.safe(stdscr, bot_y + 1, 3, "No matching events.", curses.color_pair(6))
            else:
                for idx, rec in enumerate(filtered):
                    self.safe(stdscr, bot_y + 1 + idx, 3, self.store.format_line(rec), self.event_attr(rec["severity"]), width=usable_w - 4)

    def draw_matrix_view(self, stdscr, h, w, usable_w, sys_data, net_data):
        if self.launch_modal:
            self.draw_launch_modal(stdscr, h, w, usable_w)
            return
        if self.theme_modal:
            self.draw_theme_modal(stdscr, h, w, usable_w)
            return
        if self.detail_panel is not None:
            self.draw_detail_modal(stdscr, h, w, usable_w, sys_data, net_data)
            return
        if h < 23 or w < 96:
            self.draw_compact_view(stdscr, h, w, usable_w, sys_data, net_data)
            return

        gap = 1
        col_w = (usable_w - 2 * gap) // 3
        x1, x2, x3 = 1, 1 + col_w + gap, 1 + 2 * (col_w + gap)
        r1_y, r1_h, r2_y, r2_h = 4, 7, 11, 7
        sel = self.selected_panel

        # 01 // CORE
        self.draw_box(stdscr, r1_y, x1, r1_h, col_w, "01 // CORE", f"LOAD {sys_data['load'].split()[0]}", focused=(sel == 1))
        bar_w = max(6, col_w - 22)
        cpu = sys_data["cpu"]
        self.safe(stdscr, r1_y + 1, x1 + 2, f"CPU {cpu:4.0f}%", curses.color_pair(2))
        self.draw_bar(stdscr, r1_y + 1, x1 + 11, bar_w, cpu)
        self.safe(stdscr, r1_y + 1, x1 + 12 + bar_w, self.sparkline(self.cpu_history, width=8), curses.color_pair(1))
        ram_g, tot_g = sys_data["ram_used"] / 1048576.0, sys_data["ram_total"] / 1048576.0
        ram_pct = (ram_g / tot_g * 100.0) if tot_g else 0.0
        self.safe(stdscr, r1_y + 2, x1 + 2, f"RAM {ram_pct:4.0f}%", curses.color_pair(2))
        self.draw_bar(stdscr, r1_y + 2, x1 + 11, bar_w, ram_pct, warn=65.0, crit=80.0)
        self.safe(stdscr, r1_y + 2, x1 + 12 + bar_w, f"{ram_g:.1f}/{tot_g:.0f}G", curses.color_pair(5 if sys_data["ram_critical"] else 6))
        swp_g, swp_t = sys_data["swap_used"] / 1048576.0, sys_data["swap_total"] / 1048576.0
        self.safe(stdscr, r1_y + 3, x1 + 2, f"SWP {(swp_g/swp_t*100 if swp_t else 0):4.0f}%", curses.color_pair(2))
        self.draw_bar(stdscr, r1_y + 3, x1 + 11, bar_w, (swp_g/swp_t*100 if swp_t else 0))
        temp = sys_data["temp"]
        self.safe(stdscr, r1_y + 4, x1 + 2, f"TEMP : {f'{temp:.1f}C' if temp else 'N/A'}   GUARD: 6.0G", curses.color_pair(3))
        self.safe(stdscr, r1_y + 5, x1 + 2, "PRESS [D] FOR HWMON SENSORS", curses.color_pair(6))

        # 02 // WORKLOAD
        vs_cnt, vs_mb = net_data["vscode_procs"], net_data["vscode_ram_mb"]
        vs_on = vs_cnt > 0
        self.draw_box(stdscr, r1_y, x2, r1_h, col_w, "02 // WORKLOAD", "VSCODE" if vs_on else "IDLE", focused=(sel == 2))
        self.safe(stdscr, r1_y + 1, x2 + 2, f"EDITOR  : {'● RUNNING (' + str(vs_cnt) + ')' if vs_on else '○ STANDBY'}", curses.color_pair(3 if vs_on else 6))
        self.safe(stdscr, r1_y + 2, x2 + 2, f"VSC RSS : {vs_mb:.1f} MiB", curses.color_pair(2))
        self.safe(stdscr, r1_y + 3, x2 + 2, f"WORKERS : {net_data['dev_procs']} dev processes", curses.color_pair(2))
        self.safe(stdscr, r1_y + 4, x2 + 2, f"TOP MEM : {net_data['top_proc']}", curses.color_pair(1), width=col_w - 4)
        self.safe(stdscr, r1_y + 5, x2 + 2, "PRESS [D] FOR PROCESS TABLE", curses.color_pair(6))

        # 03 // NETWATCH
        self.draw_box(stdscr, r1_y, x3, r1_h, col_w, "03 // NETWATCH", "wlp2s0", focused=(sel == 3))
        self.safe(stdscr, r1_y + 1, x3 + 2, f"RATE  : ▼ {fmt_bytes(sys_data['rx'])}/s  ▲ {fmt_bytes(sys_data['tx'])}/s", curses.color_pair(3))
        self.safe(stdscr, r1_y + 2, x3 + 2, f"PORTS : {', '.join(net_data['listening_ports'][:4]) or 'none'}", curses.color_pair(1), width=col_w - 4)
        self.safe(stdscr, r1_y + 3, x3 + 2, f"CONNS : IN:{net_data.get('incoming_count', 0)}  ESTAB:{net_data['established_count']}  SSH:{net_data['ssh_sessions']}", curses.color_pair(2))
        self.safe(stdscr, r1_y + 4, x3 + 2, f"LAN   : {len(net_data['neighbors'])} ARP hosts  |  nft: DROP", curses.color_pair(6))
        self.safe(stdscr, r1_y + 5, x3 + 2, "PRESS [D] FOR INCOMING LOG", curses.color_pair(6))

        # 04 // SENTINEL
        self.draw_box(stdscr, r2_y, x1, r2_h, col_w, "04 // SENTINEL", "GUARD", focused=(sel == 4))
        vm, sshd_st = sys_data["vm_health"], self.sentinel.last_status_text
        self.safe(stdscr, r2_y + 1, x1 + 2, f"SSHD   : ● {sshd_st}", curses.color_pair(3 if sshd_st == "ACTIVE" else 5))
        self.safe(stdscr, r2_y + 2, x1 + 2, f"AUDITD : ● {self.audit.status_text}", curses.color_pair(3 if self.audit.status_text == "ACTIVE" else 5))
        self.safe(stdscr, r2_y + 3, x1 + 2, f"TSDB   : VM [{vm}]  |  Grafana", curses.color_pair(3 if vm == "UP" else 5))
        self.safe(stdscr, r2_y + 4, x1 + 2, "POLICY : Alert-Only (No Auto-Ban)", curses.color_pair(6))
        self.safe(stdscr, r2_y + 5, x1 + 2, "PRESS [D] FOR AUDIT RULES", curses.color_pair(6))

        # 05 // STORAGE
        self.draw_box(stdscr, r2_y, x2, r2_h, col_w, "05 // STORAGE", "NVMe", focused=(sel == 5))
        dsk_pct = sys_data["disk_pct"]
        self.safe(stdscr, r2_y + 1, x2 + 2, f"NVMe {dsk_pct:4.0f}%", curses.color_pair(2))
        self.draw_bar(stdscr, r2_y + 1, x2 + 12, max(6, col_w - 15), dsk_pct)
        nvme_t = sys_data.get("nvme_temp")
        self.safe(stdscr, r2_y + 2, x2 + 2, f"SSD TEMP : {nvme_t:.1f} C" if nvme_t else "SSD TEMP : N/A", curses.color_pair(3))
        self.safe(stdscr, r2_y + 3, x2 + 2, f"KERNEL   : {sys_data.get('kernel', '')[:col_w-14]}", curses.color_pair(1))
        self.safe(stdscr, r2_y + 4, x2 + 2, "SHELL    : [G] Persistent /root", curses.color_pair(2))
        self.safe(stdscr, r2_y + 5, x2 + 2, "PRESS [D] FOR DISK MOUNTS", curses.color_pair(6))

        # 06 // KALI LAB
        kali_on = self.is_kali_running()
        self.draw_box(stdscr, r2_y, x3, r2_h, col_w, "06 // KALI LAB", "KVM", focused=(sel == 6))
        self.safe(stdscr, r2_y + 1, x3 + 2, "STATE  : ● RUNNING (2048M)" if kali_on else "STATE  : ○ STANDBY", curses.color_pair(3 if kali_on else 6) | curses.A_BOLD)
        self.safe(stdscr, r2_y + 2, x3 + 2, "DISTRO : Kali Linux 2026.4", curses.color_pair(2))
        self.safe(stdscr, r2_y + 3, x3 + 2, "ACCESS : 127.0.0.1:2222 (NAT)", curses.color_pair(1))
        self.safe(stdscr, r2_y + 4, x3 + 2, "LAUNCH : Press [K] for Console", curses.color_pair(4))
        self.safe(stdscr, r2_y + 5, x3 + 2, "DETACH : Ctrl+B then D", curses.color_pair(6))

        # BOTTOM 50% / 50% SPLIT: 07 // EVENTS + 08 // GENTOO x OPS
        bot_y = r2_y + r2_h
        bot_h = h - bot_y - 1
        if bot_h >= 4:
            half_w = (usable_w - gap) // 2
            bx1, bx2 = 1, 1 + half_w + gap
            filter_name, min_rank = FILTER_MODES[self.filter_idx]
            c = self.store.counts
            feed_rows = max(1, bot_h - 2)
            filtered, _, actual_off = self.store.get_filtered(min_rank=min_rank, limit=feed_rows, offset=self.scroll_offset)
            self.scroll_offset = actual_off

            self.draw_box(stdscr, bot_y, bx1, bot_h, half_w, f"07 // EVENTS [{filter_name}]", f"C:{c['CRITICAL']} H:{c['HIGH']} W:{c['WARNING']}", focused=(sel == 7))
            if not filtered:
                self.safe(stdscr, bot_y + 1, bx1 + 2, "No matching events.", curses.color_pair(6))
            else:
                for idx, rec in enumerate(filtered):
                    self.safe(stdscr, bot_y + 1 + idx, bx1 + 2, self.store.format_line(rec), self.event_attr(rec["severity"]), width=half_w - 4)

            ai_mode = self.copilot.current_mode["label"]
            ai_lock = "UNLOCKED" if self.copilot.unlocked else "LOCKED"
            code_st = "READY" if self.launcher.is_installed(self.launcher.apps[0]) else "INSTALLING"
            ff_st = "READY" if self.launcher.is_installed(self.launcher.apps[1]) else "MISSING"
            plug_summary = ", ".join(self.plugins.status_lines) if self.plugins.status_lines else "none (/opt/neverender/plugins)"
            ai_txt_st = "CUSTOM (ai.txt)" if os.path.exists("/home/char4life/Downloads/ai.txt") else "DEFAULT"

            self.draw_box(stdscr, bot_y, bx2, bot_h, half_w, "08 // SYSTEM & OPS", f"SEL:0{sel} | [L] APPS", focused=(sel == 8))
            ops = [
                (f"AI ENGINE   : [{ai_lock}] {ai_mode}  ([TAB] Open AI)", curses.color_pair(3 if self.copilot.unlocked else 1)),
                (f"PERSONA/MEM : {ai_txt_st}  |  {len(self.copilot.memories_db)} long-term memories", curses.color_pair(2)),
                (f"DESKTOP APPS: VS Code [{code_st}]  |  Firefox [{ff_st}]  ([L] Launch)", curses.color_pair(3 if code_st == "READY" else 4)),
                (f"VIRTUAL LAB : Kali 2026.4 KVM [{'RUNNING' if kali_on else 'STANDBY'}]  ([K] Console)", curses.color_pair(3 if kali_on else 6)),
                ("TRUSTED LAN : MacBook-Neo (.12)  |  Win-Desktop (.162)  |  Host (.248)", curses.color_pair(2)),
                (f"PLUGINS     : {plug_summary}", curses.color_pair(6)),
                (f"DEVICE UI   : {self.themes.device_id}  |  Theme: {self.themes.current_theme['name']} ([T])", curses.color_pair(1)),
                ("CONTROLS    : [L] Apps  [G] Tmux  [K] Kali  [T] Theme  [A] Ack  [C] Clear", curses.color_pair(4)),
            ]
            for idx in range(feed_rows):
                if idx < len(ops):
                    txt, attr = ops[idx]
                    self.safe(stdscr, bot_y + 1 + idx, bx2 + 2, txt, attr, width=half_w - 4)
                elif idx == len(ops):
                    self.safe(stdscr, bot_y + 1 + idx, bx2 + 2, "─" * max(4, half_w - 4), curses.color_pair(6))
                else:
                    extra_idx = idx - len(ops) - 1
                    extras = [
                        f"HOST NODE   : {platform.node()} ({platform.machine()})  |  Firewall: nftables DROP",
                        f"GRAFANA URL : http://127.0.0.1:3000  |  VictoriaMetrics: {sys_data['vm_health']}",
                        "EVENT STORE : /opt/neverender/data/security-events.jsonl (Auto-Persisted)",
                    ]
                    if extra_idx < len(extras):
                        self.safe(stdscr, bot_y + 1 + idx, bx2 + 2, extras[extra_idx], curses.color_pair(2), width=half_w - 4)

    def draw_ai_view(self, stdscr, h, w, usable_w, sys_data, net_data):
        chat_y = 4
        input_h = 3
        chat_h = max(8, h - chat_y - input_h - 1)
        mode = self.copilot.current_mode
        lock_state = "UNLOCKED" if self.copilot.unlocked else "LOCKED"
        mode_tag = f"[{lock_state}] {mode['label']}"
        spin_frames = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
        right_tag = f"{spin_frames[(self.spinner_idx + 1) % 10]} THINKING... | {mode_tag}" if self.copilot.busy else f"{mode_tag} | {self.copilot.model}"
        if self.copilot.busy:
            self.spinner_idx += 1

        self.draw_box(stdscr, chat_y, 1, chat_h, usable_w, "NEVERENDER // AI CO-PILOT  //  [Ctrl+E / F2] UNLOCK/MODE", right_tag=right_tag, focused=True)

        wrap_w = max(20, usable_w - 6)
        rendered = []
        for msg in self.copilot.get_messages():
            role, ts = msg["role"], msg["time"]
            if role == "user":
                prefix, attr = f"[{ts}] YOU > ", curses.color_pair(1) | curses.A_BOLD
            elif role == "ai":
                prefix, attr = f"[{ts}] NEVERENDER//AI > ", curses.color_pair(3)
            elif role == "prompt_exec":
                prefix, attr = f"[{ts}] ACTION > ", curses.color_pair(4) | curses.A_BOLD
            elif role == "exec":
                prefix, attr = f"[{ts}] OUTPUT > ", curses.color_pair(2)
            elif role == "error":
                prefix, attr = f"[{ts}] ERROR > ", curses.color_pair(5) | curses.A_BOLD
            else:
                prefix, attr = f"[{ts}] SYS > ", curses.color_pair(6)

            for p_idx, para in enumerate(msg["text"].splitlines() or [""]):
                wrapped = textwrap.wrap(para, width=max(15, wrap_w - len(prefix))) or [""]
                for w_idx, chunk in enumerate(wrapped):
                    rendered.append(((prefix + chunk) if (p_idx == 0 and w_idx == 0) else (" " * len(prefix) + chunk), attr))
            rendered.append(("", 0))

        visible_h = max(1, chat_h - 2)
        self.ai_scroll = max(0, min(self.ai_scroll, max(0, len(rendered) - visible_h)))
        start_idx = max(0, len(rendered) - visible_h - self.ai_scroll)
        for idx, (line_text, attr) in enumerate(rendered[start_idx : start_idx + visible_h]):
            self.safe(stdscr, chat_y + 1 + idx, 3, line_text, attr, width=usable_w - 5)

        in_y = chat_y + chat_h
        if self.auth_stage:
            self.safe(stdscr, in_y, 1, "┏" + "━" * (usable_w - 2) + "┓", curses.color_pair(5) | curses.A_BOLD)
            self.safe(stdscr, in_y + 1, 1, "┃", curses.color_pair(5) | curses.A_BOLD)
            prompts = {
                "code": " [AUTH 1/2] ENTER UNLOCK CODE: ",
                "setup1": " [AUTH 2/2] CREATE SECONDARY PASSWORD (min 6 chars): ",
                "setup2": " [AUTH 2/2] CONFIRM SECONDARY PASSWORD: ",
                "verify": " [AUTH 2/2] ENTER SECONDARY PASSWORD: ",
            }
            lbl = prompts.get(self.auth_stage, " AUTH: ")
            self.safe(stdscr, in_y + 1, 2, lbl + ("*" * len(self.auth_buf)) + "█  ([ESC] Cancel)", curses.color_pair(5) | curses.A_BOLD, width=usable_w - 3)
            self.safe(stdscr, in_y + 1, usable_w, "┃", curses.color_pair(5) | curses.A_BOLD)
            self.safe(stdscr, in_y + 2, 1, "┗" + "━" * (usable_w - 2) + "┛", curses.color_pair(5) | curses.A_BOLD)
        elif self.copilot.pending_cmd:
            self.safe(stdscr, in_y, 1, "┏" + "━" * (usable_w - 2) + "┓", curses.color_pair(4) | curses.A_BOLD)
            self.safe(stdscr, in_y + 1, 1, "┃", curses.color_pair(4) | curses.A_BOLD)
            confirm_txt = f" CONFIRM EXEC: {self.copilot.pending_cmd}  -->  [Y] APPROVE  |  [N] REJECT "
            self.safe(stdscr, in_y + 1, 2, confirm_txt, curses.color_pair(4) | curses.A_BOLD, width=usable_w - 3)
            self.safe(stdscr, in_y + 1, usable_w, "┃", curses.color_pair(4) | curses.A_BOLD)
            self.safe(stdscr, in_y + 2, 1, "┗" + "━" * (usable_w - 2) + "┛", curses.color_pair(4) | curses.A_BOLD)
        else:
            m_color = curses.color_pair(mode["color"])
            self.safe(stdscr, in_y, 1, "╭" + "─" * (usable_w - 2) + "╮", m_color)
            self.safe(stdscr, in_y + 1, 1, "│", m_color)
            prompt_prefix = f" [{mode['id'].upper()}] > "
            self.safe(stdscr, in_y + 1, 2, prompt_prefix, m_color | curses.A_BOLD)
            avail_in = max(10, usable_w - len(prompt_prefix) - 5)
            cursor_ch = "█" if not self.copilot.busy else "…"
            self.safe(stdscr, in_y + 1, 2 + len(prompt_prefix), self.ai_input[-avail_in:] + cursor_ch, curses.color_pair(2))
            self.safe(stdscr, in_y + 1, usable_w, "│", m_color)
            self.safe(stdscr, in_y + 2, 1, "╰" + "─" * (usable_w - 2) + "╯", m_color)

    def run(self, stdscr):
        curses.curs_set(0)
        stdscr.nodelay(True)
        curses.start_color()
        curses.use_default_colors()
        self.themes.apply()

        self.emit("SYS [INFO] NEVERENDER v1.2.0 Command Center online")

        while True:
            h, w = stdscr.getmaxyx()
            sys_data = self.core.poll()
            net_data, net_alerts = self.netwatch.poll()
            ssh_alerts = self.sentinel.poll()
            audit_alerts = self.audit.poll()
            plugin_alerts = self.plugins.poll()
            self.cpu_history.append(sys_data["cpu"])

            for alert in sys_data["alerts"]:
                self.emit(alert, default_source="core")
            for alert in net_alerts:
                self.emit(alert, default_source="net")
            for alert in ssh_alerts:
                self.emit(alert, default_source="ssh")
            for alert in audit_alerts:
                self.emit(alert, default_source="audit")
            for alert in plugin_alerts:
                self.emit(alert, default_source="plugin")

            stdscr.erase()
            usable_w = max(10, w - 2)
            node = platform.node().upper()
            uptime = sys_data.get("uptime", "unknown")
            clock = datetime.now().strftime("%H:%M:%S")
            posture, p_color = self.store.get_posture()
            posture_tag = f" POSTURE: {posture} "

            self.safe(stdscr, 0, 1, "╭" + "─" * (usable_w - 2) + "╮", curses.color_pair(1))
            self.safe(stdscr, 1, 1, "│", curses.color_pair(1))
            self.safe(stdscr, 2, 1, "│", curses.color_pair(1))
            self.safe(stdscr, 1, 3, "▄▀▀ █▀▄ █ █ ▀▄▀", curses.color_pair(1) | curses.A_BOLD)
            self.safe(stdscr, 2, 3, "NEVERENDER // GENTOO", curses.color_pair(6) | curses.A_BOLD)

            tab1_attr = (curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD) if self.active_tab == "matrix" else curses.color_pair(2)
            tab2_attr = (curses.color_pair(3) | curses.A_REVERSE | curses.A_BOLD) if self.active_tab == "ai" else curses.color_pair(2)
            tab3_attr = (curses.color_pair(4) | curses.A_REVERSE | curses.A_BOLD) if self.active_tab == "processes" else curses.color_pair(2)
            tab4_attr = (curses.color_pair(6) | curses.A_REVERSE | curses.A_BOLD) if self.active_tab == "plugins" else curses.color_pair(2)
            self.safe(stdscr, 1, 26, " [1] MATRIX ", tab1_attr)
            self.safe(stdscr, 1, 39, " [2] AI ", tab2_attr)
            self.safe(stdscr, 1, 48, " [3] PROCESSES ", tab3_attr)
            self.safe(stdscr, 1, 64, " [4] PLUGINS ", tab4_attr)
            self.safe(stdscr, 2, 27, f"DEV: {self.themes.device_id} [{self.themes.current_theme['name']}]  |  UP: {uptime}  |  {clock}", curses.color_pair(2))

            self.safe(stdscr, 1, max(3, w - len(posture_tag) - 3), posture_tag, curses.color_pair(p_color) | curses.A_REVERSE | curses.A_BOLD)
            self.safe(stdscr, 1, w - 2, "│", curses.color_pair(1))
            self.safe(stdscr, 2, w - 2, "│", curses.color_pair(1))
            self.safe(stdscr, 3, 1, "╰" + "─" * (usable_w - 2) + "╯", curses.color_pair(1))

            if self.active_tab == "matrix":
                self.draw_matrix_view(stdscr, h, w, usable_w, sys_data, net_data)
                keys_bar = " [D/ESC] Close  [↑/↓] Scroll  [G] Tmux  [K] Kali  [Q] Quit " if self.detail_panel else " [1-4/TAB] Tabs  [Arrows] Panel  [D] Details  [L] Apps  [T] Theme  [A] Ack  [Q] Quit "
            elif self.active_tab == "ai":
                self.draw_ai_view(stdscr, h, w, usable_w, sys_data, net_data)
                keys_bar = " [TAB] Next Tab  [Ctrl+E/F2] Unlock/Mode  [Ctrl+K] Lock  [Y/N] Confirm  [Ctrl+L] Clear  [ESC] Quit "
            elif self.active_tab == "processes":
                self.draw_processes_view(stdscr, h, w, usable_w)
                keys_bar = " [1-4/TAB] Tabs  [↑/↓] Select Process  [S] Sort CPU/RAM  [X] Terminate  [Q] Quit "
            else:
                self.draw_plugins_view(stdscr, h, w, usable_w)
                keys_bar = " [1-4/TAB] Tabs  [↑/↓] Select Plugin  [ENTER/T] Run Plugin  [R] Reload  [N] New Sample  [Q] Quit "

            self.safe(stdscr, h - 1, 1, keys_bar, curses.color_pair(1) | curses.A_REVERSE, width=usable_w)
            stdscr.refresh()

            for _ in range(10):
                key = stdscr.getch()
                if key == -1:
                    time.sleep(0.1)
                    continue
                if key == 9:
                    order = ["matrix", "ai", "processes", "plugins"]
                    self.active_tab = order[(order.index(self.active_tab) + 1) % len(order)]
                    break
                if self.active_tab != "ai" and key in (ord("1"), ord("2"), ord("3"), ord("4")):
                    self.active_tab = {"1": "matrix", "2": "ai", "3": "processes", "4": "plugins"}[chr(key)]
                    break
                if self.active_tab in ("processes", "plugins"):
                    if key in (ord("q"), ord("Q")) and not getattr(self, "proc_confirm_kill", None):
                        self.emit("SYS [INFO] command_center stopped")
                        return
                    if self.active_tab == "processes":
                        self.handle_processes_key(key)
                    else:
                        self.handle_plugins_key(key)
                    break
                if self.active_tab == "matrix":
                    if key in (ord("q"), ord("Q")):
                        self.emit("SYS [INFO] command_center stopped")
                        return
                    elif key in (ord("g"), ord("G")):
                        self.open_tmux_shell(stdscr)
                    elif key in (ord("k"), ord("K")):
                        self.open_kali_vm(stdscr)
                    elif self.launch_modal:
                        if key in (27, ord("l"), ord("L")):
                            self.launch_modal = False
                        elif key in (curses.KEY_DOWN, ord("j"), ord("J")):
                            self.launch_cursor = (self.launch_cursor + 1) % len(self.launcher.apps)
                        elif key in (curses.KEY_UP, ord("k"), ord("K")):
                            self.launch_cursor = (self.launch_cursor - 1) % len(self.launcher.apps)
                        elif key in (curses.KEY_ENTER, 10, 13):
                            app = self.launcher.apps[self.launch_cursor]
                            self.launch_modal = False
                            if app["type"] == "tui_kali":
                                self.open_kali_vm(stdscr)
                            elif app["type"] == "tui_tmux":
                                self.open_tmux_shell(stdscr)
                            else:
                                ok, msg = self.launcher.launch_gui(app)
                                self.emit(f"SYS [{'INFO' if ok else 'WARNING'}] {msg}")
                    elif self.theme_modal:
                        if key in (27, ord("t"), ord("T")):
                            self.theme_modal = False
                            self.themes.apply()
                        elif key in (curses.KEY_DOWN, ord("j"), ord("J")):
                            self.theme_cursor = (self.theme_cursor + 1) % len(THEMES)
                            self.themes.apply(self.theme_cursor)
                        elif key in (curses.KEY_UP, ord("k"), ord("K")):
                            self.theme_cursor = (self.theme_cursor - 1) % len(THEMES)
                            self.themes.apply(self.theme_cursor)
                        elif key in (curses.KEY_ENTER, 10, 13):
                            self.themes.select(self.theme_cursor)
                            self.theme_modal = False
                            self.emit(f"SYS [INFO] Theme set to {self.themes.current_theme['name']} for {self.themes.device_id}")
                    elif self.detail_panel is not None:
                        if key in (ord("d"), ord("D"), 27):
                            self.detail_panel = None
                            self.detail_scroll = 0
                        elif key in (curses.KEY_DOWN, ord("j"), ord("J")):
                            self.detail_scroll += 1
                        elif key in (curses.KEY_UP, ord("k"), ord("K")):
                            self.detail_scroll = max(0, self.detail_scroll - 1)
                    else:
                        if key in (ord("d"), ord("D"), curses.KEY_ENTER, 10, 13):
                            self.detail_panel = self.selected_panel
                            self.detail_scroll = 0
                        elif key == curses.KEY_RIGHT:
                            self.selected_panel = 1 if self.selected_panel == 8 else self.selected_panel + 1
                        elif key == curses.KEY_LEFT:
                            self.selected_panel = 8 if self.selected_panel == 1 else self.selected_panel - 1
                        elif key == curses.KEY_DOWN:
                            self.selected_panel = {1: 4, 2: 5, 3: 6, 4: 7, 5: 7, 6: 8, 7: 1, 8: 3}.get(self.selected_panel, 1)
                        elif key == curses.KEY_UP:
                            self.selected_panel = {1: 7, 2: 7, 3: 8, 4: 1, 5: 2, 6: 3, 7: 4, 8: 6}.get(self.selected_panel, 1)
                        elif key in (ord("1"), ord("2"), ord("3"), ord("4"), ord("5"), ord("6"), ord("7"), ord("8")):
                            self.selected_panel = int(chr(key))
                        elif key in (ord("f"), ord("F")):
                            self.filter_idx = (self.filter_idx + 1) % len(FILTER_MODES)
                            self.scroll_offset = 0
                        elif key in (ord("a"), ord("A")):
                            self.store.acknowledge_all()
                        elif key in (ord("c"), ord("C")):
                            self.store.clear_all()
                            self.scroll_offset = 0
                            self.emit("SYS [INFO] Security event log cleared")
                        elif key in (ord("t"), ord("T")):
                            self.theme_modal = True
                            self.theme_cursor = self.themes.current_idx
                        elif key in (ord("l"), ord("L")):
                            self.launch_modal = True
                            self.launch_cursor = 0
                else:
                    if self.auth_stage:
                        if key == 27:
                            self.auth_stage = None
                            self.auth_buf = ""
                            self.auth_temp_pw = ""
                        elif key in (curses.KEY_BACKSPACE, 127, 8):
                            self.auth_buf = self.auth_buf[:-1]
                        elif key in (curses.KEY_ENTER, 10, 13):
                            val = self.auth_buf
                            self.auth_buf = ""
                            if self.auth_stage == "code":
                                if self.copilot.verify_unlock_code(val):
                                    self.auth_stage = "verify" if self.copilot.is_secondary_configured() else "setup1"
                                else:
                                    self.auth_stage = None
                                    self.emit("AI [WARNING] Failed AI unlock code attempt")
                            elif self.auth_stage == "setup1":
                                if len(val) >= 6:
                                    self.auth_temp_pw = val
                                    self.auth_stage = "setup2"
                                else:
                                    self.auth_stage = None
                                    self.emit("AI [WARNING] Secondary password too short (min 6 chars)")
                            elif self.auth_stage == "setup2":
                                if val == self.auth_temp_pw:
                                    self.copilot.set_secondary_password(val)
                                    self.emit("AI [INFO] Secondary password configured and execution unlocked")
                                else:
                                    self.emit("AI [WARNING] Secondary password confirmation mismatch")
                                self.auth_temp_pw = ""
                                self.auth_stage = None
                            elif self.auth_stage == "verify":
                                if self.copilot.verify_secondary_password(val):
                                    self.emit("AI [INFO] 2FA verified - AI command execution unlocked")
                                else:
                                    self.emit("AI [WARNING] Failed AI secondary password attempt")
                                self.auth_stage = None
                        elif 32 <= key <= 126:
                            self.auth_buf += chr(key)
                    elif self.copilot.pending_cmd:
                        if key in (ord("y"), ord("Y")):
                            self.copilot.approve_pending()
                            self.ai_scroll = 0
                        elif key in (ord("n"), ord("N"), 27):
                            self.copilot.reject_pending()
                            self.ai_scroll = 0
                    elif key == 27:
                        self.emit("SYS [INFO] command_center stopped")
                        return
                    elif key == 12:
                        self.copilot.clear_chat()
                        self.ai_scroll = 0
                    elif key in (5, curses.KEY_F2):
                        if not self.copilot.unlocked:
                            self.auth_stage = "code"
                            self.auth_buf = ""
                        else:
                            self.copilot.cycle_mode()
                        self.ai_scroll = 0
                    elif key == 11:
                        self.copilot.lock_execution()
                        self.ai_scroll = 0
                    elif key in (curses.KEY_ENTER, 10, 13):
                        if self.ai_input.strip() and not self.copilot.busy:
                            snap = self.copilot.build_context_snapshot(sys_data, net_data, self.store)
                            self.copilot.send_prompt(self.ai_input, context_snapshot=snap)
                            self.ai_input = ""
                            self.ai_scroll = 0
                    elif key in (curses.KEY_BACKSPACE, 127, 8):
                        self.ai_input = self.ai_input[:-1]
                    elif key == curses.KEY_PPAGE:
                        self.ai_scroll += 5
                    elif key == curses.KEY_NPAGE:
                        self.ai_scroll = max(0, self.ai_scroll - 5)
                    elif 32 <= key <= 126:
                        self.ai_input += chr(key)
                break

def main():
    dash = CommandDashboard()
    try:
        curses.wrapper(dash.run)
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()
