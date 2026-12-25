"""Safe filesystem helpers: atomic writes/copies, backups, and symlink checks."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time

logger = logging.getLogger("kavline")

_BACKED_UP: set[str] = set()
_UNDO_DIR: str | None = None


def undo_backup_dir() -> str:
    global _UNDO_DIR
    if _UNDO_DIR is None or not os.path.isdir(_UNDO_DIR):
        _UNDO_DIR = tempfile.mkdtemp(prefix="kavline_undo_")
    return _UNDO_DIR


def cleanup_undo_dir() -> None:
    global _UNDO_DIR
    if _UNDO_DIR:
        try:
            shutil.rmtree(_UNDO_DIR, ignore_errors=True)
        except Exception:
            pass
        _UNDO_DIR = None


def backup_for_undo(path: str) -> str:
    """Create a unique backup copy per undo entry."""
    try:
        bak = os.path.join(undo_backup_dir(), os.path.basename(path) + f".bak.{time.time_ns()}")
        shutil.copy2(path, bak)
        logger.info("undo backup created: %s", bak)
        return bak
    except Exception:
        logger.exception("undo backup failed for %s", path)
        return ""


def backup_file(path: str) -> str:
    """Copy path to path.bak once per file per run.

    Refuses to write through a symlink backup target. Returns backup path or ''.
    """
    try:
        bak = path + ".bak"
        if os.path.islink(bak):
            logger.error("backup refused (target is symlink): %s", bak)
            return ""
        if path in _BACKED_UP and os.path.exists(bak):
            logger.info("backup kept (already backed up this run): %s", bak)
            return bak
        shutil.copy2(path, bak)
        _BACKED_UP.add(path)
        logger.info("backup created: %s", bak)
        return bak
    except Exception:
        logger.exception("backup failed for %s", path)
        return ""


def atomic_write(path: str, data: bytes | str, encoding: str = "utf-8") -> None:
    """Write data to path atomically via a temp file in the same folder + os.replace."""
    payload = data.encode(encoding) if isinstance(data, str) else data
    folder = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".kavline-", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        try:
            if os.path.exists(path):
                shutil.copymode(path, tmp)
        except Exception:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            try:
                os.chmod(tmp, 0o600)
            except Exception:
                pass
            os.unlink(tmp)
        except Exception:
            pass
        raise


def atomic_copy_file(src: str, dst: str, chunk: int = 1024 * 1024) -> None:
    """Copy src to dst atomically via a temp file in dst's folder + os.replace."""
    folder = os.path.dirname(os.path.abspath(dst)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".kavline-copy-", dir=folder)
    try:
        with open(src, "rb") as rf, os.fdopen(fd, "wb") as wf:
            while True:
                buf = rf.read(chunk)
                if not buf:
                    break
                wf.write(buf)
            wf.flush()
            os.fsync(wf.fileno())
        try:
            shutil.copymode(src, tmp)
        except Exception:
            pass
        try:
            shutil.copystat(src, tmp)
        except Exception:
            pass
        os.replace(tmp, dst)
    except Exception:
        try:
            try:
                os.chmod(tmp, 0o600)
            except Exception:
                pass
            os.unlink(tmp)
        except Exception:
            pass
        raise


def same_file_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except Exception:
        return False


def path_below_has_symlink(base: str, rel: str) -> bool:
    """True if rel itself or any directory under base leading to it is a symlink."""
    cur = base
    for part in rel.split(os.sep):
        if not part or part in (".", ".."):
            continue
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return True
    return False


def folders_overlap(a: str, b: str) -> bool:
    """True if the two folders are the same or one contains the other."""
    try:
        ra = os.path.normcase(os.path.realpath(a))
        rb = os.path.normcase(os.path.realpath(b))
        return ra == rb or os.path.commonpath([ra, rb]) in (ra, rb)
    except Exception:
        return False
