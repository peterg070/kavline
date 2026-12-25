"""Encoding detection, binary sniffing, and line-ending preservation."""

from __future__ import annotations

import codecs
import os
import re

from kavline.config import MAX_FILE_SIZE, MAX_PREVIEW_LINES

_BINARY_MAGIC = (
    b"PK\x03\x04",
    b"\x1f\x8b",
    b"\x7fELF",
    b"SQLite format 3\x00",
    b"7z\xbc\xaf\x27\x1c",
    b"\xd0\xcf\x11\xe0",
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"%PDF-",
)

_LINE_SPLIT_RE = re.compile(rb"[^\r\n]*(?:\r\n|\r(?!\n)|\n)?")


def detect_encoding(path: str) -> str:
    """Detect text encoding (utf-8-sig, utf-16, utf-8, cp1255, or cp1252)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except Exception:
        return "utf-8"
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return "utf-16"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(data, final=True)
        return "utf-8"
    except UnicodeDecodeError:
        pass
    hb = sum(1 for b in data if 0xE0 <= b <= 0xFA)
    if hb < 2:
        return "cp1252"
    for tok in re.findall(rb"[A-Za-z\x80-\xff]+", data):
        if len(tok) >= 2 and all(0xE0 <= b <= 0xFA for b in tok):
            return "cp1255"
    run = max_run = 0
    for b in data:
        run = run + 1 if 0xE0 <= b <= 0xFA else 0
        max_run = max(max_run, run)
    if max_run >= 3 or hb > len(data) * 0.4:
        return "cp1255"
    return "cp1252"


def detect_newline(path: str) -> str:
    """Detect dominant line ending on decoded text (works for UTF-16)."""
    try:
        enc = detect_encoding(path)
        with open(path, "rb") as f:
            raw = f.read(65536)
        try:
            text = raw.decode(enc)
        except Exception:
            text = raw.decode(enc, errors="replace")
    except Exception:
        return "\n"
    if "\r\n" in text:
        return "\r\n"
    if "\r" in text:
        return "\r"
    return "\n"


def file_ends_with_newline(path: str, encoding: str) -> bool:
    """Check whether a file ends with LF or CR on decoded text (UTF-16 aligned)."""
    try:
        size = os.path.getsize(path)
        if size == 0:
            return False
        with open(path, "rb") as f:
            n = min(size, 16)
            f.seek(size - n)
            raw = f.read()
        if encoding == "utf-16":
            with open(path, "rb") as f:
                bom = f.read(2)
            codec = "utf-16-be" if bom == b"\xfe\xff" else "utf-16-le"
            if (size - n) % 2:
                raw = raw[1:]
            text = raw.decode(codec, errors="replace")
        else:
            text = raw.decode(encoding, errors="replace")
        return text.endswith(("\n", "\r"))
    except Exception:
        return False


def looks_binary(path: str) -> bool:
    """Detect a binary file by content, regardless of extension."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except Exception:
        return False
    if not head:
        return False
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    if head.startswith(_BINARY_MAGIC):
        return True
    if b"\x00" in head:
        try:
            return detect_encoding(path) != "utf-16"
        except Exception:
            return True
    ctrl = sum(1 for b in head if b < 32 and b not in (9, 10, 12, 13, 27))
    return ctrl / len(head) > 0.10


def has_mixed_newlines(path: str, encoding: str) -> bool:
    """True if the file mixes CRLF / LF / CR within the first 1 MiB."""
    try:
        with open(path, "rb") as f:
            raw = f.read(1 << 20)
        text = raw.decode(encoding, errors="replace")
    except Exception:
        return False
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    return sum(1 for n in (crlf, lf, cr) if n > 0) > 1


def utf16_bom_for(path: str) -> tuple[bytes, str]:
    """Return (bom_bytes, codec) matching an existing UTF-16 file's byte order."""
    try:
        with open(path, "rb") as f:
            bom = f.read(2)
        if bom == b"\xfe\xff":
            return bom, "utf-16-be"
    except Exception:
        pass
    return b"\xff\xfe", "utf-16-le"


def encode_text(text: str, encoding: str, path: str | None = None) -> bytes:
    """Encode text while preserving UTF-16 BE/LE BOM of an existing file."""
    if encoding == "utf-16" and path:
        bom, codec = utf16_bom_for(path)
        return bom + text.encode(codec)
    return text.encode(encoding)


def encode_lines(
    lines: list[str],
    encoding: str,
    newline: str,
    ends_with_newline: bool,
    path: str | None = None,
) -> bytes:
    text = "\n".join(lines)
    if ends_with_newline:
        text += "\n"
    if newline != "\n":
        text = text.replace("\n", newline)
    return encode_text(text, encoding, path)


def encode_lines_keep_endings(
    lines: list[str],
    encoding: str,
    newline: str,
    ends_with_newline: bool,
    endings: list[str] | None,
    path: str | None = None,
) -> bytes:
    """Use per-line endings when aligned with lines; else fall back to uniform newline."""
    if endings is not None and len(endings) == len(lines):
        return encode_text("".join(line + end for line, end in zip(lines, endings)), encoding, path)
    return encode_lines(lines, encoding, newline, ends_with_newline, path)


def split_bytes_lines(chunk: bytes) -> list[bytes]:
    """Split a binary chunk on CRLF, lone CR (old Mac), or LF."""
    if not chunk:
        return []
    parts = [m.group(0) for m in _LINE_SPLIT_RE.finditer(chunk)]
    if parts and parts[-1] == b"":
        parts.pop()
    return parts


def line_endings_for(path: str, encoding: str) -> list[str] | None:
    """Return per-line endings (up to MAX_PREVIEW_LINES), or None for UTF-16/oversized files."""
    if encoding == "utf-16":
        return None
    try:
        if os.path.getsize(path) > MAX_FILE_SIZE:
            return None
    except Exception:
        return None
    endings: list[str] = []
    try:
        with open(path, "rb") as f:
            for raw in f:
                for piece in split_bytes_lines(raw):
                    if len(endings) >= MAX_PREVIEW_LINES:
                        break
                    if piece.endswith(b"\r\n"):
                        endings.append("\r\n")
                    elif piece.endswith(b"\n"):
                        endings.append("\n")
                    elif piece.endswith(b"\r"):
                        endings.append("\r")
                    else:
                        endings.append("")
                if len(endings) >= MAX_PREVIEW_LINES:
                    break
    except Exception:
        return None
    return endings


# --- Phase 5: single-pass document metadata ---
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoadedDocument:
    path: str
    size: int
    encoding: str
    newline: str
    ends_with_newline: bool
    is_binary: bool
    has_mixed_newlines: bool


def load_document_metadata(path: str) -> LoadedDocument:
    p = Path(path)
    size = p.stat().st_size if p.exists() else 0
    is_binary = looks_binary(path)
    encoding = detect_encoding(path)
    newline = detect_newline(path)
    ends_with_newline = file_ends_with_newline(path, encoding)
    mixed = has_mixed_newlines(path, encoding)
    return LoadedDocument(
        path=path,
        size=size,
        encoding=encoding,
        newline=newline,
        ends_with_newline=ends_with_newline,
        is_binary=is_binary,
        has_mixed_newlines=mixed,
    )
