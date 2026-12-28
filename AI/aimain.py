#!/usr/bin/env python3
from collections import deque
from datetime import datetime
import hashlib
import hmac
import json
import secrets
import os
from pathlib import Path
import re
import shlex
import subprocess
import threading
import urllib.error
import urllib.request

KEY_FILE = Path("/opt/crux-os/secrets/.gemini_key")
PERSONALITY_FILE = Path("/home/char4life/Downloads/ai.txt")
MEMORY_FILE = Path("/opt/crux-os/data/ai-memory.json")
MEM_TAG_RE = re.compile(r"\[\[MEM:\s*(.+?)\s*\]\]")
AUTH_FILE = Path("/opt/crux-os/secrets/.ai_auth.json")
UNLOCK_CODE = "admin4life"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

AI_MODES = [
    {
        "id": "nothing",
        "label": "NOTHING (READ-ONLY)",
        "color": 6,
        "desc": "Pure chat & telemetry analysis. Command execution disabled.",
    },
    {
        "id": "basic",
        "label": "BASIC (NO ROOT)",
        "color": 3,
        "desc": "Read-only diagnostics run as unprivileged user 'char4life'.",
    },
    {
        "id": "most",
        "label": "MOST (SCOPED ROOT)",
        "color": 4,
        "desc": "Scoped root diagnostics & safe service reloads (destructive ops blocked).",
    },
    {
        "id": "full",
        "label": "FULL !!! (EVERYTHING)",
        "color": 5,
        "desc": "Unrestricted root execution. Every command still requires [Y] approval.",
    },
]

BASIC_ALLOWED_BINS = {
    "uptime", "uname", "df", "free", "ps", "ss", "ip", "who", "w",
    "date", "ls", "cat", "head", "tail", "grep", "pgrep", "hostname",
}

MOST_ALLOWED_BINS = BASIC_ALLOWED_BINS | {
    "journalctl", "systemctl", "nft", "auditctl", "smartctl", "iostat",
    "lsof", "dmesg", "lsblk", "findmnt", "emerge", "equery",
}

MOST_BLOCKED_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bpoweroff\b",
    r"\binit\s+[06]\b",
    r"\bsystemctl\s+stop\s+nftables\b",
    r"\bnft\s+flush\b",
    r"\bpasswd\b",
    r">\s*/dev/sd",
    r">\s*/dev/nvme",
]

RUN_TAG_RE = re.compile(r"\[\[RUN:\s*(.+?)\s*\]\]")

BASE_SYSTEM_PROMPT = (
    "You are CRUX//AI, the embedded security and sysadmin co-pilot inside CRUX//OS "
    "(a custom Gentoo Linux workstation with Intel Alder Lake-N 4 cores, 8GB RAM, nftables, "
    "sshd hardened on wlp2s0, VictoriaMetrics, Grafana, Node Exporter, and SENTINEL SSH Guard). "
    "Note: sudo is not installed (root uses 'su -'). When asked to launch a GUI desktop app (like firefox or code) in FULL mode, launch it as user char4life attached to KDE Wayland using: su -s /bin/sh char4life -c 'XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 DISPLAY=:0 nohup <app> >/dev/null 2>&1 &'. Keep responses concise, practical, and terminal-friendly."
)

class AICopilot:
    def __init__(self, model=DEFAULT_MODEL):
        self.model = model
        self.mode_idx = 0
        self.unlocked = False
        self.memories_db = self._load_memories()
        self.messages = deque(maxlen=80)
        self.history_turns = deque(maxlen=12)
        self.busy = False
        self.pending_cmd = None
        self._lock = threading.Lock()

        self.messages.append({
            "role": "system",
            "time": datetime.now().strftime("%H:%M:%S"),
            "text": f"CRUX//AI online ({len(self.memories_db)} memories | personality: {'ai.txt' if PERSONALITY_FILE.exists() else 'default'}). Commands: /remember, /memories, /forget, /personality",
        })

    @property
    def current_mode(self):
        return AI_MODES[self.mode_idx]

    def _load_personality(self):
        try:
            if PERSONALITY_FILE.exists():
                custom = PERSONALITY_FILE.read_text(encoding="utf-8", errors="replace").strip()
                if custom:
                    return f"[CUSTOM PERSONALITY FROM ai.txt]:\n{custom[:4000]}"
        except OSError:
            pass
        return "[PERSONALITY]: Sharp, grounded, dry-witted tactical sysadmin & secops co-pilot."

    def _load_memories(self):
        try:
            if MEMORY_FILE.exists():
                data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return [str(x) for x in data if str(x).strip()]
        except Exception:
            pass
        return []

    def _save_memories(self):
        try:
            MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
            MEMORY_FILE.write_text(json.dumps(self.memories_db, indent=2) + "\n", encoding="utf-8")
            os.chmod(MEMORY_FILE, 0o600)
            os.chown(MEMORY_FILE, 0, 0)
        except OSError:
            pass

    def add_memory(self, fact):
        fact = fact.strip()
        if not fact:
            return
        with self._lock:
            if fact not in self.memories_db:
                self.memories_db.append(fact)
                if len(self.memories_db) > 40:
                    self.memories_db = self.memories_db[-40:]
                self._save_memories()

    def remove_memory(self, index_1based):
        with self._lock:
            idx = index_1based - 1
            if 0 <= idx < len(self.memories_db):
                removed = self.memories_db.pop(idx)
                self._save_memories()
                return removed
        return None

    def _memory_block(self):
        with self._lock:
            if not self.memories_db:
                return "[PERSISTENT MEMORIES]: None saved yet."
            return "[PERSISTENT MEMORIES]:\n" + "\n".join(f"- {m}" for m in self.memories_db)

    def is_secondary_configured(self):
        try:
            if AUTH_FILE.exists():
                data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
                return bool(data.get("salt") and data.get("hash"))
        except Exception:
            pass
        return False

    def verify_unlock_code(self, code):
        return hmac.compare_digest(code.strip(), UNLOCK_CODE)

    def set_secondary_password(self, password):
        salt = secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
        AUTH_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUTH_FILE.write_text(json.dumps({"salt": salt, "hash": dk}) + "\n", encoding="utf-8")
        os.chmod(AUTH_FILE, 0o600)
        os.chown(AUTH_FILE, 0, 0)
        with self._lock:
            self.unlocked = True
            self.mode_idx = 1
            m = AI_MODES[self.mode_idx]
            self.messages.append({
                "role": "system",
                "time": datetime.now().strftime("%H:%M:%S"),
                "text": f"Secondary password saved (PBKDF2-SHA256). Execution UNLOCKED -> {m['label']}.",
            })

    def verify_secondary_password(self, password):
        try:
            data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
            salt = data["salt"]
            expected = data["hash"]
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
            if hmac.compare_digest(dk, expected):
                with self._lock:
                    self.unlocked = True
                    self.mode_idx = 1
                    m = AI_MODES[self.mode_idx]
                    self.messages.append({
                        "role": "system",
                        "time": datetime.now().strftime("%H:%M:%S"),
                        "text": f"2FA verified. Execution UNLOCKED -> {m['label']}.",
                    })
                return True
        except Exception:
            pass
        return False

    def lock_execution(self):
        with self._lock:
            self.unlocked = False
            self.mode_idx = 0
            self.pending_cmd = None
            self.messages.append({
                "role": "system",
                "time": datetime.now().strftime("%H:%M:%S"),
                "text": "Execution LOCKED -> NOTHING (READ-ONLY).",
            })

    def cycle_mode(self):
        with self._lock:
            if not self.unlocked:
                return False
            self.mode_idx = (self.mode_idx + 1) % len(AI_MODES)
            self.pending_cmd = None
            m = AI_MODES[self.mode_idx]
            self.messages.append({
                "role": "system",
                "time": datetime.now().strftime("%H:%M:%S"),
                "text": f"Execution mode switched -> {m['label']}: {m['desc']}",
            })

    def get_api_key(self):
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if key:
            return key
        try:
            if KEY_FILE.exists():
                return KEY_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        return ""

    def has_key(self):
        return bool(self.get_api_key())

    def clear_chat(self):
        with self._lock:
            self.messages.clear()
            self.history_turns.clear()
            self.pending_cmd = None
            self.messages.append({
                "role": "system",
                "time": datetime.now().strftime("%H:%M:%S"),
                "text": f"Conversation cleared. Active mode: {self.current_mode['label']}.",
            })

    def validate_command(self, cmd):
        mode_id = self.current_mode["id"]
        cmd = cmd.strip()
        if not cmd:
            return False, "Empty command."
        if not self.unlocked or mode_id == "nothing":
            return False, "Blocked: Execution is LOCKED (NOTHING mode). Press [Ctrl+E] to unlock."
        if mode_id == "basic":
            if any(op in cmd for op in (";", "&&", "||", "`", "$(", ">", "<")):
                return False, "Blocked in BASIC mode: shell chaining/redirection not allowed."
            try:
                tokens = shlex.split(cmd)
            except ValueError as e:
                return False, f"Invalid syntax: {e}"
            if not tokens:
                return False, "Empty command."
            prog = os.path.basename(tokens[0])
            if prog not in BASIC_ALLOWED_BINS:
                return False, f"Blocked in BASIC mode: '{prog}' is not in the basic non-root allowlist."
            return True, "Allowed as unprivileged user 'char4life'."
        if mode_id == "most":
            for pat in MOST_BLOCKED_PATTERNS:
                if re.search(pat, cmd, re.IGNORECASE):
                    return False, f"Blocked by MOST mode safety guardrail ({pat})."
            try:
                tokens = shlex.split(cmd)
            except ValueError as e:
                return False, f"Invalid syntax: {e}"
            if not tokens:
                return False, "Empty command."
            prog = os.path.basename(tokens[0])
            if prog not in MOST_ALLOWED_BINS:
                return False, f"Blocked in MOST mode: '{prog}' requires FULL !!! mode."
            return True, "Allowed in MOST (scoped root) mode."
        return True, "FULL !!! mode active - unrestricted root execution upon [Y] approval."

    def approve_pending(self):
        with self._lock:
            cmd = self.pending_cmd
            self.pending_cmd = None
            if not cmd or self.busy:
                return
            self.busy = True
            mode_id = self.current_mode["id"]
            self.messages.append({
                "role": "system",
                "time": datetime.now().strftime("%H:%M:%S"),
                "text": f"Approved ({mode_id.upper()}): executing `{cmd}` ...",
            })
        threading.Thread(target=self._exec_worker, args=(cmd, mode_id), daemon=True).start()

    def reject_pending(self):
        with self._lock:
            if self.pending_cmd:
                cmd = self.pending_cmd
                self.pending_cmd = None
                self.messages.append({
                    "role": "system",
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "text": f"Rejected command: `{cmd}`",
                })

    def _exec_worker(self, cmd, mode_id):
        try:
            run_args = ["su", "-s", "/bin/sh", "char4life", "-c", cmd] if mode_id == "basic" else ["/bin/sh", "-c", cmd]
            res = subprocess.run(run_args, capture_output=True, text=True, timeout=15)
            combined = ((res.stdout or "") + (res.stderr or "")).strip()
            if not combined:
                combined = f"(Command exited with code {res.returncode}, no output)"
            if len(combined) > 1600:
                combined = combined[:1600] + "\n... [output truncated]"
            with self._lock:
                self.messages.append({
                    "role": "exec",
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "text": f"[exit {res.returncode}] $ {cmd}\n{combined}",
                })
                self.history_turns.append({
                    "role": "user",
                    "parts": [{"text": f"[COMMAND OUTPUT for `{cmd}` (exit {res.returncode})]\n{combined}"}],
                })
        except subprocess.TimeoutExpired:
            with self._lock:
                self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Timed out (15s): `{cmd}`"})
        except Exception as e:
            with self._lock:
                self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Exec error: {e}"})
        finally:
            with self._lock:
                self.busy = False

    def build_context_snapshot(self, sys_data, net_data, store):
        ram_g = sys_data.get("ram_used", 0) / 1048576.0
        tot_g = sys_data.get("ram_total", 0) / 1048576.0
        temp = sys_data.get("temp")
        temp_s = f"{temp:.1f}C" if temp is not None else "N/A"
        ports = ", ".join(net_data.get("listening_ports", [])) or "none"
        neigh = ", ".join(f"{lbl or ip}({st})" for ip, st, lbl in net_data.get("neighbors", [])) or "none"
        posture, _ = store.get_posture()
        recent_recs, _, _ = store.get_filtered(min_rank=1, limit=5, offset=0)
        ev_lines = [store.format_line(r) for r in recent_recs] or ["none"]
        return (
            f"[LIVE CRUX//OS TELEMETRY SNAPSHOT]\n"
            f"- Posture: {posture} | Uptime: {sys_data.get('uptime', 'unknown')} | Load: {sys_data.get('load', '')}\n"
            f"- CPU: {sys_data.get('cpu', 0.0):.1f}% | Temp: {temp_s} | RAM: {ram_g:.2f}/{tot_g:.2f} GiB | Disk: {sys_data.get('disk_pct', 0.0):.1f}%\n"
            f"- VS Code: {net_data.get('vscode_procs', 0)} procs ({net_data.get('vscode_ram_mb', 0.0):.1f} MiB) | Dev: {net_data.get('dev_procs', 0)} | Top: {net_data.get('top_proc', 'idle')}\n"
            f"- Net (wlp2s0): Listening=[{ports}] | ESTAB={net_data.get('established_count', 0)} | SSH={net_data.get('ssh_sessions', 0)} | LAN=[{neigh}]\n"
            f"- Services: VM={sys_data.get('vm_health', 'UNKNOWN')} | {sys_data.get('services', {})}\n"
            f"- Recent Events:\n  " + "\n  ".join(ev_lines)
        )

    def _mode_instructions(self):
        m = self.current_mode["id"]
        if m == "nothing":
            return "MODE: NOTHING (READ-ONLY). Do NOT emit [[RUN: ...]] tags. Only provide text answers."
        if m == "basic":
            return "MODE: BASIC (NO ROOT). You may propose ONE safe read-only command using [[RUN: <cmd>]] on its own line (allowed: uptime, uname, df, free, ps, ss, ip, ls, cat, tail, grep, pgrep)."
        if m == "most":
            return "MODE: MOST (SCOPED ROOT). You may propose ONE diagnostic or safe service command using [[RUN: <cmd>]] on its own line. Never propose stopping nftables or deleting files."
        return "MODE: FULL !!! (UNRESTRICTED ROOT). You may propose ONE command for any requested task using [[RUN: <cmd>]] on its own line."

    def send_prompt(self, user_text, context_snapshot=""):
        text = user_text.strip()
        if not text:
            return
        if text.lower() == "/personality":
            found = PERSONALITY_FILE.exists()
            msg = f"Loaded custom personality from {PERSONALITY_FILE}" if found else f"No file at {PERSONALITY_FILE} yet — using built-in personality."
            with self._lock:
                self.messages.append({"role": "system", "time": datetime.now().strftime("%H:%M:%S"), "text": msg})
            return
        if text.lower().startswith("/remember "):
            fact = text[10:].strip()
            if fact:
                self.add_memory(fact)
                with self._lock:
                    self.messages.append({"role": "system", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Memory saved (#{len(self.memories_db)}): {fact}"})
            return
        if text.lower() in ("/memories", "/mem"):
            with self._lock:
                out = "No persistent memories yet." if not self.memories_db else "PERSISTENT MEMORIES:\n" + "\n".join(f"  [{i+1}] {m}" for i, m in enumerate(self.memories_db))
                self.messages.append({"role": "system", "time": datetime.now().strftime("%H:%M:%S"), "text": out})
            return
        if text.lower().startswith("/forget "):
            arg = text[8:].strip()
            removed = self.remove_memory(int(arg)) if arg.isdigit() else None
            with self._lock:
                self.messages.append({"role": "system" if removed else "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Forgot: {removed}" if removed else "Usage: /forget <number>"})
            return
        if text.lower().startswith("/run "):
            raw_cmd = text[5:].strip()
            with self._lock:
                ok, reason = self.validate_command(raw_cmd)
                if ok and self.current_mode["id"] == "full":
                    self.messages.append({"role": "system", "time": datetime.now().strftime("%H:%M:%S"), "text": f"FULL AUTO-EXEC: `{raw_cmd}`"})
                    threading.Thread(target=self._exec_worker, args=(raw_cmd, "full"), daemon=True).start()
                elif ok:
                    self.pending_cmd = raw_cmd
                    self.messages.append({"role": "prompt_exec", "time": datetime.now().strftime("%H:%M:%S"), "text": f"DIRECT CMD: `{raw_cmd}` ({reason})"})
                else:
                    self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"BLOCKED: `{raw_cmd}` -> {reason}"})
            return
        with self._lock:
            if self.busy:
                return
            self.busy = True
            self.pending_cmd = None
            self.messages.append({"role": "user", "time": datetime.now().strftime("%H:%M:%S"), "text": text})
        threading.Thread(target=self._worker, args=(text, context_snapshot), daemon=True).start()

    def _worker(self, user_text, context_snapshot):
        api_key = self.get_api_key()
        if not api_key:
            with self._lock:
                self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": "Missing GEMINI_API_KEY."})
                self.busy = False
            return

        host = "generativelanguage" + ".googleapis.com"
        endpoint = f"https://{host}/v1beta/models/{self.model}:generateContent?key={api_key}"
        enriched_prompt = f"{context_snapshot}\n\n[USER PROMPT]\n{user_text}" if context_snapshot else user_text

        with self._lock:
            contents = list(self.history_turns)
        contents.append({"role": "user", "parts": [{"text": enriched_prompt}]})

        payload = {
            "systemInstruction": {"parts": [{"text": f"{BASE_SYSTEM_PROMPT}\n\n{self._load_personality()}\n\n{self._memory_block()}\n\nMEMORY RULE: If the user asks you to remember something permanently, output [[MEM: <short fact>]] on its own line.\n\n{self._mode_instructions()}"}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 900},
        }
        req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            candidates = body.get("candidates", [])
            reply = "".join(p.get("text", "") for p in candidates[0].get("content", {}).get("parts", [])).strip() if candidates else ""
            if not reply:
                reply = "(No text returned by model.)"

            new_mems = MEM_TAG_RE.findall(reply)
            if new_mems:
                reply = MEM_TAG_RE.sub("", reply).strip()
                for fact in new_mems:
                    self.add_memory(fact)

            proposed_cmd = None
            m = RUN_TAG_RE.search(reply)
            if m:
                proposed_cmd = m.group(1).strip()
                reply = RUN_TAG_RE.sub("", reply).strip()

            with self._lock:
                self.history_turns.append({"role": "user", "parts": [{"text": user_text}]})
                self.history_turns.append({"role": "model", "parts": [{"text": reply}]})
                if reply:
                    self.messages.append({"role": "ai", "time": datetime.now().strftime("%H:%M:%S"), "text": reply})
                for fact in new_mems:
                    self.messages.append({"role": "system", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Saved to long-term memory: {fact}"})
                if proposed_cmd:
                    ok, reason = self.validate_command(proposed_cmd)
                    if ok and self.current_mode["id"] == "full":
                        self.messages.append({"role": "system", "time": datetime.now().strftime("%H:%M:%S"), "text": f"FULL AUTO-EXEC: `{proposed_cmd}`"})
                        threading.Thread(target=self._exec_worker, args=(proposed_cmd, "full"), daemon=True).start()
                    elif ok:
                        self.pending_cmd = proposed_cmd
                        self.messages.append({"role": "prompt_exec", "time": datetime.now().strftime("%H:%M:%S"), "text": f"PROPOSED: `{proposed_cmd}` ({reason})"})
                    else:
                        self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"BLOCKED: `{proposed_cmd}` -> {reason}"})
        except urllib.error.HTTPError as e:
            try:
                err_detail = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:
                err_detail = str(e)
            with self._lock:
                self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Gemini API Error ({e.code}): {err_detail}"})
        except Exception as e:
            with self._lock:
                self.messages.append({"role": "error", "time": datetime.now().strftime("%H:%M:%S"), "text": f"Request failed: {e}"})
        finally:
            with self._lock:
                self.busy = False

    def get_messages(self):
        with self._lock:
            return list(self.messages)
