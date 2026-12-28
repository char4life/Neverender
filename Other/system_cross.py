#!/usr/bin/env python3
import glob
import os
import platform
import shutil
import subprocess
import time
from core.compat import OS_NAME

try:
    import psutil
except ImportError:
    psutil = None

RAM_LIMIT_KIB = 6 * 1024 * 1024


class SystemCore:
    def __init__(self, ram_limit_kib=RAM_LIMIT_KIB):
        self.ram_limit_kib = ram_limit_kib
        self.previous_cpu = None
        self.previous_net = None
        self.was_ram_critical = False
        self.last_service_check = 0.0
        self.service_cache = {}
        self.vm_health = "N/A" if OS_NAME != "Linux" else "CHECKING"

    def read_cpu(self):
        if OS_NAME != "Linux":
            return float(psutil.cpu_percent(interval=None)) if psutil else 0.0
        with open("/proc/stat") as f:
            values = list(map(int, f.readline().split()[1:]))
        idle = values[3] + values[4]
        total = sum(values)
        result = 0.0
        if self.previous_cpu:
            dt = total - self.previous_cpu[0]
            di = idle - self.previous_cpu[1]
            if dt > 0:
                result = (1.0 - di / dt) * 100.0
        self.previous_cpu = (total, idle)
        return result

    def read_memory(self):
        if OS_NAME != "Linux":
            if psutil:
                vm = psutil.virtual_memory()
                sm = psutil.swap_memory()
                return int(vm.used // 1024), int(vm.total // 1024), int(sm.total // 1024), int(sm.free // 1024)
            return 0, 1, 0, 0
        data = {}
        with open("/proc/meminfo") as f:
            for line in f:
                parts = line.split()
                data[parts[0].rstrip(":")] = int(parts[1])
        return data["MemTotal"] - data["MemAvailable"], data["MemTotal"], data.get("SwapTotal", 0), data.get("SwapFree", 0)

    def read_disk(self):
        d = shutil.disk_usage(os.path.abspath(os.sep))
        return d.used, d.total

    def read_temperature(self):
        if OS_NAME != "Linux":
            if psutil and hasattr(psutil, "sensors_temperatures"):
                try:
                    temps = psutil.sensors_temperatures() or {}
                    vals = [t.current for entries in temps.values() for t in entries if 0 < t.current < 150]
                    return max(vals) if vals else None
                except Exception:
                    return None
            return None
        vals = []
        for tp in glob.glob("/sys/class/hwmon/hwmon*/temp*_input"):
            try:
                v = int(open(tp).read().strip()) / 1000.0
                if 0 < v < 150:
                    vals.append(v)
            except Exception:
                pass
        return max(vals) if vals else None

    def read_uptime(self):
        if OS_NAME != "Linux":
            secs = max(0, int(time.time() - psutil.boot_time())) if psutil else 0
        else:
            try:
                secs = int(float(open("/proc/uptime").read().split()[0]))
            except OSError:
                return "unknown"
        days, rem = divmod(secs, 86400)
        hrs, rem = divmod(rem, 3600)
        mins, _ = divmod(rem, 60)
        return f"{days}d {hrs:02d}h {mins:02d}m" if days > 0 else f"{hrs:02d}h {mins:02d}m"

    def read_load(self):
        if hasattr(os, "getloadavg"):
            try:
                l1, l5, l15 = os.getloadavg()
                return f"{l1:.2f} {l5:.2f} {l15:.2f}"
            except OSError:
                pass
        return f"{self.read_cpu():.1f}%"

    def read_network(self):
        now = time.monotonic()
        if OS_NAME != "Linux":
            if not psutil:
                return (0.0, 0.0)
            io = psutil.net_io_counters()
            rx, tx = io.bytes_recv, io.bytes_sent
        else:
            rx = tx = 0
            with open("/proc/net/dev") as f:
                for line in f.readlines()[2:]:
                    parts = line.split()
                    if len(parts) >= 10 and parts[0] != "lo:":
                        rx += int(parts[1])
                        tx += int(parts[9])
        rates = (0.0, 0.0)
        if self.previous_net:
            elapsed = now - self.previous_net[2]
            if elapsed > 0:
                rates = ((rx - self.previous_net[0]) / elapsed, (tx - self.previous_net[1]) / elapsed)
        self.previous_net = (rx, tx, now)
        return rates

    def check_services(self):
        if OS_NAME != "Linux":
            return {}, "N/A"
        now = time.monotonic()
        if now - self.last_service_check >= 5.0:
            for name in ("neverenderd", "sshd"):
                try:
                    res = subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True, timeout=2)
                    self.service_cache[name] = res.stdout.strip() or "unknown"
                except Exception:
                    self.service_cache[name] = "unknown"
            self.last_service_check = now
        return self.service_cache, "NOMINAL"

    def read_nvme_temp(self):
        return None

    def get_panel_details(self, panel_id):
        lines = []
        if panel_id == 1:
            lines.append(f"OS / Kernel  : {platform.system()} {platform.release()}")
            lines.append(f"Architecture : {platform.machine()} ({os.cpu_count() or 1} logical cores)")
            lines.append(f"Uptime       : {self.read_uptime()}")
            lines.append(f"Load Average : {self.read_load()}")
        elif panel_id == 2 and psutil:
            lines.append("TOP PROCESSES BY MEMORY (RSS):")
            procs = []
            for p in psutil.process_iter(["pid", "name", "memory_info"]):
                try:
                    rss = (p.info["memory_info"].rss if p.info.get("memory_info") else 0) // 1024
                    procs.append((rss, p.info["pid"], p.info.get("name") or ""))
                except Exception:
                    pass
            for rss, pid, comm in sorted(procs, reverse=True)[:14]:
                lines.append(f"  PID {pid:<6} {rss/1024:6.1f} MiB  {comm:<18}")
        elif panel_id == 5 and psutil:
            lines.append("FILESYSTEM & STORAGE PARTITIONS:")
            for part in psutil.disk_partitions():
                try:
                    u = shutil.disk_usage(part.mountpoint)
                    lines.append(f"  {part.device:<20} {part.mountpoint:<20} {u.used/(1024**3):.1f}/{u.total/(1024**3):.1f} GiB")
                except Exception:
                    pass
        return lines

    def poll(self):
        cpu = self.read_cpu()
        used, total, swap_total, swap_free = self.read_memory()
        disk_used, disk_total = self.read_disk()
        rx, tx = self.read_network()
        svcs, vm_health = self.check_services()
        critical = used > self.ram_limit_kib
        self.was_ram_critical = critical
        return {
            "cpu": cpu, "ram_used": used, "ram_total": total, "ram_critical": critical,
            "swap_used": swap_total - swap_free, "swap_total": swap_total,
            "disk_pct": (disk_used / disk_total) * 100.0, "temp": self.read_temperature(),
            "nvme_temp": None, "kernel": platform.release(), "load": self.read_load(),
            "uptime": self.read_uptime(), "rx": rx, "tx": tx,
            "services": svcs, "vm_health": vm_health, "alerts": [],
        }
