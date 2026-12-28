# Neverender

**Cross-platform tactical terminal Command Center, security monitor, and AI co-pilot for Linux, macOS, and Windows.**

Neverender gives you a full-screen, keyboard-driven curses HUD for live system telemetry, network/SSH intrusion monitoring, plugin automation, theme switching, and an integrated AI operator co-pilot with safety execution tiers.

---

## One-Click Full Installation (No Manual Setup Required)

The installer automatically provisions Python (if missing), sets up an isolated virtual environment, installs all dependencies (`psutil`, `windows-curses`), configures your system `PATH`, and registers the global `neverender` command.

1. Download the release `.zip` for your OS from the [**Releases**](https://github.com) page:
   - **Windows:** `Neverender-v1.0.1-windows-x64.zip` -> Extract and double-click **`install.bat`**
   - **macOS:** `Neverender-v1.0.1-macos-universal.zip` -> Extract and double-click **`install.command`** (or run `./install.sh`)
   - **Linux:** `Neverender-v1.0.1-linux-x64.zip` -> Extract and run **`./install.sh`**
2. Open a new terminal window and launch Neverender:
   ```bash
   neverender
   ```

---

## Features

- **Unified Tactical HUD (`command_center.py`):** Real-time CPU, memory, disk, network, and posture telemetry in a responsive terminal interface.
- **Security & Telemetry Engine (`core/`):**
  - **NetWatch:** Live interface, neighbor, and socket monitoring.
  - **SSHGuard:** Brute-force and root login detection with trusted-IP filtering.
  - **AuditWatch:** Real-time audit log inspection and alerting.
  - **EventStore & AlertRouter:** Persistent JSONL event logging with cooldown deduplication and posture scoring.
- **Built-In AI Co-Pilot (`AI/`):** Interactive assistant with persistent local memory (`ai-memory.json`) and configurable execution safety modes.
- **Plugin System (`plugins/`):** Drop-in Python modules loaded and polled dynamically at runtime.
- **Dynamic Themes:** High-contrast terminal color schemes saved per device.

---

## Repository Structure

```text
Neverender/
├── Boot/          # Command Center TUI, telemetry bindings, alert & plugin wiring
├── Functions/     # App launcher, theme manager, and VM/utility helpers
├── AI/            # AI co-pilot engine, persistent memory, and persona loaders
├── Other/         # Cross-platform release packager & OS utility scripts
└── README.md
```
