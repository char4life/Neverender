"""Neverender AI Persona & Execution Tier Helper (wraps ~/Downloads/ai.txt)."""
from pathlib import Path

PERSONA_FILE = Path("/home/char4life/Downloads/ai.txt")

def get_persona():
    if PERSONA_FILE.exists():
        return PERSONA_FILE.read_text(encoding="utf-8", errors="replace").strip()
    return "Default Neverender tactical operator persona."
