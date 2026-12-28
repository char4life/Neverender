#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="/home/char4life/Neverender"
SRC_DIR="/opt/neverender"
STAGE_DIR="/var/tmp/neverender-release-stage"
DIST_DIR="$REPO_DIR/dist"
VERSION="v1.0"

rm -rf "$STAGE_DIR" "$DIST_DIR"
mkdir -p "$STAGE_DIR/app/bin" "$STAGE_DIR/app/core" "$STAGE_DIR/app/data" "$STAGE_DIR/app/plugins" "$STAGE_DIR/app/secrets" "$DIST_DIR"

# 1. Copy core application files (excluding secrets, VMs, and __pycache__)
cp -a "$SRC_DIR/bin/command_center.py" "$STAGE_DIR/app/bin/"
for f in ai_copilot.py alerts.py audit_watch.py events.py __init__.py launcher.py netwatch.py plugin_loader.py ssh_guard.py system.py themes.py; do
    cp -a "$SRC_DIR/core/$f" "$STAGE_DIR/app/core/"
done

# 2. Write cross-platform home & telemetry helper (core/compat.py)
cat <<'PY' > "$STAGE_DIR/app/core/compat.py"
import os
import platform
from pathlib import Path

OS_NAME = platform.system()  # 'Linux', 'Darwin', or 'Windows'

def get_home() -> Path:
    env_home = os.environ.get("NEVERENDER_HOME")
    if env_home:
        return Path(env_home)
    opt_dir = Path("/opt/neverender")
    if OS_NAME == "Linux" and opt_dir.exists() and os.access(opt_dir, os.W_OK):
        return opt_dir
    return Path.home() / ".neverender"

HOME_DIR = get_home()
for sub in ("bin", "core", "data", "plugins", "secrets"):
    (HOME_DIR / sub).mkdir(parents=True, exist_ok=True)
PY

# 3. Patch paths & inject cross-platform shims across staged Python modules
python3 - <<'PY'
import re
from pathlib import Path

stage = Path("/var/tmp/neverender-release-stage/app")

for py_file in list((stage / "bin").glob("*.py")) + list((stage / "core").glob("*.py")):
    if py_file.name == "compat.py":
        continue
    text = py_file.read_text(encoding="utf-8")

    # Replace hardcoded /opt/neverender paths with dynamic HOME_DIR
    if "from core.compat import HOME_DIR" not in text:
        text = "import sys as _sys\nfrom pathlib import Path as _Path\n_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))\nfrom core.compat import HOME_DIR, OS_NAME\n" + text

    text = text.replace('Path("/opt/neverender/command-center")', '(HOME_DIR / "data")')
    text = text.replace('Path("/opt/neverender/data")', '(HOME_DIR / "data")')
    text = text.replace('Path("/opt/neverender/plugins")', '(HOME_DIR / "plugins")')
    text = text.replace('Path("/opt/neverender/data/themes.json")', '(HOME_DIR / "data" / "themes.json")')
    text = text.replace('Path("/opt/neverender/data/ai-memory.json")', '(HOME_DIR / "data" / "ai-memory.json")')
    text = text.replace('Path("/opt/neverender/data/security-events.jsonl")', '(HOME_DIR / "data" / "security-events.jsonl")')
    text = text.replace('Path("/opt/neverender/secrets/.gemini_key")', '(HOME_DIR / "secrets" / ".gemini_key")')
    text = text.replace('Path("/opt/neverender/secrets/.ai_auth.json")', '(HOME_DIR / "secrets" / ".ai_auth.json")')
    text = text.replace('ROOT = "/opt/neverender"', 'ROOT = str(HOME_DIR)')
    text = text.replace('/opt/neverender', '~/.neverender')

    # Sanitize private LAN IPs from public release
    text = re.sub(r'"192\.168\.0\.\d+"\s*:\s*"[^"]+",?\s*', '', text)

    py_file.write_text(text, encoding="utf-8")

# Add psutil fallback to SystemCore for macOS & Windows
sys_file = stage / "core" / "system.py"
sys_text = sys_file.read_text(encoding="utf-8")
fallback_header = '''try:
    import psutil as _psutil
except ImportError:
    _psutil = None
'''
sys_text = fallback_header + sys_text
sys_text = sys_text.replace(
    "    def read_cpu(self):\n",
    "    def read_cpu(self):\n        if OS_NAME != 'Linux' and _psutil:\n            return float(_psutil.cpu_percent(interval=None))\n"
)
sys_file.write_text(sys_text, encoding="utf-8")

# Guard Linux-only /proc & journalctl calls on macOS/Windows
for mod_name, cls_method in [("ssh_guard.py", "    def poll(self):"), ("audit_watch.py", "    def poll(self):"), ("netwatch.py", "    def poll(self):")]:
    p = stage / "core" / mod_name
    t = p.read_text(encoding="utf-8")
    t = t.replace(cls_method, f"{cls_method}\n        if OS_NAME != 'Linux':\n            return []")
    p.write_text(t, encoding="utf-8")
PY

# 4. Create the ONE unified cross-platform installer (install.py) + thin OS wrappers
cat <<'PY' > "$STAGE_DIR/install.py"
#!/usr/bin/env python3
"""Unified Cross-Platform Installer for Neverender (Linux, macOS, Windows)."""

import os
import platform
import shutil
import stat
import subprocess
import sys
from pathlib import Path

OS_NAME = platform.system()
SRC_APP = Path(__file__).resolve().parent / "app"
INSTALL_DIR = Path.home() / ".neverender"

def install_deps():
    pkgs = ["psutil"]
    if OS_NAME == "Windows":
        pkgs.append("windows-curses")
    print(f"[1/3] Installing Python dependencies ({', '.join(pkgs)})...")
    try:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--user", "--quiet", *pkgs],
            check=False,
        )
    except Exception as exc:
        print(f"      Warning: pip install skipped ({exc}). Continuing...")

def copy_files():
    print(f"[2/3] Installing Neverender to {INSTALL_DIR}...")
    for sub in ("bin", "core", "data", "plugins", "secrets"):
        (INSTALL_DIR / sub).mkdir(parents=True, exist_ok=True)

    for folder in ("bin", "core"):
        for item in (SRC_APP / folder).glob("*.py"):
            shutil.copy2(item, INSTALL_DIR / folder / item.name)

def create_launcher():
    print("[3/3] Creating 'neverender' command launcher...")
    entry = INSTALL_DIR / "bin" / "command_center.py"

    if OS_NAME in ("Linux", "Darwin"):
        bin_dir = Path.home() / ".local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        launcher = bin_dir / "neverender"
        launcher.write_text(f'#!/usr/bin/env sh\nexec "{sys.executable}" "{entry}" "$@"\n', encoding="utf-8")
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print(f"\nInstalled! Run: {launcher}")
        if str(bin_dir) not in os.environ.get("PATH", ""):
            print(f"Tip: Add {bin_dir} to your PATH so you can type 'neverender' anywhere.")
    elif OS_NAME == "Windows":
        win_bin = INSTALL_DIR / "bin"
        bat = win_bin / "neverender.bat"
        bat.write_text(f'@echo off\r\n"{sys.executable}" "{entry}" %*\r\n', encoding="utf-8")
        print(f"\nInstalled! Run: {bat}")
        print(f"Tip: Add {win_bin} to your User PATH to run 'neverender' from any terminal.")

def main():
    print(f"=== Neverender Installer ({OS_NAME}) ===")
    if not SRC_APP.exists():
        print("Error: 'app/' folder not found next to install.py.")
        sys.exit(1)
    install_deps()
    copy_files()
    create_launcher()

if __name__ == "__main__":
    main()
PY
chmod 755 "$STAGE_DIR/install.py"

# 5. Build the 3 OS-specific release ZIP archives (each with the single install.py)
for TARGET in linux-x64 macos-universal windows-x64; do
    ZIP_PATH="$DIST_DIR/Neverender-${VERSION}-${TARGET}.zip"
    (cd "$STAGE_DIR" && zip -rq "$ZIP_PATH" install.py app/)
    echo "Created: $ZIP_PATH"
done

rm -rf "$STAGE_DIR"
ls -lh "$DIST_DIR"
