"""Persistent user settings (JSON stored in per-user app data dir)."""

from __future__ import annotations

import json
import logging
from typing import Any

from kavline.config import settings_path
from kavline.core.fs import atomic_write

logger = logging.getLogger("kavline")


def load_settings(path: str | None = None) -> dict[str, Any]:
    sp = path if path is not None else settings_path()
    if not sp:
        return {}
    try:
        with open(sp, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data: dict[str, Any], path: str | None = None) -> None:
    sp = path if path is not None else settings_path()
    if not sp:
        return
    try:
        atomic_write(sp, json.dumps(data, ensure_ascii=False, indent=1))
    except Exception:
        logger.exception("save_settings failed")
