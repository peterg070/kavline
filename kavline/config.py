"""Application constants, paths, and opt-in logging setup."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

APP_NAME = "Kavline"
VERSION = "1.0"

ROOT_DIR = Path(__file__).resolve().parent.parent

MAX_CHARS_PER_LINE = 65536
MAX_PREVIEW_LINES = 20000
MAX_FILE_SIZE = 100 * 1024 * 1024
MAX_FOLDER_FILES = 100000
MAX_HASH_SIZE = 50 * 1024 * 1024
MAX_HEX_BYTES = 65536
MAX_HTML_EXPORT_ROWS = 5000

BINARY_EXTS: frozenset[str] = frozenset(
    {".exe", ".dll", ".bin", ".dat", ".obj", ".o", ".a", ".lib", ".so", ".dylib", ".class"}
)
IMAGE_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tiff", ".tif"}
)
AUDIO_EXTS: frozenset[str] = frozenset({".mp3"})
NON_TEXT_EXTS: frozenset[str] = (
    AUDIO_EXTS
    | IMAGE_EXTS
    | BINARY_EXTS
    | {
        ".docx", ".odt", ".xlsx", ".xls", ".pdf", ".doc",
        ".pptx", ".ppt", ".odp", ".ods", ".xlsm", ".docm",
        ".zip", ".7z", ".rar", ".gz", ".bz2", ".xz", ".tar", ".tgz", ".zst", ".jar", ".war", ".apk", ".cab", ".dmg", ".iso",
        ".sqlite", ".sqlite3", ".db", ".mdb", ".accdb",
        ".wav", ".flac", ".ogg", ".m4a", ".mp4", ".mkv", ".avi", ".mov",
        ".pyc", ".pyd", ".ttf", ".otf", ".woff", ".woff2", ".psd",
    }
)

IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".svn", ".hg", "__pycache__", "node_modules", ".idea", ".vscode"}
)

FILETYPES: list[tuple[str, str]] = [
    (
        "All supported",
        "*.txt *.md *.csv *.tsv *.json *.xml *.html *.py *.js *.docx *.odt *.xlsx *.pdf "
        "*.mp3 *.png *.jpg *.jpeg *.gif *.bmp *.webp *.exe *.dll *.bin *.*",
    ),
    ("Word", "*.docx"),
    ("Excel", "*.xlsx"),
    ("PDF", "*.pdf"),
    ("Text", "*.txt *.md *.csv"),
    ("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"),
    ("All files", "*.*"),
]


def app_data_dir() -> str | None:
    """Return a writable per-user directory for Kavline settings and logs."""
    for cand in (os.environ.get("LOCALAPPDATA"), os.path.expanduser("~/.config")):
        if cand:
            try:
                d = os.path.join(cand, APP_NAME)
                os.makedirs(d, exist_ok=True)
                return d
            except Exception:
                continue
    try:
        d = os.path.join(tempfile.gettempdir(), APP_NAME)
        os.makedirs(d, exist_ok=True)
        return d
    except Exception:
        return None


def settings_path() -> str | None:
    d = app_data_dir()
    return os.path.join(d, "kavline_settings.json") if d else None


def log_path() -> str | None:
    d = app_data_dir()
    return os.path.join(d, "kavline.log") if d else None


def configure_logging() -> logging.Logger:
    """Initialize file logging (called from main(), never on module import)."""
    lp = log_path()
    try:
        if lp:
            logging.basicConfig(
                filename=lp,
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(message)s",
                encoding="utf-8",
            )
        else:
            logging.basicConfig(level=logging.INFO)
    except Exception:
        logging.basicConfig(level=logging.INFO)
    return logging.getLogger("kavline")
