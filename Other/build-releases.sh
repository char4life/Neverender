#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="/home/char4life/Neverender"
SRC_DIR="/opt/neverender"
STAGE_DIR="/var/tmp/neverender-release-stage"
DIST_DIR="$REPO_DIR/dist"
VERSION="v1.2.0"

rm -rf "$STAGE_DIR" "$DIST_DIR"
mkdir -p "$STAGE_DIR/app/bin" "$STAGE_DIR/app/core" "$STAGE_DIR/app/data" "$STAGE_DIR/app/plugins" "$STAGE_DIR/app/secrets" "$DIST_DIR"

# 1. Copy core application files
cp -a "$SRC_DIR/bin/command_center.py" "$STAGE_DIR/app/bin/"
for f in ai_copilot.py alerts.py audit_watch.py events.py __init__.py launcher.py netwatch.py plugin_loader.py ssh_guard.py system.py themes.py tabs_v11.py; do
    cp -a "$SRC_DIR/core/$f" "$STAGE_DIR/app/core/"
done
cp -a "$REPO_DIR/Other/system_cross.py" "$STAGE_DIR/app/core/system.py"
cp -a "$REPO_DIR/Other/launcher_cross.py" "$STAGE_DIR/app/core/launcher.py"
cp -a "$REPO_DIR/Other/default_plugins/"*.py "$STAGE_DIR/app/plugins/" 2>/dev/null || true

# 2. Cross-platform home & OS helper
cat <<'PY' > "$STAGE_DIR/app/core/compat.py"
import os
import platform
from pathlib import Path

OS_NAME = platform.system()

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

# 3. Patch paths & inject cross-platform shims
python3 - <<'PY'
import re
from pathlib import Path

stage = Path("/var/tmp/neverender-release-stage/app")

for py_file in list((stage / "bin").glob("*.py")) + list((stage / "core").glob("*.py")):
    if py_file.name in ("compat.py", "system.py", "launcher.py"):
        continue
    text = py_file.read_text(encoding="utf-8")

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
    text = re.sub(r'"192\.168\.0\.\d+"\s*:\s*"[^"]+",?\s*', '', text)

    py_file.write_text(text, encoding="utf-8")

sys_file = stage / "core" / "system.py"
sys_text = sys_file.read_text(encoding="utf-8")
sys_text = "try:\n    import psutil as _psutil\nexcept ImportError:\n    _psutil = None\n" + sys_text
sys_text = sys_text.replace(
    "    def read_cpu(self):\n",
    "    def read_cpu(self):\n        if OS_NAME != 'Linux' and _psutil:\n            return float(_psutil.cpu_percent(interval=None))\n"
)
sys_file.write_text(sys_text, encoding="utf-8")

for mod_name in ("ssh_guard.py", "audit_watch.py"):
    p = stage / "core" / mod_name
    t = p.read_text(encoding="utf-8")
    t = t.replace("    def poll(self):", "    def poll(self):\n        if OS_NAME != 'Linux':\n            return []")
    p.write_text(t, encoding="utf-8")

nw_file = stage / "core" / "netwatch.py"
nw_helper = Path("/home/char4life/Neverender/Other/netwatch_cross.py").read_text(encoding="utf-8")
nw_text = nw_file.read_text(encoding="utf-8") + "\n\n" + nw_helper
nw_text = nw_text.replace("    def poll(self):", "    def poll(self):\n        if OS_NAME != 'Linux':\n            return _cross_platform_poll(self)", 1)
nw_file.write_text(nw_text, encoding="utf-8")
PY

# 4. Full-Stack Python Installer (creates isolated venv, installs all packages, wires PATH)
cat <<'PY' > "$STAGE_DIR/install.py"
#!/usr/bin/env python3
"""All-In-One Installer for Neverender (Linux, macOS, Windows)."""

import os
import platform
import shutil
import stat
import subprocess
import sys
import venv
from pathlib import Path

OS_NAME = platform.system()
SRC_APP = Path(__file__).resolve().parent / "app"
INSTALL_DIR = Path.home() / ".neverender"
VENV_DIR = INSTALL_DIR / "venv"

def setup_venv_and_deps():
    print("[1/4] Setting up isolated Python environment & dependencies...")
    venv.create(VENV_DIR, with_pip=True)
    if OS_NAME == "Windows":
        py_bin = VENV_DIR / "Scripts" / "python.exe"
    else:
        py_bin = VENV_DIR / "bin" / "python"

    pkgs = ["psutil"]
    if OS_NAME == "Windows":
        pkgs.append("windows-curses")

    subprocess.run([str(py_bin), "-m", "pip", "install", "--upgrade", "pip", "--quiet"], check=False)
    subprocess.run([str(py_bin), "-m", "pip", "install", "--quiet", *pkgs], check=True)
    return py_bin

def copy_files():
    print(f"[2/4] Installing Neverender files into {INSTALL_DIR}...")
    for sub in ("bin", "core", "data", "plugins", "secrets"):
        (INSTALL_DIR / sub).mkdir(parents=True, exist_ok=True)
    for folder in ("bin", "core"):
        for item in (SRC_APP / folder).glob("*.py"):
            shutil.copy2(item, INSTALL_DIR / folder / item.name)

def configure_path_and_launchers(py_bin: Path):
    print("[3/4] Creating global 'neverender' command & configuring PATH...")
    entry = INSTALL_DIR / "bin" / "command_center.py"

    if OS_NAME in ("Linux", "Darwin"):
        bin_dir = Path.home() / ".local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        launcher = bin_dir / "neverender"
        launcher.write_text(f'#!/usr/bin/env sh\nexec "{py_bin}" "{entry}" "$@"\n', encoding="utf-8")
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        export_line = 'export PATH="$HOME/.local/bin:$PATH"'
        for rc_name in (".zshrc", ".bashrc", ".profile"):
            rc_file = Path.home() / rc_name
            if rc_file.exists() or rc_name in (".zshrc", ".bashrc"):
                content = rc_file.read_text(encoding="utf-8") if rc_file.exists() else ""
                if ".local/bin" not in content:
                    rc_file.write_text(content.rstrip() + f"\n{export_line}\n", encoding="utf-8")

    elif OS_NAME == "Windows":
        win_bin = INSTALL_DIR / "bin"
        bat = win_bin / "neverender.bat"
        bat.write_text(f'@echo off\r\n"{py_bin}" "{entry}" %*\r\n', encoding="utf-8")

        ps_cmd = (
            f'$p = [Environment]::GetEnvironmentVariable("Path", "User"); '
            f'if ($p -notlike "*{win_bin}*") {{ '
            f'[Environment]::SetEnvironmentVariable("Path", "$p;{win_bin}", "User") }}'
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=False)

def main():
    print(f"=== Neverender All-In-One Installer ({OS_NAME}) ===")
    if not SRC_APP.exists():
        print("Error: 'app/' directory missing next to install.py.")
        sys.exit(1)
    py_bin = setup_venv_and_deps()
    copy_files()
    configure_path_and_launchers(py_bin)
    print("\n[4/4] Complete! Open a new terminal and run: neverender")

if __name__ == "__main__":
    main()
PY
chmod 755 "$STAGE_DIR/install.py"

# 5. One-click OS bootstrappers (installs Python automatically if missing)
cat <<'SH' > "$STAGE_DIR/install.sh"
#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 not found. Installing automatically..."
    if command -v brew >/dev/null 2>&1; then
        brew install python
    elif command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y python3 python3-pip
    elif command -v pacman >/dev/null 2>&1; then
        sudo pacman -Sy --noconfirm python python-pip
    else
        echo "Please install Python 3.10+ and re-run ./install.sh"
        exit 1
    fi
fi

python3 install.py
SH
chmod 755 "$STAGE_DIR/install.sh"
cp -a "$STAGE_DIR/install.sh" "$STAGE_DIR/install.command"

cat <<'BAT' > "$STAGE_DIR/install.bat"
@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -3 install.py & goto :done)
where python >nul 2>nul && (python install.py & goto :done)

echo Python 3 not found. Installing automatically via winget...
winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
"%LocalAppData%\Programs\Python\Python312\python.exe" install.py

:done
pause
BAT

# 6. Build the 3 OS-specific release ZIP archives
(cd "$STAGE_DIR" && zip -rq "$DIST_DIR/Neverender-${VERSION}-linux-x64.zip" install.py install.sh app/)
(cd "$STAGE_DIR" && zip -rq "$DIST_DIR/Neverender-${VERSION}-macos-universal.zip" install.py install.sh install.command app/)
(cd "$STAGE_DIR" && zip -rq "$DIST_DIR/Neverender-${VERSION}-windows-x64.zip" install.py install.bat app/)

rm -rf "$STAGE_DIR"
ls -lh "$DIST_DIR"
