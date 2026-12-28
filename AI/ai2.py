"""Neverender AI Persistent Memory Helper (wraps ai-memory.json)."""
from pathlib import Path
import json

MEMORY_FILE = Path("/opt/neverender/data/ai-memory.json")

def load_memories():
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    return []
