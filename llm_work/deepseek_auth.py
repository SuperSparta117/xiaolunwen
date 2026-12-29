"""Resolve the DeepSeek API key without committing it to the repository."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = PROJECT_ROOT / ".secrets" / "deepseek_api_key.txt"


def get_deepseek_api_key() -> str:
    value = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if value:
        return value
    if KEY_FILE.exists():
        value = KEY_FILE.read_text(encoding="utf-8").strip()
        if value:
            return value
    raise RuntimeError(
        "DEEPSEEK_API_KEY is not set and .secrets/deepseek_api_key.txt is missing/empty"
    )
