# Neverender

**Cross-platform tactical terminal Command Center, security monitor, and AI co-pilot for Linux, macOS, and Windows.**

Neverender gives you a full-screen, keyboard-driven curses HUD for live system telemetry, network/SSH intrusion monitoring, plugin automation, theme switching, and an integrated AI operator co-pilot with safety execution tiers.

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
- **Dynamic Themes:** Multiple high-contrast terminal color schemes (`CYBER-CYAN`, `GENTOO-VIOLET`, and more) saved per device.

---

## Quick Install (Linux, macOS, Windows)

1. Go to the [**Releases**](https://github.com) page and download the archive for your OS:
   - **Linux:** `Neverender-v1.0-linux-x64.zip`
   - **macOS:** `Neverender-v1.0-macos-universal.zip`
   - **Windows:** `Neverender-v1.0-windows-x64.zip`
2. Extract the `.zip` archive and open a terminal inside the extracted folder.
3. Run the unified cross-platform installer:
   ```bash
   python3 install.py
   ```
   *(On Windows, use `py install.py` if `python3` is not mapped.)*
4. Launch Neverender:
   ```bash
   neverender
   ```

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

---

## Requirements

- **Python 3.10+**
- **`psutil`** (installed automatically by `install.py`)
- **`windows-curses`** on Windows (installed automatically by `install.py`)
