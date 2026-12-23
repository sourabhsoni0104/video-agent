"""Keys and model names, read from the environment or a local .env file."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = Path(os.getenv("VIDEO_AGENT_LIBRARY", ROOT / "library"))


def load_env(path: Path = ROOT / ".env") -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, found, value = line.strip().partition("=")
        name = name.strip()
        if found and name and not name.startswith("#"):
            os.environ.setdefault(name, value.strip().strip("\"'"))


def key(name: str) -> str:
    return os.getenv(f"{name.upper()}_API_KEY", "").strip()


def model(name: str, default: str) -> str:
    return os.getenv(name, "").strip() or default


def speech_engine(language: str) -> str:
    """Sarvam for mixed Hindi and English when there is a key, otherwise Mistral, then Groq."""
    order = ("sarvam", "mistral", "groq") if language == "hinglish" else ("mistral", "groq", "sarvam")
    return next((name for name in order if key(name)), "")


def writing_engine() -> str:
    return next((name for name in ("mistral", "groq") if key(name)), "")
