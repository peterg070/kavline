"""Internationalization helpers and BiDi wrapping for Kavline."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from kavline.config import ROOT_DIR

SUPPORTED_LANGS: tuple[str, ...] = ("en", "he", "de", "fr", "ar", "es", "pt", "it", "ru")
RTL_LANGS: frozenset[str] = frozenset({"he", "ar"})
RTL_TARGET_CODES: frozenset[str] = frozenset(
    {"he", "ar", "fa", "ur", "ps", "sd", "yi", "ckb", "arc", "dv", "ks", "ug"}
)

LANG_NAMES: dict[str, str] = {
    "en": "English",
    "he": "\u05e2\u05d1\u05e8\u05d9\u05ea (Hebrew)",
    "de": "Deutsch (German)",
    "fr": "Fran\u00e7ais (French)",
    "ar": "\u0627\u0644\u0639\u0631\u0628\u064a\u0629 (Arabic)",
    "es": "Espa\u00f1ol (Spanish)",
    "pt": "Portugu\u00eas (Portuguese)",
    "it": "Italiano (Italian)",
    "ru": "\u0420\u0443\u0441\u0441\u043a\u0438\u0439 (Russian)",
}

LANG_SHORT_NAMES: dict[str, str] = {
    "en": "English",
    "he": "\u05e2\u05d1\u05e8\u05d9\u05ea",
    "de": "Deutsch",
    "fr": "Fran\u00e7ais",
    "ar": "\u0627\u0644\u0639\u0631\u0628\u064a\u0629",
    "es": "Espa\u00f1ol",
    "pt": "Portugu\u00eas",
    "it": "Italiano",
    "ru": "\u0420\u0443\u0441\u0441\u043a\u0438\u0439",
}

_BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"
_BIDI_CONTROLS = ("\u200f", "\u202b", "\u202c", "\u2068", "\u2069")
_HEB_AR = re.compile(r"[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def _load_builtin_locales() -> dict[str, dict[str, Any]]:
    locales: dict[str, dict[str, Any]] = {}
    for code in SUPPORTED_LANGS:
        path = _BUILTIN_DIR / f"{code}.json"
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    locales[code] = data
            except Exception:
                locales[code] = {}
    return locales


LOCALES: dict[str, dict[str, Any]] = _load_builtin_locales()


def translate_key(key: str, lang: str = "en") -> str:
    """Built-in string for an extractor/viewer line, falling back to English."""
    d = LOCALES.get(lang) or LOCALES.get("en", {})
    v = d.get(key)
    if v is None:
        v = LOCALES.get("en", {}).get(key, key)
    return v


def strip_bidi(s: str) -> str:
    for c in _BIDI_CONTROLS:
        s = s.replace(c, "")
    return s


def has_rtl_script(s: str) -> bool:
    return bool(_HEB_AR.search(s))


def bidi_wrap(s: Any) -> Any:
    """RTL wrapping for Hebrew/Arabic strings using RLE...PDF per line.

    Avoids FSI/PDI isolates which render as missing-glyph boxes in Tk on Windows.
    Strings whose first alphabetic character is Latin remain LTR.
    """
    if not isinstance(s, str):
        return s
    out: list[str] = []
    for line in s.split("\n"):
        wrapped = line
        for ch in line:
            if ch.isalpha():
                if _HEB_AR.match(ch):
                    wrapped = "\u202b" + line + "\u202c"
                break
        out.append(wrapped)
    return "\n".join(out)


def _extract_locale_dict(payload: Any) -> dict[str, Any]:
    """Accept either a flat locale dict or a Translate-window export envelope."""
    if not isinstance(payload, dict):
        return {}
    if isinstance(payload.get("strings"), dict) and "code" in payload:
        return payload["strings"]
    return payload


def load_locale(code: str, overrides_dir: os.PathLike[str] | str | None = None) -> dict[str, Any]:
    """Load a locale layered on top of built-in strings (never falling back to
    English for keys already translated in the built-in language)."""
    base = LOCALES.get(code, LOCALES.get("en", {})).copy()
    folder = Path(overrides_dir) if overrides_dir is not None else (ROOT_DIR / "locales")
    override_path = folder / f"{code}.json"
    if override_path.is_file():
        try:
            raw = json.loads(override_path.read_text(encoding="utf-8"))
            base.update(_extract_locale_dict(raw))
        except Exception:
            pass
    return base


def wrap_locale_strings(raw: dict[str, Any], rtl: bool) -> dict[str, Any]:
    if not rtl:
        return raw
    return {
        k: (
            bidi_wrap(v)
            if isinstance(v, str)
            else [bidi_wrap(x) for x in v]
            if isinstance(v, list)
            else v
        )
        for k, v in raw.items()
    }
