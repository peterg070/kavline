# Kavline v1.0 - See Every Line
# 100% Offline. Kavline's own design - not a clone of any other tool.
# Python 3.10+ | Tkinter only (+ Pillow if available, for images)
import os, sys, difflib, json, hashlib, html, re, struct, zipfile, codecs, logging, shutil, time, tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from datetime import datetime, timedelta
import xml.etree.ElementTree as ET
try:
    from PIL import Image as PILImage
    from PIL import ImageTk as PILImageTk
except Exception:
    PILImage = None; PILImageTk = None
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
def _dir_is_writable(d):
    try:
        os.makedirs(d, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".kavline-probe-", dir=d)
        os.close(fd)
        os.unlink(probe)
        return True
    except Exception:
        return False

def _app_data_dir():
    """Writable dir for settings/log: explicit portable mode first (if enabled
    and writable), then per-user LOCALAPPDATA/~/.config, fallback to TEMP."""
    portable_flag = ("--portable" in sys.argv) or os.path.exists(os.path.join(SCRIPT_DIR, "kavline.portable"))
    if portable_flag:
        portable_dir = os.path.join(SCRIPT_DIR, "data")
        if _dir_is_writable(portable_dir):
            return portable_dir
    for cand in [os.environ.get("LOCALAPPDATA"), os.path.expanduser("~/.config")]:
        if cand:
            d = os.path.join(cand, "Kavline")
            if _dir_is_writable(d):
                return d
    try:
        d = os.path.join(tempfile.gettempdir(), "Kavline")
        if _dir_is_writable(d):
            return d
    except Exception:
        pass
    return None
_APP_DATA = _app_data_dir()
SETTINGS_PATH = os.path.join(_APP_DATA, "kavline_settings.json") if _APP_DATA else None
LOG_PATH = os.path.join(_APP_DATA, "kavline.log") if _APP_DATA else None
try:
    if LOG_PATH: logging.basicConfig(filename=LOG_PATH, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    else: logging.basicConfig(level=logging.INFO)
except Exception:
    logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("kavline")
_BACKED_UP=set()
_UNDO_DIR=None
def _undo_backup_dir():
    global _UNDO_DIR
    if _UNDO_DIR is None or not os.path.isdir(_UNDO_DIR):
        _UNDO_DIR=tempfile.mkdtemp(prefix="kavline_undo_")
    return _UNDO_DIR
def _backup_for_undo(path):
    """Unique backup per undo entry: the one-time .bak is shared by every undo
    entry, so the first undo restored the OLDEST version, not the previous one."""
    try:
        bak=os.path.join(_undo_backup_dir(), os.path.basename(path) + f".bak.{time.time_ns()}")
        shutil.copy2(path, bak); logger.info("undo backup created: %s", bak); return bak
    except Exception:
        logger.exception("undo backup failed for %s", path); return ""
def backup_file(path):
    """Copy path to path.bak before overwriting it - once per file per run, so
    a second save does not overwrite the original backup with the edited file.
    Refuses to write through a symlink backup target. Returns the backup path or ''."""
    try:
        bak = path + ".bak"
        if os.path.islink(bak):
            logger.error("backup refused (target is symlink): %s", bak); return ""
        if path in _BACKED_UP and os.path.exists(bak):
            logger.info("backup kept (already backed up this run): %s", bak); return bak
        shutil.copy2(path, bak); _BACKED_UP.add(path); logger.info("backup created: %s", bak); return bak
    except Exception:
        logger.exception("backup failed for %s", path); return ""
def _replace_with_retry(tmp, dst, retries=3, delay=0.05):
    last_exc = None
    for attempt in range(retries):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(delay * (attempt + 1))
    raise last_exc
def _atomic_copy_file(src, dst, chunk=1024*1024):
    """Copy src to dst atomically via a temp file in dst's folder + os.replace.
    Prevents truncated destination files if copying fails mid-way."""
    folder = os.path.dirname(os.path.abspath(dst)) or "."
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".kavline-copy-", dir=folder)
        with open(src, "rb") as rf, os.fdopen(fd, "wb") as wf:
            while True:
                buf = rf.read(chunk)
                if not buf: break
                wf.write(buf)
            wf.flush(); os.fsync(wf.fileno())
        try: shutil.copymode(src, tmp)
        except Exception: pass
        try: shutil.copystat(src, tmp)
        except Exception: pass
        _replace_with_retry(tmp, dst)
        tmp = None
    except Exception:
        if tmp and os.path.exists(tmp):
            try:
                try: os.chmod(tmp, 0o600)
                except Exception: pass
                os.unlink(tmp)
            except Exception: pass
        raise
def _same_file_path(a, b):
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except Exception:
        return False
def merge_resolution_summary(text):
    content = text or ""
    unresolved = sum(1 for line in content.splitlines() if line.startswith("<<<<<<<"))
    return {
        "unresolved_conflicts": unresolved,
        "resolved": unresolved == 0,
    }

SECONDARY_TOOLS = ("Media", "Hex", "Images", "Registry", "Song Info", "Windows Settings")

def is_secondary_tool(name):
    return (name or "").strip().lower() in {t.lower() for t in SECONDARY_TOOLS}

def parse_cli_args(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parsed = {
        "mode": "compare",
        "paths": [],
        "output": None,
        "wait": False,
    }
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--merge", "-m"):
            parsed["mode"] = "merge"
        elif tok in ("--wait", "-w"):
            parsed["wait"] = True
        elif tok in ("--out", "-o") and i + 1 < len(args):
            i += 1
            parsed["output"] = args[i]
        elif tok.startswith("--out="):
            parsed["output"] = tok.split("=", 1)[1]
        elif not tok.startswith("-"):
            parsed["paths"].append(tok)
        i += 1
    return parsed

def format_status_pill(left_enc=None, right_enc=None, eol=None, compare_mode="fast", conflicts=0, lang="en"):
    enc_part = left_enc or right_enc or "UTF-8"
    if right_enc and left_enc and right_enc != left_enc:
        enc_part = f"{left_enc} / {right_enc}"
    eol_part = eol or "LF"
    mode_label = "SHA-256" if str(compare_mode).lower() in ("sha256", "hash", "sha-256") else ("Fast" if lang != "he" else "מהיר")
    c_val = int(conflicts or 0)
    _conflict_labels = {
        "ar": "تعارضات",
        "de": "Konflikte",
        "en": "Conflicts",
        "es": "Conflictos",
        "fr": "Conflits",
        "he": "קונפליקטים",
        "it": "Conflitti",
        "pt": "Conflitos",
        "ru": "Конфликты",
    }
    _raw_lang = str(lang or "en").strip().lower().replace("_", "-")
    _lang_aliases = {
        "hebrew": "he", "עברית": "he", "iw": "he",
        "arabic": "ar", "العربية": "ar",
        "russian": "ru", "русский": "ru",
        "english": "en",
        "spanish": "es", "español": "es",
        "french": "fr", "français": "fr",
        "german": "de", "deutsch": "de",
        "italian": "it", "italiano": "it",
        "portuguese": "pt", "português": "pt",
    }
    _code = _lang_aliases.get(_raw_lang, _raw_lang.split("-")[0])
    c_label = _conflict_labels.get(_code, "Conflicts")
    c_part = f"{c_label}: {c_val}"
    return f"{enc_part}  |  {eol_part}  |  {mode_label}  |  {c_part}"

def _atomic_write(path, data, encoding="utf-8"):
    """Write data to path atomically: temp file in the same folder, then
    os.replace. The old open(path, 'wb') truncated the file first, so a
    crash, disconnect or full disk mid-write left a partial file behind.
    Here a failure leaves the OLD file intact; the temp file is cleaned up."""
    if isinstance(data, str): data = data.encode(encoding)
    folder = os.path.dirname(os.path.abspath(path)) or "."
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".kavline-", dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        # Keep the target's permissions on the new file (mkstemp makes 0600).
        try:
            if os.path.exists(path): shutil.copymode(path, tmp)
        except Exception: pass
        _replace_with_retry(tmp, path)
        tmp = None
    except Exception:
        if tmp and os.path.exists(tmp):
            try:
                try: os.chmod(tmp, 0o600)
                except Exception: pass
                os.unlink(tmp)
            except Exception: pass
        raise
def detect_newline(path):
    """Detect the file's dominant line ending: CRLF, CR or LF.
    Detected on the DECODED text - raw-byte checks fail for UTF-16, where CR
    and LF are two-byte units (\\r\\x00 \\n\\x00), never b"\\r\\n"."""
    try:
        enc=detect_encoding(path)
        with open(path, 'rb') as f: raw = f.read(65536)
        try: text=raw.decode(enc)
        except Exception: text=raw.decode(enc, errors='replace')
    except Exception: return "\n"
    if "\r\n" in text: return "\r\n"
    if "\r" in text: return "\r"
    return "\n"
def _file_ends_with_newline(path, encoding):
    """Trailing-newline check on decoded text. For UTF-16 the file ends with
    \\n\\x00, so raw endswith(b"\\n") is False even when a newline is there.
    The tail chunk is aligned to the 2-byte boundary for UTF-16."""
    try:
        size=os.path.getsize(path)
        if size==0: return False
        with open(path,'rb') as f:
            n=min(size, 16); f.seek(size-n); raw=f.read()
        if encoding=='utf-16':
            with open(path,'rb') as f: bom=f.read(2)
            codec='utf-16-be' if bom==b'\xfe\xff' else 'utf-16-le'
            if (size-n)%2: raw=raw[1:]
            text=raw.decode(codec, errors='replace')
        else:
            text=raw.decode(encoding, errors='replace')
        # A lone trailing CR counts too (old-Mac files) - the old check saw
        # only LF and reported a CR file as having no trailing newline.
        return text.endswith(("\n", "\r"))
    except Exception: return False
def load_settings():
    if not SETTINGS_PATH: return {}
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            d = json.load(f); return d if isinstance(d, dict) else {}
    except Exception: return {}
def save_settings(data):
    if not SETTINGS_PATH: return
    try:
        _atomic_write(SETTINGS_PATH, json.dumps(data, ensure_ascii=False, indent=1))
    except Exception: logger.exception("save_settings failed")
APP_NAME = "Kavline"; VERSION = "1.0"
MAX_CHARS_PER_LINE = 65536; MAX_PREVIEW_LINES = 20000
MAX_FILE_SIZE = 100 * 1024 * 1024; MAX_FOLDER_FILES = 100000
MAX_HASH_SIZE = 50 * 1024 * 1024; MAX_HEX_BYTES = 65536
LIGHT = {"bg": "#FFF7ED", "panel": "#FFFFFF", "text": "#111827", "muted": "#6B7280", "accent": "#111827", "accent2": "#D9732B", "add": "#DCFCE7", "add_text": "#166534", "del": "#FFE4E6", "del_text": "#9F1239", "mod": "#FBEAD9", "mod_text": "#9A3412", "border": "#E8C4A3", "button": "#111827", "button_text": "white", "gutter_bg": "#F3F4F6", "gutter_fg": "#6B7280"}
DARK = {"bg": "#111827", "panel": "#1F2937", "text": "#F9FAFB", "muted": "#9CA3AF", "accent": "#D9732B", "accent2": "#D99A5B", "add": "#14532D", "add_text": "#BBF7D0", "del": "#7F1D1D", "del_text": "#FECACA", "mod": "#7C2D12", "mod_text": "#FED7AA", "border": "#374151", "button": "#D9732B", "button_text": "white", "gutter_bg": "#0F172A", "gutter_fg": "#9CA3AF"}
# NOTE: No python-bidi. Tkinter on Windows already applies BiDi natively.
LOCALES = {
    "en": {"save_blocked_replacement": "This text contains replacement characters (�) - the file was loaded with the wrong encoding. Saving would write the damaged characters to disk. Reload with the correct encoding, or delete the � characters first.", "undo": "↩ Undo", "undo_failed": "Undo failed: {e}", "undo_nothing": "Nothing to undo", "undone": "Undone", "undone_file": "Undone - file restored from backup", "tagline": "  See Every Line  •  100% Offline", "open_left": "Open Left File", "open_right": "Open Right File", "swap": "⇄ Swap", "folder": "Folder Compare", "export": "Export HTML", "copy_left": "← Copy Left", "copy_right": "Copy Right →", "left": "LEFT", "right": "RIGHT", "ready": "Ready - Open two files or two folders", "dark": "🌙 Dark", "light": "☀ Light", "footer": "Kavline v1.0 • Offline • Your files never leave this computer", "swapped": "Swapped", "next_diff": "▼ Next Diff", "prev_diff": "▲ Prev Diff", "copy_block": "Copy Block →", "copy_block_rev": "← Copy Block", "save_left": "Save Left", "save_right": "Save Right", "cmp_status_only_left": "ONLY LEFT", "cmp_status_only_right": "ONLY RIGHT", "cmp_status_diff_size": "DIFFERENT SIZE", "cmp_status_same_size_no_hash": "SAME SIZE - NOT HASHED (>50MB)", "cmp_status_same": "SAME", "cmp_status_hash_failed": "HASH FAILED", "cmp_status_broken_symlink_left": "BROKEN SYMLINK (LEFT)", "cmp_status_broken_symlink_right": "BROKEN SYMLINK (RIGHT)", "cmp_status_diff_content": "DIFFERENT CONTENT", "cmp_col_file": "File", "cmp_col_status": "Status", "cmp_col_left": "Left", "cmp_col_right": "Right", "copy_block_nearest": "Cursor was not on a diff - copied nearest block (lines {a}-{b})", "copy_block_done": "Block copied Left → Right (Undo available)", "copy_block_done_rl": "Block copied Right → Left (Undo available)", "copy_block_left_only": "This block exists only on the Left - nothing to copy from the Right", "save_left_no_path": "No left file to save", "save_right_no_path": "No right file to save", "save_left_ask_title": "Save Left?", "save_right_ask_title": "Save Right?", "save_left_ask": "Save the left side to {path}?\nA backup is created first.", "save_right_ask": "Save the right side to {path}?\nA backup is created first.", "save_left_done": "Saved Left to {path} (backup created)", "save_right_done": "Saved Right to {path} (backup created)", "copy_block_not_file": "This pane does not show files - nothing to copy here.", "save_blocked_not_text": "Cannot save this file type here - saving would destroy its formatting. Open it with its own app.", "save_blocked_truncated": "File is truncated in preview - saving is blocked to avoid silently cutting it.", "save_blocked_not_file": "This pane does not show a file - nothing to save here.", "save_utf8_ask_title": "Save as UTF-8?", "save_utf8_ask": "This file is in {enc}, which cannot hold some characters (for example Hebrew).\nSave it as UTF-8 instead? The file itself stays untouched.", "save_kept_original": "Not saved - the file is unchanged.", "save_blocked_binary": "This file looks binary (by its content) - saving here would corrupt it. Open it with its own app.", "save_mixed_nl": "Warning: this file mixes line-ending styles. Saving will unify every line to one style.", "save_enc_title": "Encoding", "save_enc_ask": "Some characters cannot be stored in {enc}.\nSave this file as UTF-8 instead?", "save_cancelled": "Save cancelled - the file was not changed", "save_mixed_title": "Mixed line endings", "backup_failed": "Backup failed - the file was not changed", "folders_overlap": "The two folders overlap (one contains the other). Pick two separate folders.", "scan_incomplete": "Folder scan was incomplete - Merge/Sync refused. Some files may be missing or unreadable.", "merge_blocked_truncated": "Merge blocked: one of the files was truncated in preview (over 20,000 lines). Open the full files first.", "dlg_save": "Save", "dlg_discard": "Discard", "dlg_cancel": "Cancel", "edit_open_dirty_ask": "Save changes before opening another file?", "cmp_scan_errors": " | Some entries could not be read", "cmp_no_pillow": "[Pixel compare skipped: Pillow is not installed - pip install Pillow]", "cmp_pixel_failed": "[Pixel compare failed: {e}]", "reg_enum_error": "[Could not list values of {path}: {e}]", "home_tagline": "Your workspace, offline.", "nav_workspace": "Workspace", "nav_compare": "Compare", "nav_merge": "Merge", "nav_inspect": "Inspect", "home_recent": "Your recent comparisons", "home_title": "Kavline Workspace", "home_search": "Search Kavline...", "home_subtitle": "Pick what you want to do - compare, merge, or look inside a file. Nothing leaves your computer.", "stat_sessions": "Sessions", "stat_files": "Files Compared", "stat_offline": "100% Offline", "home_what": "What do you want to do?", "sec_compare": "Compare - what changed?", "sec_merge": "Merge & Sync - bring things together", "sec_inspect": "Inspect & Edit - look inside", "language": "Language", "card_titles": ["Compare Files", "Compare Folders", "Compare Tables", "Compare Pictures", "Merge Text", "Merge Folders", "Sync Folders", "Edit Text", "Raw View", "Song Info", "File Info", "Windows Settings"], "card_descs": ["Two files, side by side", "Two folders, every file", "Excel / CSV, row by row", "Images - size, format, content", "Original + both versions, shows disagreements", "Two folders into one, safely", "One-way: source → target", "Open one file and edit it", "See what's really inside the file", "Song info: title, artist, album", "Version, size, date, content", "Compare two Windows settings"], "open": "Open →"},
    "he": {"save_blocked_replacement": "הטקסט מכיל תווי החלפה (�) - הקובץ נטען בקידוד שגוי. שמירה תכתוב את התווים הפגומים לדיסק. טען מחדש בקידוד הנכון, או מחק קודם את תווי ה־�.", "undo": "↩ ביטול", "undo_failed": "הביטול נכשל: {e}", "undo_nothing": "אין מה לבטל", "undone": "בוטל", "undone_file": "בוטל - הקובץ שוחזר מהגיבוי", "tagline": "  רואים כל שורה  •  100% לא מקוון", "open_left": "פתח קובץ משמאל", "open_right": "פתח קובץ מימין", "swap": "⇄ החלף", "folder": "השוואת תיקיות", "export": "ייצא HTML", "copy_left": "העתק לשמאל ←", "copy_right": "→ העתק לימין", "left": "שמאל", "right": "ימין", "ready": "מוכן - פתח שני קבצים או שתי תיקיות", "dark": "🌙 כהה", "light": "☀ בהיר", "footer": "Kavline v1.0 • לא מקוון • הקבצים שלך לא יוצאים מהמחשב", "swapped": "הוחלף", "next_diff": "▼ הבדל הבא", "prev_diff": "▲ הבדל קודם", "copy_block": "→ העתק בלוק", "copy_block_rev": "העתק בלוק ←", "save_left": "שמור שמאל", "save_right": "שמור ימין", "cmp_status_only_left": "רק משמאל", "cmp_status_only_right": "רק מימין", "cmp_status_diff_size": "גודל שונה", "cmp_status_same_size_no_hash": "גודל זהה - ללא בדיקת האש (>50MB)", "cmp_status_same": "זהה", "cmp_status_hash_failed": "בדיקת האש נכשלה", "cmp_status_broken_symlink_left": "קישור סימבולי שבור (שמאל)", "cmp_status_broken_symlink_right": "קישור סימבולי שבור (ימין)", "cmp_status_diff_content": "תוכן שונה", "cmp_col_file": "קובץ", "cmp_col_status": "סטטוס", "cmp_col_left": "שמאל", "cmp_col_right": "ימין", "copy_block_nearest": "הסמן לא היה על הבדל - הועתק הבלוק הקרוב ביותר (שורות {a}-{b})", "copy_block_done": "הבלוק הועתק משמאל לימין (אפשר לבטל)", "copy_block_done_rl": "הבלוק הועתק מימין לשמאל (אפשר לבטל)", "copy_block_left_only": "הבלוק קיים רק משמאל - אין מה להעתיק מימין", "save_left_no_path": "אין קובץ שמאל לשמירה", "save_right_no_path": "אין קובץ ימין לשמירה", "save_left_ask_title": "לשמור את שמאל?", "save_right_ask_title": "לשמור את ימין?", "save_left_ask": "לשמור את הצד השמאלי אל {path}?\nקודם ייווצר גיבוי.", "save_right_ask": "לשמור את הצד הימני אל {path}?\nקודם ייווצר גיבוי.", "save_left_done": "שמאל נשמר אל {path} (נוצר גיבוי)", "save_right_done": "ימין נשמר אל {path} (נוצר גיבוי)", "copy_block_not_file": "החלונית לא מציגה קבצים - אין מה להעתיק כאן.", "save_blocked_not_text": "אי אפשר לשמור סוג קובץ כזה כאן - השמירה תהרוס את העיצוב שלו. פתח אותו באפליקציה שלו.", "save_blocked_truncated": "הקובץ חתוך בתצוגה המקדימה - השמירה חסומה כדי לא לחתוך אותו בשקט.", "save_blocked_not_file": "החלונית לא מציגה קובץ - אין מה לשמור כאן.", "save_utf8_ask_title": "לשמור כ-UTF-8?", "save_utf8_ask": "הקובץ בקידוד {enc} לא יכול להכיל חלק מהתווים (למשל עברית).\nלשמור אותו כ-UTF-8 במקום? הקובץ עצמו יישאר שלם.", "save_kept_original": "לא נשמר - הקובץ נשאר כפי שהיה.", "save_blocked_binary": "הקובץ נראה בינארי (לפי התוכן) - שמירה כאן תשחית אותו. פתח אותו באפליקציה שלו.", "save_mixed_nl": "אזהרה: בקובץ יש סוגי סוף שורה מעורבים. השמירה תאחד את כל השורות לסגנון אחד.", "save_enc_title": "קידוד", "save_enc_ask": "חלק מהתווים אינם נתמכים בקידוד {enc}.\nלשמור את הקובץ ב-UTF-8 במקום?", "save_cancelled": "השמירה בוטלה - הקובץ לא שונה", "save_mixed_title": "סוף שורה מעורב", "backup_failed": "הגיבוי נכשל - הקובץ לא שונה", "folders_overlap": "שתי התיקיות חופפות (אחת מכילה את השנייה). בחר שתי תיקיות נפרדות.", "scan_incomplete": "סריקת התיקייה לא הושלמה - המיזוג/הסנכרון בוטל. ייתכן שחלק מהקבצים חסרים או לא ניתנים לקריאה.", "merge_blocked_truncated": "המיזוג נחסם: אחד הקבצים נחתך בתצוגה המקדימה (מעל 20,000 שורות). פתח את הקבצים המלאים קודם.", "dlg_save": "שמור", "dlg_discard": "התעלם", "dlg_cancel": "ביטול", "edit_open_dirty_ask": "לשמור את השינויים לפני פתיחת קובץ אחר?", "cmp_scan_errors": " | לא ניתן היה לקרוא חלק מהרשומות", "cmp_no_pillow": "[השוואת פיקסלים דולגה: Pillow לא מותקנת - pip install Pillow]", "cmp_pixel_failed": "[השוואת פיקסלים נכשלה: {e}]", "reg_enum_error": "[לא ניתן היה לרשום את הערכים של {path}: {e}]", "home_tagline": "הסביבה שלך, לא מקוון.", "nav_workspace": "סביבת עבודה", "nav_compare": "השוואה", "nav_merge": "מיזוג", "nav_inspect": "בדיקה", "home_recent": "ההשוואות האחרונות שלך", "home_title": "סביבת העבודה של Kavline", "home_search": "חיפוש ב-Kavline...", "home_subtitle": "בחר מה אתה רוצה לעשות - להשוות, למזג, או להסתכל בתוך קובץ. שום דבר לא יוצא מהמחשב.", "stat_sessions": "הפעלות", "stat_files": "קבצים שהושוו", "stat_offline": "100% לא מקוון", "home_what": "מה אתה רוצה לעשות?", "sec_compare": "השוואה - מה השתנה?", "sec_merge": "מיזוג וסנכרון - לחבר דברים יחד", "sec_inspect": "בדיקה ועריכה - להסתכל פנימה", "language": "Language", "card_titles": ["השוואת קבצים", "השוואת תיקיות", "השוואת טבלאות", "השוואת תמונות", "מיזוג טקסט", "מיזוג תיקיות", "סנכרון תיקיות", "עריכת טקסט", "תצוגה גולמית", "פרטי שיר", "מידע על קובץ", "הגדרות Windows"], "card_descs": ["שני קבצים, זה לצד זה", "שתי תיקיות, כל הקבצים", "אקסל / CSV, שורה אחר שורה", "תמונות - גודל, פורמט, תוכן", "מקור + שתי הגרסאות, מראה איפה הן שונות", "שתי תיקיות לאחת, בבטחה", "חד-כיווני: מקור ← יעד", "פתח קובץ אחד וערוך אותו", "ראה מה באמת יש בתוך הקובץ", "פרטי שיר: כותרת, אמן, אלבום", "גרסה, גודל, תאריך, תוכן", "השוואת שתי הגדרות Windows"], "open": "פתח ←"},
    "de": {"save_blocked_replacement": "Dieser Text enthält Ersetzungszeichen (�) - die Datei wurde mit falscher Kodierung geladen. Speichern würde die beschädigten Zeichen auf die Platte schreiben. Laden Sie sie mit der richtigen Kodierung neu, oder löschen Sie zuerst die �-Zeichen.", "undo": "↩ Rückgängig", "undo_failed": "Rückgängig fehlgeschlagen: {e}", "undo_nothing": "Nichts rückgängig zu machen", "undone": "Rückgängig gemacht", "undone_file": "Rückgängig - Datei aus Sicherung wiederhergestellt", "tagline": "  Jede Zeile sehen  •  100% Offline", "open_left": "Linke Datei öffnen", "open_right": "Rechte Datei öffnen", "swap": "⇄ Tauschen", "folder": "Ordner vergleichen", "export": "HTML exportieren", "copy_left": "← Nach links kopieren", "copy_right": "Nach rechts kopieren →", "left": "LINKS", "right": "RECHTS", "ready": "Bereit - Zwei Dateien oder zwei Ordner öffnen", "dark": "🌙 Dunkel", "light": "☀ Hell", "footer": "Kavline v1.0 • Offline • Deine Dateien verlassen diesen Computer nie", "swapped": "Getauscht", "next_diff": "▼ Nächster Unterschied", "prev_diff": "▲ Vorheriger Unterschied", "copy_block": "Block kopieren →", "copy_block_rev": "← Block kopieren", "save_left": "Links speichern", "save_right": "Rechts speichern", "cmp_status_only_left": "NUR LINKS", "cmp_status_only_right": "NUR RECHTS", "cmp_status_diff_size": "UNTERSCHIEDLICHE GRÖSSE", "cmp_status_same_size_no_hash": "GLEICHE GRÖSSE - NICHT GEHASHT (>50MB)", "cmp_status_same": "GLEICH", "cmp_status_hash_failed": "HASH FEHLGESCHLAGEN", "cmp_status_broken_symlink_left": "DEFEKTER SYMLINK (LINKS)", "cmp_status_broken_symlink_right": "DEFEKTER SYMLINK (RECHTS)", "cmp_status_diff_content": "UNTERSCHIEDLICHER INHALT", "cmp_col_file": "Datei", "cmp_col_status": "Status", "cmp_col_left": "Links", "cmp_col_right": "Rechts", "copy_block_nearest": "Cursor steht nicht auf einem Unterschied - nächster Block kopiert (Zeilen {a}-{b})", "copy_block_done": "Block kopiert: Links → Rechts (Rückgängig möglich)", "copy_block_done_rl": "Block kopiert: Rechts → Links (Rückgängig möglich)", "copy_block_left_only": "Dieser Block existiert nur links - nichts von rechts zu kopieren", "save_left_no_path": "Keine linke Datei zum Speichern", "save_right_no_path": "Keine rechte Datei zum Speichern", "save_left_ask_title": "Links speichern?", "save_right_ask_title": "Rechts speichern?", "save_left_ask": "Linke Seite in {path} speichern?\nZuerst wird eine Sicherung erstellt.", "save_right_ask": "Rechte Seite in {path} speichern?\nZuerst wird eine Sicherung erstellt.", "save_left_done": "Links gespeichert in {path} (Sicherung erstellt)", "save_right_done": "Rechts gespeichert in {path} (Sicherung erstellt)", "copy_block_not_file": "Dieser Bereich zeigt keine Dateien - hier gibt es nichts zu kopieren.", "save_blocked_not_text": "Dieser Dateityp kann hier nicht gespeichert werden - das Speichern würde die Formatierung zerstören. Mit der eigenen App öffnen.", "save_blocked_truncated": "Datei ist in der Vorschau gekürzt - Speichern blockiert, um sie nicht still zu kürzen.", "save_blocked_not_file": "Dieser Bereich zeigt keine Datei - hier gibt es nichts zu speichern.", "save_utf8_ask_title": "Als UTF-8 speichern?", "save_utf8_ask": "Diese Datei ist in {enc}, das einige Zeichen nicht darstellen kann (zum Beispiel Hebräisch).\nStattdessen als UTF-8 speichern? Die Datei selbst bleibt unverändert.", "save_kept_original": "Nicht gespeichert - die Datei ist unverändert.", "save_blocked_binary": "Diese Datei sieht binär aus (laut Inhalt) - Speichern hier würde sie beschädigen. Mit der eigenen App öffnen.", "save_mixed_nl": "Warnung: Diese Datei mischt Zeilenumbruch-Stile. Beim Speichern wird jede Zeile auf einen Stil vereinheitlicht.", "save_enc_title": "Kodierung", "save_enc_ask": "Einige Zeichen können in {enc} nicht gespeichert werden.\nStattdessen als UTF-8 speichern?", "save_cancelled": "Speichern abgebrochen - die Datei wurde nicht geändert", "save_mixed_title": "Gemischte Zeilenumbrüche", "backup_failed": "Sicherung fehlgeschlagen - die Datei wurde nicht geändert", "folders_overlap": "Die beiden Ordner überschneiden sich (einer enthält den anderen). Wählen Sie zwei separate Ordner.", "scan_incomplete": "Ordnerscan war unvollständig - Zusammenführen/Synchronisieren abgelehnt. Einige Dateien fehlen möglicherweise oder sind nicht lesbar.", "merge_blocked_truncated": "Zusammenführen blockiert: Eine der Dateien wurde in der Vorschau gekürzt (über 20.000 Zeilen). Öffnen Sie zuerst die vollständigen Dateien.", "dlg_save": "Speichern", "dlg_discard": "Verwerfen", "dlg_cancel": "Abbrechen", "edit_open_dirty_ask": "Änderungen speichern, bevor eine andere Datei geöffnet wird?", "cmp_scan_errors": " | Einige Einträge konnten nicht gelesen werden", "cmp_no_pillow": "[Pixelvergleich übersprungen: Pillow ist nicht installiert - pip install Pillow]", "cmp_pixel_failed": "[Pixelvergleich fehlgeschlagen: {e}]", "reg_enum_error": "[Werte von {path} konnten nicht aufgelistet werden: {e}]", "home_tagline": "Dein Arbeitsbereich, offline.", "nav_workspace": "Arbeitsbereich", "nav_compare": "Vergleichen", "nav_merge": "Zusammenführen", "nav_inspect": "Prüfen", "home_recent": "Deine letzten Vergleiche", "home_title": "Kavline Arbeitsbereich", "home_search": "Kavline durchsuchen...", "home_subtitle": "Wähle, was du tun möchtest - vergleichen, zusammenführen oder in eine Datei hineinschauen. Nichts verlässt deinen Computer.", "stat_sessions": "Sitzungen", "stat_files": "Verglichene Dateien", "stat_offline": "100% Offline", "home_what": "Was möchtest du tun?", "sec_compare": "Vergleichen - was hat sich geändert?", "sec_merge": "Zusammenführen & Sync - Dinge zusammenbringen", "sec_inspect": "Prüfen & Bearbeiten - hineinschauen", "language": "Language", "card_titles": ["Dateien vergleichen", "Ordner vergleichen", "Tabellen vergleichen", "Bilder vergleichen", "Text zusammenführen", "Ordner zusammenführen", "Ordner synchronisieren", "Text bearbeiten", "Rohdaten-Ansicht", "Song-Infos", "Datei-Info", "Windows-Einstellungen"], "card_descs": ["Zwei Dateien, nebeneinander", "Zwei Ordner, alle Dateien", "Excel / CSV, Zeile für Zeile", "Bilder - Größe, Format, Inhalt", "Original + beide Versionen, zeigt Unterschiede", "Zwei Ordner zu einem, sicher", "Einweg: Quelle → Ziel", "Eine Datei öffnen und bearbeiten", "Sehen, was wirklich in der Datei steckt", "Song-Infos: Titel, Künstler, Album", "Version, Größe, Datum, Inhalt", "Zwei Windows-Einstellungen vergleichen"], "open": "Öffnen →"},
    "fr": {"save_blocked_replacement": "Ce texte contient des caractères de remplacement (�) - le fichier a été chargé avec un mauvais encodage. L’enregistrer écrirait les caractères endommagés sur le disque. Rechargez-le avec le bon encodage, ou supprimez d’abord les caractères �.", "undo": "↩ Annuler", "undo_failed": "Échec de l’annulation : {e}", "undo_nothing": "Rien à annuler", "undone": "Annulé", "undone_file": "Annulé - fichier restauré depuis la sauvegarde", "tagline": "  Voir chaque ligne  •  100% Hors ligne", "open_left": "Ouvrir le fichier de gauche", "open_right": "Ouvrir le fichier de droite", "swap": "⇄ Inverser", "folder": "Comparer les dossiers", "export": "Exporter HTML", "copy_left": "← Copier à gauche", "copy_right": "Copier à droite →", "left": "GAUCHE", "right": "DROITE", "ready": "Prêt - Ouvrez deux fichiers ou deux dossiers", "dark": "🌙 Sombre", "light": "☀ Clair", "footer": "Kavline v1.0 • Hors ligne • Vos fichiers ne quittent jamais cet ordinateur", "swapped": "Inversé", "next_diff": "▼ Différence suivante", "prev_diff": "▲ Différence précédente", "copy_block": "Copier le bloc →", "copy_block_rev": "← Copier le bloc", "save_left": "Enregistrer gauche", "save_right": "Enregistrer droite", "cmp_status_only_left": "UNIQUEMENT À GAUCHE", "cmp_status_only_right": "UNIQUEMENT À DROITE", "cmp_status_diff_size": "TAILLE DIFFÉRENTE", "cmp_status_same_size_no_hash": "MÊME TAILLE - NON HACHÉ (>50Mo)", "cmp_status_same": "IDENTIQUE", "cmp_status_hash_failed": "ÉCHEC DU HACHAGE", "cmp_status_broken_symlink_left": "LIEN SYMBOLIQUE CASSÉ (GAUCHE)", "cmp_status_broken_symlink_right": "LIEN SYMBOLIQUE CASSÉ (DROITE)", "cmp_status_diff_content": "CONTENU DIFFÉRENT", "cmp_col_file": "Fichier", "cmp_col_status": "Statut", "cmp_col_left": "Gauche", "cmp_col_right": "Droite", "copy_block_nearest": "Le curseur n'est pas sur une différence - bloc le plus proche copié (lignes {a}-{b})", "copy_block_done": "Bloc copié de gauche à droite (annulation possible)", "copy_block_done_rl": "Bloc copié de droite à gauche (annulation possible)", "copy_block_left_only": "Ce bloc n'existe qu'à gauche - rien à copier depuis la droite", "save_left_no_path": "Aucun fichier gauche à enregistrer", "save_right_no_path": "Aucun fichier droit à enregistrer", "save_left_ask_title": "Enregistrer gauche ?", "save_right_ask_title": "Enregistrer droite ?", "save_left_ask": "Enregistrer le côté gauche dans {path} ?\nUne sauvegarde est d'abord créée.", "save_right_ask": "Enregistrer le côté droit dans {path} ?\nUne sauvegarde est d'abord créée.", "save_left_done": "Gauche enregistré dans {path} (sauvegarde créée)", "save_right_done": "Droite enregistré dans {path} (sauvegarde créée)", "copy_block_not_file": "Ce volet n'affiche pas de fichiers - rien à copier ici.", "save_blocked_not_text": "Impossible d'enregistrer ce type de fichier ici - l'enregistrement détruirait sa mise en forme. Ouvrez-le avec son application.", "save_blocked_truncated": "Fichier tronqué dans l'aperçu - enregistrement bloqué pour éviter de le tronquer silencieusement.", "save_blocked_not_file": "Ce volet n'affiche pas un fichier - rien à enregistrer ici.", "save_utf8_ask_title": "Enregistrer en UTF-8 ?", "save_utf8_ask": "Ce fichier est en {enc}, qui ne peut pas contenir certains caractères (par exemple l'hébreu).\nL'enregistrer en UTF-8 à la place ? Le fichier lui-même reste intact.", "save_kept_original": "Non enregistré - le fichier est inchangé.", "save_blocked_binary": "Ce fichier semble binaire (d'après son contenu) - l'enregistrer ici le corromprait. Ouvrez-le avec son application.", "save_mixed_nl": "Avertissement : ce fichier mélange les styles de fin de ligne. L'enregistrement uniformisera toutes les lignes.", "save_enc_title": "Encodage", "save_enc_ask": "Certains caractères ne peuvent pas être enregistrés en {enc}.\nEnregistrer ce fichier en UTF-8 à la place ?", "save_cancelled": "Enregistrement annulé - le fichier n'a pas été modifié", "save_mixed_title": "Fins de ligne mélangées", "backup_failed": "Échec de la sauvegarde - le fichier n'a pas été modifié", "folders_overlap": "Les deux dossiers se chevauchent (l'un contient l'autre). Choisissez deux dossiers distincts.", "scan_incomplete": "Analyse du dossier incomplète - fusion/synchronisation refusée. Certains fichiers sont peut-être manquants ou illisibles.", "merge_blocked_truncated": "Fusion bloquée : l'un des fichiers a été tronqué dans l'aperçu (plus de 20 000 lignes). Ouvrez d'abord les fichiers complets.", "dlg_save": "Enregistrer", "dlg_discard": "Abandonner", "dlg_cancel": "Annuler", "edit_open_dirty_ask": "Enregistrer les modifications avant d'ouvrir un autre fichier ?", "cmp_scan_errors": " | Certaines entrées n'ont pas pu être lues", "cmp_no_pillow": "[Comparaison des pixels ignorée : Pillow n'est pas installé - pip install Pillow]", "cmp_pixel_failed": "[Échec de la comparaison des pixels : {e}]", "reg_enum_error": "[Impossible de lister les valeurs de {path} : {e}]", "home_tagline": "Ton espace de travail, hors ligne.", "nav_workspace": "Espace de travail", "nav_compare": "Comparer", "nav_merge": "Fusionner", "nav_inspect": "Inspecter", "home_recent": "Tes dernières comparaisons", "home_title": "Espace de travail Kavline", "home_search": "Rechercher dans Kavline...", "home_subtitle": "Choisis ce que tu veux faire - comparer, fusionner ou regarder dans un fichier. Rien ne quitte ton ordinateur.", "stat_sessions": "Sessions", "stat_files": "Fichiers comparés", "stat_offline": "100% Hors ligne", "home_what": "Que veux-tu faire ?", "sec_compare": "Comparer - qu'est-ce qui a changé ?", "sec_merge": "Fusionner & Sync - rassembler les choses", "sec_inspect": "Inspecter & Modifier - regarder à l'intérieur", "language": "Language", "card_titles": ["Comparer des fichiers", "Comparer des dossiers", "Comparer des tableaux", "Comparer des images", "Fusionner du texte", "Fusionner des dossiers", "Synchroniser des dossiers", "Modifier du texte", "Vue brute", "Infos chanson", "Infos fichier", "Paramètres Windows"], "card_descs": ["Deux fichiers, côte à côte", "Deux dossiers, tous les fichiers", "Excel / CSV, ligne par ligne", "Images - taille, format, contenu", "Original + les deux versions, montre les différences", "Deux dossiers en un, en sécurité", "Un sens : source → cible", "Ouvrir un fichier et le modifier", "Voir ce qu'il y a vraiment dans le fichier", "Infos chanson : titre, artiste, album", "Version, taille, date, contenu", "Comparer deux paramètres Windows"], "open": "Ouvrir →"},
    "ar": {"save_blocked_replacement": "يحتوي هذا النص على أحرف استبدال (�) - تم تحميل الملف بترميز خاطئ. سيؤدي الحفظ إلى كتابة الأحرف التالفة على القرص. أعد التحميل بالترميز الصحيح، أو احذف أحرف � أولاً.", "undo": "↩ تراجع", "undo_failed": "فشل التراجع: {e}", "undo_nothing": "لا يوجد ما يمكن التراجع عنه", "undone": "تم التراجع", "undone_file": "تم التراجع - استعادة الملف من النسخة الاحتياطية", "tagline": "  رؤية كل سطر  •  100% دون اتصال", "open_left": "فتح الملف الأيسر", "open_right": "فتح الملف الأيمن", "swap": "⇄ تبديل", "folder": "مقارنة المجلدات", "export": "تصدير HTML", "copy_left": "نسخ لليسار ←", "copy_right": "→ نسخ لليمين", "left": "يسار", "right": "يمين", "ready": "جاهز - افتح ملفين أو مجلدين", "dark": "🌙 داكن", "light": "☀ فاتح", "footer": "Kavline v1.0 • دون اتصال • ملفاتك لا تغادر هذا الجهاز", "swapped": "تم التبديل", "next_diff": "▼ الفرق التالي", "prev_diff": "▲ الفرق السابق", "copy_block": "نسخ الكتلة ←", "copy_block_rev": "→ نسخ الكتلة", "save_left": "حفظ اليسار", "save_right": "حفظ اليمين", "cmp_status_only_left": "يسار فقط", "cmp_status_only_right": "يمين فقط", "cmp_status_diff_size": "حجم مختلف", "cmp_status_same_size_no_hash": "نفس الحجم - بدون تجزئة (>50MB)", "cmp_status_same": "متطابق", "cmp_status_hash_failed": "فشل التجزئة", "cmp_status_broken_symlink_left": "رابط رمزي تالف (يسار)", "cmp_status_broken_symlink_right": "رابط رمزي تالف (يمين)", "cmp_status_diff_content": "محتوى مختلف", "cmp_col_file": "ملف", "cmp_col_status": "الحالة", "cmp_col_left": "يسار", "cmp_col_right": "يمين", "copy_block_nearest": "المؤشر ليس على فرق - تم نسخ أقرب كتلة (الأسطر {a}-{b})", "copy_block_done": "تم نسخ الكتلة من اليسار إلى اليمين (يمكن التراجع)", "copy_block_done_rl": "تم نسخ الكتلة من اليمين إلى اليسار (يمكن التراجع)", "copy_block_left_only": "هذه الكتلة موجودة في اليسار فقط - لا شيء للنسخ من اليمين", "save_left_no_path": "لا يوجد ملف أيسر للحفظ", "save_right_no_path": "لا يوجد ملف أيمن للحفظ", "save_left_ask_title": "حفظ اليسار؟", "save_right_ask_title": "حفظ اليمين؟", "save_left_ask": "حفظ الجانب الأيسر في {path}؟\nسيتم إنشاء نسخة احتياطية أولاً.", "save_right_ask": "حفظ الجانب الأيمن في {path}؟\nسيتم إنشاء نسخة احتياطية أولاً.", "save_left_done": "تم حفظ اليسار في {path} (تم إنشاء نسخة احتياطية)", "save_right_done": "تم حفظ اليمين في {path} (تم إنشاء نسخة احتياطية)", "copy_block_not_file": "هذه اللوحة لا تعرض ملفات - لا شيء للنسخ هنا.", "save_blocked_not_text": "لا يمكن حفظ هذا النوع من الملفات هنا - الحفظ سيدمر تنسيقه. افتحه بتطبيقه الخاص.", "save_blocked_truncated": "الملف مقتطع في المعاينة - الحفظ محظور لتجنب اقتطاعه بصمت.", "save_blocked_not_file": "هذه اللوحة لا تعرض ملفاً - لا يوجد شيء للحفظ هنا.", "save_utf8_ask_title": "حفظ كـ UTF-8؟", "save_utf8_ask": "هذا الملف بترميز {enc} الذي لا يمكنه احتواء بعض الأحرف (مثل العبرية).\nحفظه كـ UTF-8 بدلاً من ذلك؟ الملف نفسه سيبقى كما هو.", "save_kept_original": "لم يتم الحفظ - الملف كما هو.", "save_blocked_binary": "يبدو هذا الملف ثنائياً (حسب محتواه) - الحفظ هنا سيفسده. افتحه بتطبيقه الخاص.", "save_mixed_nl": "تحذير: هذا الملف يمزج أنماط نهايات الأسطر. الحفظ سيوحد كل الأسطر بنمط واحد.", "save_enc_title": "الترميز", "save_enc_ask": "بعض الأحرف لا يمكن حفظها بترميز {enc}.\nحفظ هذا الملف كـ UTF-8 بدلاً من ذلك؟", "save_cancelled": "تم إلغاء الحفظ - لم يتم تغيير الملف", "save_mixed_title": "نهايات أسطر مختلطة", "backup_failed": "فشل النسخ الاحتياطي - لم يتم تغيير الملف", "folders_overlap": "المجلدان متداخلان (أحدهما يحتوي الآخر). اختر مجلدين منفصلين.", "scan_incomplete": "فحص المجلد غير مكتمل - تم رفض الدمج/المزامنة. قد تكون بعض الملفات مفقودة أو غير قابلة للقراءة.", "merge_blocked_truncated": "تم حظر الدمج: تم اقتطاع أحد الملفات في المعاينة (أكثر من 20000 سطر). افتح الملفات الكاملة أولاً.", "dlg_save": "حفظ", "dlg_discard": "تجاهل", "dlg_cancel": "إلغاء", "edit_open_dirty_ask": "حفظ التغييرات قبل فتح ملف آخر؟", "cmp_scan_errors": " | تعذر قراءة بعض الإدخالات", "cmp_no_pillow": "[تم تخطي مقارنة البكسل: Pillow غير مثبتة - pip install Pillow]", "cmp_pixel_failed": "[فشلت مقارنة البكسل: {e}]", "reg_enum_error": "[تعذر سرد قيم {path}: {e}]", "home_tagline": "مساحة عملك، دون اتصال.", "nav_workspace": "مساحة العمل", "nav_compare": "مقارنة", "nav_merge": "دمج", "nav_inspect": "فحص", "home_recent": "مقارناتك الأخيرة", "home_title": "مساحة عمل Kavline", "home_search": "البحث في Kavline...", "home_subtitle": "اختر ما تريد فعله - مقارنة أو دمج أو النظر داخل ملف. لا شيء يغادر جهازك.", "stat_sessions": "الجلسات", "stat_files": "الملفات المقارنة", "stat_offline": "100% دون اتصال", "home_what": "ماذا تريد أن تفعل؟", "sec_compare": "مقارنة - ما الذي تغيّر؟", "sec_merge": "دمج ومزامنة - جمع الأشياء معًا", "sec_inspect": "فحص وتحرير - النظر بالداخل", "language": "Language", "card_titles": ["مقارنة الملفات", "مقارنة المجلدات", "مقارنة الجداول", "مقارنة الصور", "دمج النص", "دمج المجلدات", "مزامنة المجلدات", "تحرير النص", "عرض خام", "معلومات الأغنية", "معلومات الملف", "إعدادات Windows"], "card_descs": ["ملفان، جنبًا إلى جنب", "مجلدان، كل الملفات", "Excel / CSV، صفًا صفًا", "الصور - الحجم، الصيغة، المحتوى", "الأصل + النسختان، يظهر الاختلافات", "مجلدان في واحد، بأمان", "اتجاه واحد: المصدر ← الهدف", "افتح ملفًا واحدًا وحرّره", "رؤية ما يوجد فعلاً داخل الملف", "معلومات الأغنية: العنوان، الفنان، الألبوم", "الإصدار، الحجم، التاريخ، المحتوى", "مقارنة إعدادين من إعدادات Windows"], "open": "فتح ←"},
    "es": {"save_blocked_replacement": "Este texto contiene caracteres de reemplazo (�) - el archivo se cargó con una codificación incorrecta. Guardarlo escribiría los caracteres dañados en el disco. Vuelve a cargarlo con la codificación correcta o elimina primero los caracteres �.", "undo": "↩ Deshacer", "undo_failed": "Error al deshacer: {e}", "undo_nothing": "Nada que deshacer", "undone": "Deshecho", "undone_file": "Deshecho - archivo restaurado desde la copia", "tagline": "  Ver cada línea  •  100% sin conexión", "open_left": "Abrir archivo izquierdo", "open_right": "Abrir archivo derecho", "swap": "⇄ Intercambiar", "folder": "Comparar carpetas", "export": "Exportar HTML", "copy_left": "← Copiar a la izquierda", "copy_right": "Copiar a la derecha →", "left": "IZQUIERDA", "right": "DERECHA", "ready": "Listo - Abre dos archivos o dos carpetas", "dark": "🌙 Oscuro", "light": "☀ Claro", "footer": "Kavline v1.0 • Sin conexión • Tus archivos nunca salen de este equipo", "swapped": "Intercambiado", "home_tagline": "Tu espacio de trabajo, sin conexión.", "nav_workspace": "Espacio de trabajo", "nav_compare": "Comparar", "nav_merge": "Fusionar", "nav_inspect": "Revisar", "home_recent": "Tus últimas comparaciones", "home_title": "Espacio de trabajo de Kavline", "home_search": "Buscar en Kavline...", "home_subtitle": "Elige qué quieres hacer - comparar, fusionar o mirar dentro de un archivo. Nada sale de tu equipo.", "stat_sessions": "Sesiones", "stat_files": "Archivos comparados", "stat_offline": "100% sin conexión", "home_what": "¿Qué quieres hacer?", "sec_compare": "Comparar - ¿qué cambió?", "sec_merge": "Fusionar y sincronizar - juntar cosas", "sec_inspect": "Revisar y editar - mirar dentro", "language": "Idioma", "card_titles": ["Comparar archivos", "Comparar carpetas", "Comparar tablas", "Comparar imágenes", "Fusionar texto", "Fusionar carpetas", "Sincronizar carpetas", "Editar texto", "Vista sin procesar", "Info de la canción", "Info del archivo", "Ajustes de Windows"], "card_descs": ["Dos archivos, lado a lado", "Dos carpetas, todos los archivos", "Excel / CSV, fila por fila", "Imágenes - tamaño, formato, contenido", "Original + las dos versiones, muestra las diferencias", "Dos carpetas en una, con seguridad", "Un solo sentido: origen → destino", "Abre un archivo y edítalo", "Mira lo que hay de verdad dentro del archivo", "Info de la canción: título, artista, álbum", "Versión, tamaño, fecha, contenido", "Comparar dos ajustes de Windows"], "open": "Abrir →", "next_diff": "▼ Siguiente diferencia", "prev_diff": "▲ Diferencia anterior", "copy_block": "Copiar bloque →", "copy_block_rev": "← Copiar bloque", "save_left": "Guardar izquierda", "save_right": "Guardar derecha", "cmp_status_only_left": "SOLO IZQUIERDA", "cmp_status_only_right": "SOLO DERECHA", "cmp_status_diff_size": "TAMAÑO DIFERENTE", "cmp_status_same_size_no_hash": "MISMO TAMAÑO - SIN HASH (>50MB)", "cmp_status_same": "IGUAL", "cmp_status_hash_failed": "ERROR DE HASH", "cmp_status_broken_symlink_left": "ENLACE SIMBÓLICO ROTO (IZQUIERDA)", "cmp_status_broken_symlink_right": "ENLACE SIMBÓLICO ROTO (DERECHA)", "cmp_status_diff_content": "CONTENIDO DIFERENTE", "cmp_col_file": "Archivo", "cmp_col_status": "Estado", "cmp_col_left": "Izquierda", "cmp_col_right": "Derecha", "copy_block_nearest": "El cursor no está en una diferencia - se copió el bloque más cercano (líneas {a}-{b})", "copy_block_done": "Bloque copiado de izquierda a derecha (se puede deshacer)", "copy_block_done_rl": "Bloque copiado de derecha a izquierda (se puede deshacer)", "copy_block_left_only": "Este bloque solo existe a la izquierda - nada que copiar desde la derecha", "save_left_no_path": "No hay archivo izquierdo para guardar", "save_right_no_path": "No hay archivo derecho para guardar", "save_left_ask_title": "¿Guardar izquierda?", "save_right_ask_title": "¿Guardar derecha?", "save_left_ask": "¿Guardar el lado izquierdo en {path}?\nPrimero se crea una copia de seguridad.", "save_right_ask": "¿Guardar el lado derecho en {path}?\nPrimero se crea una copia de seguridad.", "save_left_done": "Izquierda guardada en {path} (copia de seguridad creada)", "save_right_done": "Derecha guardada en {path} (copia de seguridad creada)", "copy_block_not_file": "Este panel no muestra archivos - no hay nada que copiar aquí.", "save_blocked_not_text": "No se puede guardar este tipo de archivo aquí - guardarlo destruiría su formato. Ábrelo con su propia aplicación.", "save_blocked_truncated": "El archivo está truncado en la vista previa - guardado bloqueado para evitar recortarlo sin avisar.", "save_blocked_not_file": "Este panel no muestra un archivo - no hay nada que guardar aquí.", "save_utf8_ask_title": "¿Guardar como UTF-8?", "save_utf8_ask": "Este archivo está en {enc}, que no puede contener algunos caracteres (por ejemplo, hebreo).\n¿Guardarlo como UTF-8 en su lugar? El archivo en sí queda intacto.", "save_kept_original": "No guardado - el archivo no cambió.", "save_blocked_binary": "Este archivo parece binario (por su contenido) - guardarlo aquí lo dañaría. Ábrelo con su propia aplicación.", "save_mixed_nl": "Advertencia: este archivo mezcla estilos de fin de línea. Al guardar, todas las líneas se unificarán en un solo estilo.", "save_enc_title": "Codificación", "save_enc_ask": "Algunos caracteres no se pueden guardar en {enc}.\n¿Guardar este archivo como UTF-8 en su lugar?", "save_cancelled": "Guardado cancelado - el archivo no cambió", "save_mixed_title": "Fines de línea mezclados", "backup_failed": "Error en la copia de seguridad - el archivo no cambió", "folders_overlap": "Las dos carpetas se solapan (una contiene a la otra). Elige dos carpetas separadas.", "scan_incomplete": "El escaneo de la carpeta quedó incompleto - fusión/sincronización rechazada. Algunos archivos pueden faltar o no poder leerse.", "merge_blocked_truncated": "Fusión bloqueada: uno de los archivos se truncó en la vista previa (más de 20 000 líneas). Abre primero los archivos completos.", "dlg_save": "Guardar", "dlg_discard": "Descartar", "dlg_cancel": "Cancelar", "edit_open_dirty_ask": "¿Guardar los cambios antes de abrir otro archivo?", "cmp_scan_errors": " | No se pudieron leer algunas entradas", "cmp_no_pillow": "[Comparación de píxeles omitida: Pillow no está instalado - pip install Pillow]", "cmp_pixel_failed": "[Error en la comparación de píxeles: {e}]", "reg_enum_error": "[No se pudieron listar los valores de {path}: {e}]"},
    "pt": {"save_blocked_replacement": "Este texto contém caracteres de substituição (�) - o arquivo foi carregado com a codificação errada. Salvá-lo gravaria os caracteres danificados no disco. Recarregue com a codificação correta ou exclua primeiro os caracteres �.", "undo": "↩ Desfazer", "undo_failed": "Falha ao desfazer: {e}", "undo_nothing": "Nada para desfazer", "undone": "Desfeito", "undone_file": "Desfeito - arquivo restaurado do backup", "tagline": "  Ver cada linha  •  100% sem internet", "open_left": "Abrir arquivo da esquerda", "open_right": "Abrir arquivo da direita", "swap": "⇄ Trocar", "folder": "Comparar pastas", "export": "Exportar HTML", "copy_left": "← Copiar para a esquerda", "copy_right": "Copiar para a direita →", "left": "ESQUERDA", "right": "DIREITA", "ready": "Pronto - Abra dois arquivos ou duas pastas", "dark": "🌙 Escuro", "light": "☀ Claro", "footer": "Kavline v1.0 • Sem internet • Seus arquivos nunca saem deste computador", "swapped": "Trocado", "home_tagline": "Seu espaço de trabalho, sem internet.", "nav_workspace": "Espaço de trabalho", "nav_compare": "Comparar", "nav_merge": "Mesclar", "nav_inspect": "Verificar", "home_recent": "Suas últimas comparações", "home_title": "Espaço de trabalho do Kavline", "home_search": "Pesquisar no Kavline...", "home_subtitle": "Escolha o que você quer fazer - comparar, mesclar ou olhar dentro de um arquivo. Nada sai do seu computador.", "stat_sessions": "Sessões", "stat_files": "Arquivos comparados", "stat_offline": "100% sem internet", "home_what": "O que você quer fazer?", "sec_compare": "Comparar - o que mudou?", "sec_merge": "Mesclar e sincronizar - juntar as coisas", "sec_inspect": "Verificar e editar - olhar por dentro", "language": "Idioma", "card_titles": ["Comparar arquivos", "Comparar pastas", "Comparar tabelas", "Comparar imagens", "Mesclar texto", "Mesclar pastas", "Sincronizar pastas", "Editar texto", "Visualização bruta", "Info da música", "Info do arquivo", "Configurações do Windows"], "card_descs": ["Dois arquivos, lado a lado", "Duas pastas, todos os arquivos", "Excel / CSV, linha por linha", "Imagens - tamanho, formato, conteúdo", "Original + as duas versões, mostra as diferenças", "Duas pastas em uma, com segurança", "Um só sentido: origem → destino", "Abra um arquivo e edite", "Veja o que há de verdade dentro do arquivo", "Info da música: título, artista, álbum", "Versão, tamanho, data, conteúdo", "Comparar duas configurações do Windows"], "open": "Abrir →", "next_diff": "▼ Próxima diferença", "prev_diff": "▲ Diferença anterior", "copy_block": "Copiar bloco →", "copy_block_rev": "← Copiar bloco", "save_left": "Salvar esquerda", "save_right": "Salvar direita", "cmp_status_only_left": "SÓ ESQUERDA", "cmp_status_only_right": "SÓ DIREITA", "cmp_status_diff_size": "TAMANHO DIFERENTE", "cmp_status_same_size_no_hash": "MESMO TAMANHO - SEM HASH (>50MB)", "cmp_status_same": "IGUAL", "cmp_status_hash_failed": "FALHA NO HASH", "cmp_status_diff_content": "CONTEÚDO DIFERENTE", "cmp_col_file": "Arquivo", "cmp_col_status": "Status", "cmp_col_left": "Esquerda", "cmp_col_right": "Direita", "copy_block_nearest": "O cursor não está numa diferença - bloco mais próximo copiado (linhas {a}-{b})", "copy_block_done": "Bloco copiado da esquerda para a direita (pode desfazer)", "copy_block_done_rl": "Bloco copiado da direita para a esquerda (pode desfazer)", "copy_block_left_only": "Este bloco só existe à esquerda - nada para copiar da direita", "save_left_no_path": "Nenhum arquivo esquerdo para salvar", "save_right_no_path": "Nenhum arquivo direito para salvar", "save_left_ask_title": "Salvar esquerda?", "save_right_ask_title": "Salvar direita?", "save_left_ask": "Salvar o lado esquerdo em {path}?\nPrimeiro será criada uma cópia de segurança.", "save_right_ask": "Salvar o lado direito em {path}?\nPrimeiro será criada uma cópia de segurança.", "save_left_done": "Esquerda salva em {path} (cópia de segurança criada)", "save_right_done": "Direita salva em {path} (cópia de segurança criada)", "copy_block_not_file": "Este painel não mostra arquivos - não há nada para copiar aqui.", "save_blocked_not_text": "Não é possível salvar este tipo de arquivo aqui - salvar destruiria sua formatação. Abra-o com o próprio aplicativo.", "save_blocked_truncated": "Arquivo truncado na prévia - salvamento bloqueado para evitar cortá-lo silenciosamente.", "save_blocked_not_file": "Este painel não mostra um arquivo - não há nada para salvar aqui.", "save_utf8_ask_title": "Salvar como UTF-8?", "save_utf8_ask": "Este arquivo está em {enc}, que não pode conter alguns caracteres (por exemplo, hebraico).\nSalvá-lo como UTF-8 em vez disso? O arquivo em si permanece intacto.", "save_kept_original": "Não salvo - o arquivo está inalterado.", "save_blocked_binary": "Este arquivo parece binário (pelo conteúdo) - salvá-lo aqui o corromperia. Abra-o com o próprio aplicativo.", "save_mixed_nl": "Aviso: este arquivo mistura estilos de quebra de linha. Ao salvar, todas as linhas serão unificadas em um só estilo.", "save_enc_title": "Codificação", "save_enc_ask": "Alguns caracteres não podem ser salvos em {enc}.\nSalvar este arquivo como UTF-8 em vez disso?", "save_cancelled": "Salvamento cancelado - o arquivo não foi alterado", "save_mixed_title": "Quebras de linha mistas", "backup_failed": "Falha no backup - o arquivo não foi alterado", "folders_overlap": "As duas pastas se sobrepõem (uma contém a outra). Escolha duas pastas separadas.", "scan_incomplete": "A varredura da pasta ficou incompleta - fusão/sincronização recusada. Alguns arquivos podem estar ausentes ou ilegíveis.", "merge_blocked_truncated": "Fusão bloqueada: um dos arquivos foi truncado na pré-visualização (mais de 20 000 linhas). Abra os arquivos completos primeiro.", "dlg_save": "Salvar", "dlg_discard": "Descartar", "dlg_cancel": "Cancelar", "edit_open_dirty_ask": "Salvar as alterações antes de abrir outro arquivo?", "cmp_scan_errors": " | Algumas entradas não puderam ser lidas", "cmp_no_pillow": "[Comparação de pixels ignorada: Pillow não está instalado - pip install Pillow]", "cmp_pixel_failed": "[Falha na comparação de pixels: {e}]", "reg_enum_error": "[Não foi possível listar os valores de {path}: {e}]"},
    "it": {"save_blocked_replacement": "Questo testo contiene caratteri di sostituzione (�) - il file è stato caricato con la codifica sbagliata. Salvarlo scriverebbe i caratteri danneggiati su disco. Ricaricalo con la codifica corretta, oppure elimina prima i caratteri �.", "undo": "↩ Annulla", "undo_failed": "Annullamento non riuscito: {e}", "undo_nothing": "Niente da annullare", "undone": "Annullato", "undone_file": "Annullato - file ripristinato dal backup", "tagline": "  Vedi ogni riga  •  100% senza connessione", "open_left": "Apri il file a sinistra", "open_right": "Apri il file a destra", "swap": "⇄ Scambia", "folder": "Confronta cartelle", "export": "Esporta HTML", "copy_left": "← Copia a sinistra", "copy_right": "Copia a destra →", "left": "SINISTRA", "right": "DESTRA", "ready": "Pronto - Apri due file o due cartelle", "dark": "🌙 Scuro", "light": "☀ Chiaro", "footer": "Kavline v1.0 • Senza connessione • I tuoi file non lasciano mai questo computer", "swapped": "Scambiato", "home_tagline": "Il tuo spazio di lavoro, senza connessione.", "nav_workspace": "Spazio di lavoro", "nav_compare": "Confronta", "nav_merge": "Unisci", "nav_inspect": "Controlla", "home_recent": "I tuoi ultimi confronti", "home_title": "Spazio di lavoro di Kavline", "home_search": "Cerca in Kavline...", "home_subtitle": "Scegli cosa vuoi fare - confrontare, unire o guardare dentro un file. Niente lascia il tuo computer.", "stat_sessions": "Sessioni", "stat_files": "File confrontati", "stat_offline": "100% senza connessione", "home_what": "Cosa vuoi fare?", "sec_compare": "Confronta - cosa è cambiato?", "sec_merge": "Unisci e sincronizza - metti insieme le cose", "sec_inspect": "Controlla e modifica - guarda dentro", "language": "Lingua", "card_titles": ["Confronta file", "Confronta cartelle", "Confronta tabelle", "Confronta immagini", "Unisci testo", "Unisci cartelle", "Sincronizza cartelle", "Modifica testo", "Vista grezza", "Info brano", "Info file", "Impostazioni Windows"], "card_descs": ["Due file, uno accanto all'altro", "Due cartelle, tutti i file", "Excel / CSV, riga per riga", "Immagini - dimensione, formato, contenuto", "Originale + le due versioni, mostra le differenze", "Due cartelle in una, in sicurezza", "Una sola direzione: origine → destinazione", "Apri un file e modificalo", "Guarda cosa c'è davvero dentro il file", "Info brano: titolo, artista, album", "Versione, dimensione, data, contenuto", "Confronta due impostazioni Windows"], "open": "Apri →", "next_diff": "▼ Differenza successiva", "prev_diff": "▲ Differenza precedente", "copy_block": "Copia blocco →", "copy_block_rev": "← Copia blocco", "save_left": "Salva sinistra", "save_right": "Salva destra", "cmp_status_only_left": "SOLO SINISTRA", "cmp_status_only_right": "SOLO DESTRA", "cmp_status_diff_size": "DIMENSIONE DIVERSA", "cmp_status_same_size_no_hash": "STESSA DIMENSIONE - SENZA HASH (>50MB)", "cmp_status_same": "UGUALE", "cmp_status_hash_failed": "HASH NON RIUSCITO", "cmp_status_diff_content": "CONTENUTO DIVERSO", "cmp_col_file": "File", "cmp_col_status": "Stato", "cmp_col_left": "Sinistra", "cmp_col_right": "Destra", "copy_block_nearest": "Il cursore non è su una differenza - copiato il blocco più vicino (righe {a}-{b})", "copy_block_done": "Blocco copiato da sinistra a destra (puoi annullare)", "copy_block_done_rl": "Blocco copiato da destra a sinistra (puoi annullare)", "copy_block_left_only": "Questo blocco esiste solo a sinistra - niente da copiare da destra", "save_left_no_path": "Nessun file sinistro da salvare", "save_right_no_path": "Nessun file destro da salvare", "save_left_ask_title": "Salvare sinistra?", "save_right_ask_title": "Salvare destra?", "save_left_ask": "Salvare il lato sinistro in {path}?\nVerrà prima creato un backup.", "save_right_ask": "Salvare il lato destro in {path}?\nVerrà prima creato un backup.", "save_left_done": "Sinistra salvata in {path} (backup creato)", "save_right_done": "Destra salvata in {path} (backup creato)", "copy_block_not_file": "Questo riquadro non mostra file - niente da copiare qui.", "save_blocked_not_text": "Impossibile salvare questo tipo di file qui - il salvataggio ne distruggerebbe la formattazione. Aprilo con la sua app.", "save_blocked_truncated": "File troncato in anteprima - salvataggio bloccato per evitare di troncarlo in silenzio.", "save_blocked_not_file": "Questo riquadro non mostra un file - niente da salvare qui.", "save_utf8_ask_title": "Salvare come UTF-8?", "save_utf8_ask": "Questo file è in {enc}, che non può contenere alcuni caratteri (ad esempio l'ebraico).\nSalvarlo come UTF-8? Il file stesso resta intatto.", "save_kept_original": "Non salvato - il file è invariato.", "save_blocked_binary": "Questo file sembra binario (dal contenuto) - salvarlo qui lo danneggerebbe. Aprilo con la sua app.", "save_mixed_nl": "Avviso: questo file mescola stili di fine riga. Il salvataggio uniformerà tutte le righe a un unico stile.", "save_enc_title": "Codifica", "save_enc_ask": "Alcuni caratteri non possono essere salvati in {enc}.\nSalvare questo file come UTF-8?", "save_cancelled": "Salvataggio annullato - il file non è stato modificato", "save_mixed_title": "Fine riga miste", "backup_failed": "Backup non riuscito - il file non è stato modificato", "folders_overlap": "Le due cartelle si sovrappongono (una contiene l'altra). Scegli due cartelle separate.", "scan_incomplete": "Scansione della cartella incompleta - unione/sincronizzazione rifiutata. Alcuni file potrebbero mancare o essere illeggibili.", "merge_blocked_truncated": "Unione bloccata: uno dei file è stato troncato in anteprima (oltre 20.000 righe). Apri prima i file completi.", "dlg_save": "Salva", "dlg_discard": "Ignora", "dlg_cancel": "Annulla", "edit_open_dirty_ask": "Salvare le modifiche prima di aprire un altro file?", "cmp_scan_errors": " | Impossibile leggere alcune voci", "cmp_no_pillow": "[Confronto pixel ignorato: Pillow non è installato - pip install Pillow]", "cmp_pixel_failed": "[Confronto pixel non riuscito: {e}]", "reg_enum_error": "[Impossibile elencare i valori di {path}: {e}]"},
    "ru": {"save_blocked_replacement": "Этот текст содержит символы замены (�) - файл был загружен с неверной кодировкой. Сохранение запишет повреждённые символы на диск. Перезагрузите с правильной кодировкой или сначала удалите символы �.", "undo": "↩ Отменить", "undo_failed": "Не удалось отменить: {e}", "undo_nothing": "Нечего отменять", "undone": "Отменено", "undone_file": "Отменено - файл восстановлен из резервной копии", "tagline": "  Видеть каждую строку  •  100% офлайн", "open_left": "Открыть левый файл", "open_right": "Открыть правый файл", "swap": "⇄ Поменять местами", "folder": "Сравнить папки", "export": "Экспорт HTML", "copy_left": "← Копировать влево", "copy_right": "Копировать вправо →", "left": "СЛЕВА", "right": "СПРАВА", "ready": "Готово - Откройте два файла или две папки", "dark": "🌙 Тёмная", "light": "☀ Светлая", "footer": "Kavline v1.0 • Офлайн • Ваши файлы никогда не покидают этот компьютер", "swapped": "Поменяно местами", "home_tagline": "Ваше рабочее пространство, офлайн.", "nav_workspace": "Рабочее пространство", "nav_compare": "Сравнить", "nav_merge": "Объединить", "nav_inspect": "Проверить", "home_recent": "Ваши последние сравнения", "home_title": "Рабочее пространство Kavline", "home_search": "Поиск в Kavline...", "home_subtitle": "Выберите, что хотите сделать - сравнить, объединить или заглянуть внутрь файла. Ничего не покидает ваш компьютер.", "stat_sessions": "Сеансы", "stat_files": "Сравненные файлы", "stat_offline": "100% офлайн", "home_what": "Что вы хотите сделать?", "sec_compare": "Сравнить - что изменилось?", "sec_merge": "Объединить и синхронизировать - собрать всё вместе", "sec_inspect": "Проверить и изменить - заглянуть внутрь", "language": "Язык", "card_titles": ["Сравнить файлы", "Сравнить папки", "Сравнить таблицы", "Сравнить изображения", "Объединить текст", "Объединить папки", "Синхронизировать папки", "Редактировать текст", "Сырые данные", "О песне", "О файле", "Настройки Windows"], "card_descs": ["Два файла рядом", "Две папки, все файлы", "Excel / CSV, строка за строкой", "Изображения - размер, формат, содержимое", "Оригинал + обе версии, показывает различия", "Две папки в одну, безопасно", "В одну сторону: источник → цель", "Откройте файл и измените его", "Посмотрите, что на самом деле внутри файла", "О песне: название, исполнитель, альбом", "Версия, размер, дата, содержимое", "Сравнить две настройки Windows"], "open": "Открыть →", "next_diff": "▼ След. отличие", "prev_diff": "▲ Пред. отличие", "copy_block": "Копировать блок →", "copy_block_rev": "← Копировать блок", "save_left": "Сохранить левый", "save_right": "Сохранить правый", "cmp_status_only_left": "ТОЛЬКО СЛЕВА", "cmp_status_only_right": "ТОЛЬКО СПРАВА", "cmp_status_diff_size": "РАЗНЫЙ РАЗМЕР", "cmp_status_same_size_no_hash": "РАЗМЕР СОВПАДАЕТ - БЕЗ ХЕША (>50МБ)", "cmp_status_same": "СОВПАДАЕТ", "cmp_status_hash_failed": "ОШИБКА ХЕША", "cmp_status_diff_content": "РАЗНОЕ СОДЕРЖИМОЕ", "cmp_col_file": "Файл", "cmp_col_status": "Статус", "cmp_col_left": "Слева", "cmp_col_right": "Справа", "copy_block_nearest": "Курсор не на отличии - скопирован ближайший блок (строки {a}-{b})", "copy_block_done": "Блок скопирован слева направо (можно отменить)", "copy_block_done_rl": "Блок скопирован справа налево (можно отменить)", "copy_block_left_only": "Блок есть только слева - нечего копировать справа", "save_left_no_path": "Нет левого файла для сохранения", "save_right_no_path": "Нет правого файла для сохранения", "save_left_ask_title": "Сохранить левый?", "save_right_ask_title": "Сохранить правый?", "save_left_ask": "Сохранить левую сторону в {path}?\nСначала будет создана резервная копия.", "save_right_ask": "Сохранить правую сторону в {path}?\nСначала будет создана резервная копия.", "save_left_done": "Левый сохранён в {path} (создана резервная копия)", "save_right_done": "Правый сохранён в {path} (создана резервная копия)", "copy_block_not_file": "Эта панель не показывает файлы - здесь нечего копировать.", "save_blocked_not_text": "Нельзя сохранить файл этого типа здесь - сохранение разрушит его форматирование. Откройте его в его приложении.", "save_blocked_truncated": "Файл усечён в предпросмотре - сохранение заблокировано, чтобы не обрезать его молча.", "save_blocked_not_file": "Эта панель не показывает файл - здесь нечего сохранять.", "save_utf8_ask_title": "Сохранить в UTF-8?", "save_utf8_ask": "Этот файл в кодировке {enc}, которая не может содержать некоторые символы (например, иврит).\nСохранить его в UTF-8 вместо этого? Сам файл останется нетронутым.", "save_kept_original": "Не сохранено - файл не изменён.", "save_blocked_binary": "Этот файл выглядит бинарным (по содержимому) - сохранение здесь повредит его. Откройте его в его приложении.", "save_mixed_nl": "Предупреждение: в этом файле смешаны стили конца строки. Сохранение приведёт все строки к одному стилю.", "save_enc_title": "Кодировка", "save_enc_ask": "Некоторые символы нельзя сохранить в {enc}.\nСохранить этот файл в UTF-8 вместо этого?", "save_cancelled": "Сохранение отменено - файл не изменён", "save_mixed_title": "Смешанные концы строк", "backup_failed": "Резервная копия не создана - файл не изменён", "folders_overlap": "Папки перекрываются (одна содержит другую). Выберите две отдельные папки.", "scan_incomplete": "Сканирование папки неполное - слияние/синхронизация отклонены. Некоторые файлы могут отсутствовать или не читаться.", "merge_blocked_truncated": "Слияние заблокировано: один из файлов обрезан в предпросмотре (более 20 000 строк). Сначала откройте полные файлы.", "dlg_save": "Сохранить", "dlg_discard": "Отбросить", "dlg_cancel": "Отмена", "edit_open_dirty_ask": "Сохранить изменения перед открытием другого файла?", "cmp_scan_errors": " | Некоторые записи не удалось прочитать", "cmp_no_pillow": "[Сравнение пикселей пропущено: Pillow не установлена - pip install Pillow]", "cmp_pixel_failed": "[Сравнение пикселей не удалось: {e}]", "reg_enum_error": "[Не удалось перечислить значения {path}: {e}]"},
}

# Home-screen strings. Merged into LOCALES below so apply_language() can reach
# every Home label. (Kept separate from the one-line LOCALES dicts for readability.)
HOME_STRINGS = {
 "en": {"home_tagline": "Your workspace, offline.", "nav_workspace": "Workspace", "nav_compare": "Compare", "nav_merge": "Merge", "nav_inspect": "Inspect", "home_recent": "Your recent comparisons", "home_title": "Kavline Workspace", "home_search": "Search Kavline...", "home_subtitle": "Pick what you want to do - compare, merge, or look inside a file. Nothing leaves your computer.", "stat_sessions": "Sessions", "stat_files": "Files Compared", "stat_offline": "100% Offline", "home_what": "What do you want to do?", "sec_compare": "Compare - what changed?", "sec_merge": "Merge & Sync - bring things together", "sec_inspect": "Inspect & Edit - look inside", "language": "Language",
  "card_titles": ["Compare Files", "Compare Folders", "Compare Tables", "Compare Pictures", "Merge Text", "Merge Folders", "Sync Folders", "Edit Text", "Raw View", "Song Info", "File Info", "Windows Settings"],
  "card_descs": ["Two files, side by side", "Two folders, every file", "Excel / CSV, row by row", "Images - size, format, content", "Original + both versions, shows disagreements", "Two folders into one, safely", "One-way: source \u2192 target", "Open one file and edit it", "See what's really inside the file", "Song info: title, artist, album", "Version, size, date, content", "Compare two Windows settings"],
  "open": "Open \u2192", "translate_help": "Type your translation in the right column. Save creates a file the developer can add to the app.", "translate_save": "Save translation", "translate_reset": "Reset to built-in", "yes": "Yes", "no": "No", "reset_list": "\u21ba Reset List", "reset_view": "\u21ba Reset", "reset_confirm": "Delete the list and reset the counters?", "reset_view_confirm": "Clear the current comparison?", "reset_done": "List deleted - counters reset"},
 "he": {"home_tagline": "\u05d4\u05e1\u05d1\u05d9\u05d1\u05d4 \u05e9\u05dc\u05da, \u05dc\u05d0 \u05de\u05e7\u05d5\u05d5\u05df.", "nav_workspace": "\u05e1\u05d1\u05d9\u05d1\u05ea \u05e2\u05d1\u05d5\u05d3\u05d4", "nav_compare": "\u05d4\u05e9\u05d5\u05d5\u05d0\u05d4", "nav_merge": "\u05de\u05d9\u05d6\u05d5\u05d2", "nav_inspect": "\u05d1\u05d3\u05d9\u05e7\u05d4", "home_recent": "\u05d4\u05d4\u05e9\u05d5\u05d5\u05d0\u05ea \u05d4\u05d0\u05d7\u05e8\u05d5\u05e0\u05d5\u05ea \u05e9\u05dc\u05da", "home_title": "\u05e1\u05d1\u05d9\u05d1\u05ea \u05d4\u05e2\u05d1\u05d5\u05d3\u05d4 \u05e9\u05dc Kavline", "home_search": "\u05d7\u05d9\u05e4\u05d5\u05e9...", "home_subtitle": "\u05d1\u05d7\u05e8 \u05de\u05d4 \u05d0\u05ea\u05d4 \u05e8\u05d5\u05e6\u05d4 \u05dc\u05e2\u05e9\u05d5\u05ea - \u05dc\u05d4\u05e9\u05d5\u05d5\u05ea, \u05dc\u05de\u05d6\u05d2, \u05d0\u05d5 \u05dc\u05d4\u05e1\u05ea\u05db\u05dc \u05d1\u05ea\u05d5\u05da \u05e7\u05d5\u05d1\u05e5. \u05e9\u05d5\u05dd \u05d3\u05d1\u05e8 \u05dc\u05d0 \u05d9\u05d5\u05e6\u05d0 \u05de\u05d4\u05de\u05d7\u05e9\u05d1.", "stat_sessions": "\u05d4\u05e4\u05e2\u05dc\u05d5\u05ea", "stat_files": "\u05e7\u05d1\u05e6\u05d9\u05dd \u05e9\u05d4\u05d5\u05e9\u05d5\u05d5", "stat_offline": "100% \u05dc\u05d0 \u05de\u05e7\u05d5\u05d5\u05df", "home_what": "\u05de\u05d4 \u05d1\u05e8\u05e6\u05d5\u05e0\u05da \u05dc\u05e2\u05e9\u05d5\u05ea?", "sec_compare": "\u05d4\u05e9\u05d5\u05d5\u05d0\u05d4 - \u05de\u05d4 \u05d4\u05e9\u05ea\u05e0\u05d4?", "sec_merge": "\u05de\u05d9\u05d6\u05d5\u05d2 \u05d5\u05e1\u05e0\u05db\u05e8\u05d5\u05df - \u05dc\u05d7\u05d1\u05e8 \u05d3\u05d1\u05e8\u05d9\u05dd \u05d9\u05d7\u05d3", "sec_inspect": "\u05d1\u05d3\u05d9\u05e7\u05d4 \u05d5\u05e2\u05e8\u05d9\u05db\u05d4 - \u05dc\u05d4\u05e1\u05ea\u05db\u05dc \u05e4\u05e0\u05d9\u05de\u05d4", "language": "\u05e9\u05e4\u05d4",
  "card_titles": ["\u05d4\u05e9\u05d5\u05d5\u05d0\u05ea \u05e7\u05d1\u05e6\u05d9\u05dd", "\u05d4\u05e9\u05d5\u05d5\u05d0\u05ea \u05ea\u05d9\u05e7\u05d9\u05d5\u05ea", "\u05d4\u05e9\u05d5\u05d5\u05d0\u05ea \u05d8\u05d1\u05dc\u05d0\u05d5\u05ea", "\u05d4\u05e9\u05d5\u05d5\u05d0\u05ea \u05ea\u05de\u05d5\u05e0\u05d5\u05ea", "\u05de\u05d9\u05d6\u05d5\u05d2 \u05d8\u05e7\u05e1\u05d8", "\u05de\u05d9\u05d6\u05d5\u05d2 \u05ea\u05d9\u05e7\u05d9\u05d5\u05ea", "\u05e1\u05e0\u05db\u05e8\u05d5\u05df \u05ea\u05d9\u05e7\u05d9\u05d5\u05ea", "\u05e2\u05e8\u05d9\u05db\u05ea \u05d8\u05e7\u05e1\u05d8", "\u05ea\u05e6\u05d5\u05d2\u05d4 \u05d2\u05d5\u05dc\u05de\u05d9\u05ea", "\u05e4\u05e8\u05d8\u05d9 \u05e9\u05d9\u05e8", "\u05de\u05d9\u05d3\u05e2 \u05e2\u05dc \u05e7\u05d5\u05d1\u05e5", "\u05d4\u05d2\u05d3\u05e8\u05d5\u05ea Windows"],
  "card_descs": ["\u05e9\u05e0\u05d9 \u05e7\u05d1\u05e6\u05d9\u05dd, \u05d6\u05d4 \u05dc\u05e6\u05d3 \u05d6\u05d4", "\u05e9\u05ea\u05d9 \u05ea\u05d9\u05e7\u05d9\u05d5\u05ea, \u05db\u05dc \u05d4\u05e7\u05d1\u05e6\u05d9\u05dd", "\u05d0\u05e7\u05e1\u05dc / CSV, \u05e9\u05d5\u05e8\u05d4 \u05d0\u05d7\u05e8 \u05e9\u05d5\u05e8\u05d4", "\u05ea\u05de\u05d5\u05e0\u05d5\u05ea - \u05d2\u05d5\u05d3\u05dc, \u05e4\u05d5\u05e8\u05de\u05d8, \u05ea\u05d5\u05db\u05df", "\u05de\u05e7\u05d5\u05e8 + \u05e9\u05ea\u05d9 \u05d4\u05d2\u05e8\u05e1\u05d0\u05d5\u05ea, \u05de\u05e8\u05d0\u05d4 \u05d0\u05d9\u05e4\u05d4 \u05d4\u05df \u05e9\u05d5\u05e0\u05d5\u05ea", "\u05e9\u05ea\u05d9 \u05ea\u05d9\u05e7\u05d9\u05d5\u05ea \u05dc\u05d0\u05d7\u05ea, \u05d1\u05d1\u05d8\u05d7\u05d4", "\u05d7\u05d3-\u05db\u05d9\u05d5\u05d5\u05e0\u05d9: \u05de\u05e7\u05d5\u05e8 \u2190 \u05d9\u05e2\u05d3", "\u05e4\u05ea\u05d7 \u05e7\u05d5\u05d1\u05e5 \u05d0\u05d7\u05d3 \u05d5\u05e2\u05e8\u05d5\u05da \u05d0\u05d5\u05ea\u05d5", "\u05e8\u05d0\u05d4 \u05de\u05d4 \u05d1\u05d0\u05de\u05ea \u05d9\u05e9 \u05d1\u05ea\u05d5\u05da \u05d4\u05e7\u05d5\u05d1\u05e5", "\u05e4\u05e8\u05d8\u05d9 \u05e9\u05d9\u05e8: \u05db\u05d5\u05ea\u05e8\u05ea, \u05d0\u05de\u05df, \u05d0\u05dc\u05d1\u05d5\u05dd", "\u05d2\u05e8\u05e1\u05d4, \u05d2\u05d5\u05d3\u05dc, \u05ea\u05d0\u05e8\u05d9\u05da, \u05ea\u05d5\u05db\u05df", "\u05e9\u05e0\u05d9 \u05de\u05e4\u05ea\u05d7\u05d9 \u05e8\u05d9\u05e9\u05d5\u05dd (Windows)"],
  "open": "\u05e4\u05ea\u05d7 \u2190", "translate_help": "כתבו את התרגום בעמודה הימנית. השמירה יוצרת קובץ שהמפתח יכול להוסיף לאפליקציה.", "translate_save": "\u05e9\u05de\u05d5\u05e8 \u05ea\u05e8\u05d2\u05d5\u05dd", "translate_reset": "\u05d7\u05d6\u05d5\u05e8 \u05dc\u05d1\u05e8\u05d9\u05e8\u05ea \u05d4\u05de\u05d7\u05d3\u05dc", "yes": "\u05db\u05df", "no": "\u05dc\u05d0", "reset_list": "\u21ba \u05d0\u05d9\u05e4\u05d5\u05e1 \u05e8\u05e9\u05d9\u05de\u05d4", "reset_view": "\u21ba \u05d0\u05d9\u05e4\u05d5\u05e1", "reset_confirm": "\u05dc\u05de\u05d7\u05d5\u05e7 \u05d0\u05ea \u05d4\u05e8\u05e9\u05d9\u05de\u05d4 \u05d5\u05dc\u05d0\u05e4\u05e1 \u05d0\u05ea \u05d4\u05de\u05d5\u05e0\u05d9\u05dd?", "reset_view_confirm": "\u05dc\u05e0\u05e7\u05d5\u05ea \u05d0\u05ea \u05d4\u05d4\u05e9\u05d5\u05d5\u05d0\u05d4 \u05d4\u05e0\u05d5\u05db\u05d7\u05d9\u05ea?", "reset_done": "\u05d4\u05e8\u05e9\u05d9\u05de\u05d4 \u05e0\u05de\u05d7\u05e7\u05d4 - \u05d4\u05de\u05d5\u05e0\u05d9\u05dd \u05d0\u05d5\u05e4\u05e1\u05d5"},
 "de": {"home_tagline": "Dein Arbeitsbereich, offline.", "nav_workspace": "Arbeitsbereich", "nav_compare": "Vergleichen", "nav_merge": "Zusammenf\u00fchren", "nav_inspect": "Pr\u00fcfen", "home_recent": "Deine letzten Vergleiche", "home_title": "Kavline Arbeitsbereich", "home_search": "Kavline durchsuchen...", "home_subtitle": "W\u00e4hle, was du tun m\u00f6chtest - vergleichen, zusammenf\u00fchren oder in eine Datei hineinschauen. Nichts verl\u00e4sst deinen Computer.", "stat_sessions": "Sitzungen", "stat_files": "Verglichene Dateien", "stat_offline": "100% Offline", "home_what": "Was m\u00f6chtest du tun?", "sec_compare": "Vergleichen - was hat sich ge\u00e4ndert?", "sec_merge": "Zusammenf\u00fchren & Sync - Dinge zusammenbringen", "sec_inspect": "Pr\u00fcfen & Bearbeiten - hineinschauen", "language": "Sprache",
  "card_titles": ["Dateien vergleichen", "Ordner vergleichen", "Tabellen vergleichen", "Bilder vergleichen", "Text zusammenf\u00fchren", "Ordner zusammenf\u00fchren", "Ordner synchronisieren", "Text bearbeiten", "Rohdaten-Ansicht", "Song-Infos", "Datei-Info", "Windows-Einstellungen"],
  "card_descs": ["Zwei Dateien, nebeneinander", "Zwei Ordner, alle Dateien", "Excel / CSV, Zeile f\u00fcr Zeile", "Bilder - Gr\u00f6\u00dfe, Format, Inhalt", "Original + beide Versionen, zeigt Unterschiede", "Zwei Ordner zu einem, sicher", "Einweg: Quelle \u2192 Ziel", "Eine Datei \u00f6ffnen und bearbeiten", "Sehen, was wirklich in der Datei steckt", "Song-Infos: Titel, K\u00fcnstler, Album", "Version, Gr\u00f6\u00dfe, Datum, Inhalt", "Zwei Windows-Einstellungen vergleichen"],
  "open": "\u00d6ffnen \u2192", "translate_help": "Tippen Sie Ihre Übersetzung in die rechte Spalte. Speichern erstellt eine Datei, die der Entwickler zur App hinzufügen kann.", "translate_save": "\u00dcbersetzung speichern", "translate_reset": "Auf Standard zur\u00fccksetzen", "yes": "Ja", "no": "Nein", "reset_list": "\u21ba Liste zur\u00fccksetzen", "reset_view": "\u21ba Zur\u00fccksetzen", "reset_confirm": "Liste l\u00f6schen und Z\u00e4hler zur\u00fccksetzen?", "reset_view_confirm": "Aktuellen Vergleich l\u00f6schen?", "reset_done": "Liste gel\u00f6scht - Z\u00e4hler zur\u00fcckgesetzt"},
 "fr": {"home_tagline": "Ton espace de travail, hors ligne.", "nav_workspace": "Espace de travail", "nav_compare": "Comparer", "nav_merge": "Fusionner", "nav_inspect": "Inspecter", "home_recent": "Tes derni\u00e8res comparaisons", "home_title": "Espace de travail Kavline", "home_search": "Rechercher dans Kavline...", "home_subtitle": "Choisis ce que tu veux faire - comparer, fusionner ou regarder dans un fichier. Rien ne quitte ton ordinateur.", "stat_sessions": "Sessions", "stat_files": "Fichiers compar\u00e9s", "stat_offline": "100% Hors ligne", "home_what": "Que veux-tu faire ?", "sec_compare": "Comparer - qu'est-ce qui a chang\u00e9 ?", "sec_merge": "Fusionner & Sync - rassembler les choses", "sec_inspect": "Inspecter & Modifier - regarder \u00e0 l'int\u00e9rieur", "language": "Langue",
  "card_titles": ["Comparer des fichiers", "Comparer des dossiers", "Comparer des tableaux", "Comparer des images", "Fusionner du texte", "Fusionner des dossiers", "Synchroniser des dossiers", "Modifier du texte", "Vue brute", "Infos chanson", "Infos fichier", "Param\u00e8tres Windows"],
  "card_descs": ["Deux fichiers, c\u00f4te \u00e0 c\u00f4te", "Deux dossiers, tous les fichiers", "Excel / CSV, ligne par ligne", "Images - taille, format, contenu", "Original + les deux versions, montre les différences", "Deux dossiers en un, en s\u00e9curit\u00e9", "Un sens : source \u2192 cible", "Ouvrir un fichier et le modifier", "Voir ce qu'il y a vraiment dans le fichier", "Infos chanson : titre, artiste, album", "Version, taille, date, contenu", "Comparer deux param\u00e8tres Windows"],
  "open": "Ouvrir \u2192", "translate_help": "Tapez votre traduction dans la colonne de droite. Enregistrer crée un fichier que le développeur peut ajouter à l'app.", "translate_save": "Enregistrer la traduction", "translate_reset": "R\u00e9initialiser", "yes": "Oui", "no": "Non", "reset_list": "\u21ba R\u00e9initialiser la liste", "reset_view": "\u21ba R\u00e9initialiser", "reset_confirm": "Supprimer la liste et r\u00e9initialiser les compteurs ?", "reset_view_confirm": "Effacer la comparaison actuelle ?", "reset_done": "Liste supprim\u00e9e - compteurs r\u00e9initialis\u00e9s"},
 "ar": {"home_tagline": "\u0645\u0633\u0627\u062d\u0629 \u0639\u0645\u0644\u0643\u060c \u062f\u0648\u0646 \u0627\u062a\u0635\u0627\u0644.", "nav_workspace": "\u0645\u0633\u0627\u062d\u0629 \u0627\u0644\u0639\u0645\u0644", "nav_compare": "\u0645\u0642\u0627\u0631\u0646\u0629", "nav_merge": "\u062f\u0645\u062c", "nav_inspect": "\u0641\u062d\u0635", "home_recent": "\u0645\u0642\u0627\u0631\u0646\u0627\u062a\u0643 \u0627\u0644\u0623\u062e\u064a\u0631\u0629", "home_title": "\u0645\u0633\u0627\u062d\u0629 \u0639\u0645\u0644 Kavline", "home_search": "\u0628\u062d\u062b...", "home_subtitle": "\u0627\u062e\u062a\u0631 \u0645\u0627 \u062a\u0631\u064a\u062f \u0641\u0639\u0644\u0647 - \u0645\u0642\u0627\u0631\u0646\u0629 \u0623\u0648 \u062f\u0645\u062c \u0623\u0648 \u0627\u0644\u0646\u0638\u0631 \u062f\u0627\u062e\u0644 \u0645\u0644\u0641. \u0644\u0627 \u0634\u064a\u0621 \u064a\u063a\u0627\u062f\u0631 \u062c\u0647\u0627\u0632\u0643.", "stat_sessions": "\u0627\u0644\u062c\u0644\u0633\u0627\u062a", "stat_files": "\u0627\u0644\u0645\u0644\u0641\u0627\u062a \u0627\u0644\u0645\u0642\u0627\u0631\u0646\u0629", "stat_offline": "100% \u062f\u0648\u0646 \u0627\u062a\u0635\u0627\u0644", "home_what": "\u0645\u0627\u0630\u0627 \u062a\u0631\u064a\u062f \u0623\u0646 \u062a\u0641\u0639\u0644\u061f", "sec_compare": "\u0645\u0642\u0627\u0631\u0646\u0629 - \u0645\u0627 \u0627\u0644\u0630\u064a \u062a\u063a\u064a\u0651\u0631\u061f", "sec_merge": "\u062f\u0645\u062c \u0648\u0645\u0632\u0627\u0645\u0646\u0629 - \u062c\u0645\u0639 \u0627\u0644\u0623\u0634\u064a\u0627\u0621 \u0645\u0639\u064b\u0627", "sec_inspect": "\u0641\u062d\u0635 \u0648\u062a\u062d\u0631\u064a\u0631 - \u0627\u0644\u0646\u0638\u0631 \u0628\u0627\u0644\u062f\u0627\u062e\u0644", "language": "\u0627\u0644\u0644\u063a\u0629",
  "card_titles": ["\u0645\u0642\u0627\u0631\u0646\u0629 \u0627\u0644\u0645\u0644\u0641\u0627\u062a", "\u0645\u0642\u0627\u0631\u0646\u0629 \u0627\u0644\u0645\u062c\u0644\u062f\u0627\u062a", "\u0645\u0642\u0627\u0631\u0646\u0629 \u0627\u0644\u062c\u062f\u0627\u0648\u0644", "\u0645\u0642\u0627\u0631\u0646\u0629 \u0627\u0644\u0635\u0648\u0631", "\u062f\u0645\u062c \u0627\u0644\u0646\u0635", "\u062f\u0645\u062c \u0627\u0644\u0645\u062c\u0644\u062f\u0627\u062a", "\u0645\u0632\u0627\u0645\u0646\u0629 \u0627\u0644\u0645\u062c\u0644\u062f\u0627\u062a", "\u062a\u062d\u0631\u064a\u0631 \u0627\u0644\u0646\u0635", "\u0639\u0631\u0636 \u062e\u0627\u0645", "\u0645\u0639\u0644\u0648\u0645\u0627\u062a \u0627\u0644\u0623\u063a\u0646\u064a\u0629", "\u0645\u0639\u0644\u0648\u0645\u0627\u062a \u0627\u0644\u0645\u0644\u0641", "\u0625\u0639\u062f\u0627\u062f\u0627\u062a Windows"],
  "card_descs": ["\u0645\u0644\u0641\u0627\u0646\u060c \u062c\u0646\u0628\u064b\u0627 \u0625\u0644\u0649 \u062c\u0646\u0628", "\u0645\u062c\u0644\u062f\u0627\u0646\u060c \u0643\u0644 \u0627\u0644\u0645\u0644\u0641\u0627\u062a", "Excel / CSV\u060c \u0635\u0641\u064b\u0627 \u0635\u0641\u064b\u0627", "\u0627\u0644\u0635\u0648\u0631 - \u0627\u0644\u062d\u062c\u0645\u060c \u0627\u0644\u0635\u064a\u063a\u0629\u060c \u0627\u0644\u0645\u062d\u062a\u0648\u0649", "\u0627\u0644\u0623\u0635\u0644 + \u0627\u0644\u0646\u0633\u062e\u062a\u0627\u0646\u060c \u064a\u0638\u0647\u0631 \u0627\u0644\u0627\u062e\u062a\u0644\u0627\u0641\u0627\u062a", "\u0645\u062c\u0644\u062f\u0627\u0646 \u0641\u064a \u0648\u0627\u062d\u062f\u060c \u0628\u0623\u0645\u0627\u0646", "\u0627\u062a\u062c\u0627\u0647 \u0648\u0627\u062d\u062f: \u0627\u0644\u0645\u0635\u062f\u0631 \u2190 \u0627\u0644\u0647\u062f\u0641", "\u0627\u0641\u062a\u062d \u0645\u0644\u0641\u064b\u0627 \u0648\u0627\u062d\u062f\u064b\u0627 \u0648\u062d\u0631\u0651\u0631\u0647", "\u0631\u0624\u064a\u0629 \u0645\u0627 \u064a\u0648\u062c\u062f \u0641\u0639\u0644\u0627\u064b \u062f\u0627\u062e\u0644 \u0627\u0644\u0645\u0644\u0641", "\u0645\u0639\u0644\u0648\u0645\u0627\u062a \u0627\u0644\u0623\u063a\u0646\u064a\u0629: \u0627\u0644\u0639\u0646\u0648\u0627\u0646\u060c \u0627\u0644\u0641\u0646\u0627\u0646\u060c \u0627\u0644\u0623\u0644\u0628\u0648\u0645", "\u0627\u0644\u0625\u0635\u062f\u0627\u0631\u060c \u0627\u0644\u062d\u062c\u0645\u060c \u0627\u0644\u062a\u0627\u0631\u064a\u062e\u060c \u0627\u0644\u0645\u062d\u062a\u0648\u0649", "\u0645\u0642\u0627\u0631\u0646\u0629 \u0625\u0639\u062f\u0627\u062f\u064a\u0646 \u0645\u0646 \u0625\u0639\u062f\u0627\u062f\u0627\u062a Windows"],
  "open": "\u0641\u062a\u062d \u2190", "translate_help": "اكتب ترجمتك في العمود الأيمن. الحفظ ينشئ ملفًا يمكن للمطور إضافته إلى التطبيق.", "translate_save": "\u062d\u0641\u0638 \u0627\u0644\u062a\u0631\u062c\u0645\u0629", "translate_reset": "\u0627\u0644\u0639\u0648\u062f\u0629 \u0644\u0644\u0627\u0641\u062a\u0631\u0627\u0636\u064a", "yes": "\u0646\u0639\u0645", "no": "\u0644\u0627", "reset_list": "\u21ba \u0625\u0639\u0627\u062f\u0629 \u062a\u0639\u064a\u064a\u0646 \u0627\u0644\u0642\u0627\u0626\u0645\u0629", "reset_view": "\u21ba \u0625\u0639\u0627\u062f\u0629 \u062a\u0639\u064a\u064a\u0646", "reset_confirm": "\u062d\u0630\u0641 \u0627\u0644\u0642\u0627\u0626\u0645\u0629 \u0648\u0625\u0639\u0627\u062f\u0629 \u062a\u0639\u064a\u064a\u0646 \u0627\u0644\u0639\u062f\u0651\u0627\u062f\u0627\u062a\u061f", "reset_view_confirm": "\u0645\u0633\u062d \u0627\u0644\u0645\u0642\u0627\u0631\u0646\u0629 \u0627\u0644\u062d\u0627\u0644\u064a\u0629\u061f", "reset_done": "\u062a\u0645 \u062d\u0630\u0641 \u0627\u0644\u0642\u0627\u0626\u0645\u0629 - \u0648\u062a\u0645\u062a \u0625\u0639\u0627\u062f\u0629 \u062a\u0639\u064a\u064a\u0646 \u0627\u0644\u0639\u062f\u0651\u0627\u062f\u0627\u062a"},
 "es": {"home_tagline": "Tu espacio de trabajo, sin conexi\u00f3n.", "nav_workspace": "Espacio de trabajo", "nav_compare": "Comparar", "nav_merge": "Fusionar", "nav_inspect": "Revisar", "home_recent": "Tus \u00faltimas comparaciones", "home_title": "Espacio de trabajo de Kavline", "home_search": "Buscar en Kavline...", "home_subtitle": "Elige qu\u00e9 quieres hacer - comparar, fusionar o mirar dentro de un archivo. Nada sale de tu equipo.", "stat_sessions": "Sesiones", "stat_files": "Archivos comparados", "stat_offline": "100% sin conexi\u00f3n", "home_what": "\u00bfQu\u00e9 quieres hacer?", "sec_compare": "Comparar - \u00bfqu\u00e9 cambi\u00f3?", "sec_merge": "Fusionar y sincronizar - juntar cosas", "sec_inspect": "Revisar y editar - mirar dentro", "language": "Idioma", "card_titles": ["Comparar archivos", "Comparar carpetas", "Comparar tablas", "Comparar im\u00e1genes", "Fusionar texto", "Fusionar carpetas", "Sincronizar carpetas", "Editar texto", "Vista sin procesar", "Info de la canci\u00f3n", "Info del archivo", "Ajustes de Windows"], "card_descs": ["Dos archivos, lado a lado", "Dos carpetas, todos los archivos", "Excel / CSV, fila por fila", "Im\u00e1genes - tama\u00f1o, formato, contenido", "Original + las dos versiones, muestra las diferencias", "Dos carpetas en una, con seguridad", "Un solo sentido: origen \u2192 destino", "Abre un archivo y ed\u00edtalo", "Mira lo que hay de verdad dentro del archivo", "Info de la canci\u00f3n: t\u00edtulo, artista, \u00e1lbum", "Versi\u00f3n, tama\u00f1o, fecha, contenido", "Comparar dos ajustes de Windows"], "open": "Abrir \u2192", "translate_help": "Escribe tu traducción en la columna derecha. Guardar crea un archivo que el desarrollador puede añadir a la app.", "translate_save": "Guardar traducci\u00f3n", "translate_reset": "Volver al texto original", "yes": "S\u00ed", "no": "No", "reset_list": "\u21ba Restablecer lista", "reset_view": "\u21ba Restablecer", "reset_confirm": "\u00bfEliminar la lista y restablecer los contadores?", "reset_view_confirm": "\u00bfBorrar la comparaci\u00f3n actual?", "reset_done": "Lista eliminada - contadores restablecidos"},
 "pt": {"home_tagline": "Seu espa\u00e7o de trabalho, sem internet.", "nav_workspace": "Espa\u00e7o de trabalho", "nav_compare": "Comparar", "nav_merge": "Mesclar", "nav_inspect": "Verificar", "home_recent": "Suas \u00faltimas compara\u00e7\u00f5es", "home_title": "Espa\u00e7o de trabalho do Kavline", "home_search": "Pesquisar no Kavline...", "home_subtitle": "Escolha o que voc\u00ea quer fazer - comparar, mesclar ou olhar dentro de um arquivo. Nada sai do seu computador.", "stat_sessions": "Sess\u00f5es", "stat_files": "Arquivos comparados", "stat_offline": "100% sem internet", "home_what": "O que voc\u00ea quer fazer?", "sec_compare": "Comparar - o que mudou?", "sec_merge": "Mesclar e sincronizar - juntar as coisas", "sec_inspect": "Verificar e editar - olhar por dentro", "language": "Idioma", "card_titles": ["Comparar arquivos", "Comparar pastas", "Comparar tabelas", "Comparar imagens", "Mesclar texto", "Mesclar pastas", "Sincronizar pastas", "Editar texto", "Visualiza\u00e7\u00e3o bruta", "Info da m\u00fasica", "Info do arquivo", "Configura\u00e7\u00f5es do Windows"], "card_descs": ["Dois arquivos, lado a lado", "Duas pastas, todos os arquivos", "Excel / CSV, linha por linha", "Imagens - tamanho, formato, conte\u00fado", "Original + as duas vers\u00f5es, mostra as diferen\u00e7as", "Duas pastas em uma, com seguran\u00e7a", "Um s\u00f3 sentido: origem \u2192 destino", "Abra um arquivo e edite", "Veja o que h\u00e1 de verdade dentro do arquivo", "Info da m\u00fasica: t\u00edtulo, artista, \u00e1lbum", "Vers\u00e3o, tamanho, data, conte\u00fado", "Comparar duas configura\u00e7\u00f5es do Windows"], "open": "Abrir \u2192", "translate_help": "Escreva a sua tradução na coluna da direita. Guardar cria um ficheiro que o desenvolvedor pode adicionar à app.", "translate_save": "Salvar tradu\u00e7\u00e3o", "translate_reset": "Voltar ao texto original", "yes": "Sim", "no": "N\u00e3o", "reset_list": "\u21ba Redefinir lista", "reset_view": "\u21ba Redefinir", "reset_confirm": "Excluir a lista e redefinir os contadores?", "reset_view_confirm": "Limpar a compara\u00e7\u00e3o atual?", "reset_done": "Lista exclu\u00edda - contadores redefinidos"},
 "it": {"home_tagline": "Il tuo spazio di lavoro, senza connessione.", "nav_workspace": "Spazio di lavoro", "nav_compare": "Confronta", "nav_merge": "Unisci", "nav_inspect": "Controlla", "home_recent": "I tuoi ultimi confronti", "home_title": "Spazio di lavoro di Kavline", "home_search": "Cerca in Kavline...", "home_subtitle": "Scegli cosa vuoi fare - confrontare, unire o guardare dentro un file. Niente lascia il tuo computer.", "stat_sessions": "Sessioni", "stat_files": "File confrontati", "stat_offline": "100% senza connessione", "home_what": "Cosa vuoi fare?", "sec_compare": "Confronta - cosa \u00e8 cambiato?", "sec_merge": "Unisci e sincronizza - metti insieme le cose", "sec_inspect": "Controlla e modifica - guarda dentro", "language": "Lingua", "card_titles": ["Confronta file", "Confronta cartelle", "Confronta tabelle", "Confronta immagini", "Unisci testo", "Unisci cartelle", "Sincronizza cartelle", "Modifica testo", "Vista grezza", "Info brano", "Info file", "Impostazioni Windows"], "card_descs": ["Due file, uno accanto all'altro", "Due cartelle, tutti i file", "Excel / CSV, riga per riga", "Immagini - dimensione, formato, contenuto", "Originale + le due versioni, mostra le differenze", "Due cartelle in una, in sicurezza", "Una sola direzione: origine \u2192 destinazione", "Apri un file e modificalo", "Guarda cosa c'\u00e8 davvero dentro il file", "Info brano: titolo, artista, album", "Versione, dimensione, data, contenuto", "Confronta due impostazioni Windows"], "open": "Apri \u2192", "translate_help": "Scrivi la traduzione nella colonna di destra. Salva crea un file che lo sviluppatore può aggiungere all'app.", "translate_save": "Salva traduzione", "translate_reset": "Torna al testo originale", "yes": "S\u00ec", "no": "No", "reset_list": "\u21ba Azzera elenco", "reset_view": "\u21ba Azzera", "reset_confirm": "Eliminare l\'elenco e reimpostare i contatori?", "reset_view_confirm": "Cancellare il confronto attuale?", "reset_done": "Elenco eliminato - contatori reimpostati"},
 "ru": {"home_tagline": "\u0412\u0430\u0448\u0435 \u0440\u0430\u0431\u043e\u0447\u0435\u0435 \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e, \u043e\u0444\u043b\u0430\u0439\u043d.", "nav_workspace": "\u0420\u0430\u0431\u043e\u0447\u0435\u0435 \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e", "nav_compare": "\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c", "nav_merge": "\u041e\u0431\u044a\u0435\u0434\u0438\u043d\u0438\u0442\u044c", "nav_inspect": "\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c", "home_recent": "\u0412\u0430\u0448\u0438 \u043f\u043e\u0441\u043b\u0435\u0434\u043d\u0438\u0435 \u0441\u0440\u0430\u0432\u043d\u0435\u043d\u0438\u044f", "home_title": "\u0420\u0430\u0431\u043e\u0447\u0435\u0435 \u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0441\u0442\u0432\u043e Kavline", "home_search": "\u041f\u043e\u0438\u0441\u043a \u0432 Kavline...", "home_subtitle": "\u0412\u044b\u0431\u0435\u0440\u0438\u0442\u0435, \u0447\u0442\u043e \u0445\u043e\u0442\u0438\u0442\u0435 \u0441\u0434\u0435\u043b\u0430\u0442\u044c - \u0441\u0440\u0430\u0432\u043d\u0438\u0442\u044c, \u043e\u0431\u044a\u0435\u0434\u0438\u043d\u0438\u0442\u044c \u0438\u043b\u0438 \u0437\u0430\u0433\u043b\u044f\u043d\u0443\u0442\u044c \u0432\u043d\u0443\u0442\u0440\u044c \u0444\u0430\u0439\u043b\u0430. \u041d\u0438\u0447\u0435\u0433\u043e \u043d\u0435 \u043f\u043e\u043a\u0438\u0434\u0430\u0435\u0442 \u0432\u0430\u0448 \u043a\u043e\u043c\u043f\u044c\u044e\u0442\u0435\u0440.", "stat_sessions": "\u0421\u0435\u0430\u043d\u0441\u044b", "stat_files": "\u0421\u0440\u0430\u0432\u043d\u0435\u043d\u043d\u044b\u0435 \u0444\u0430\u0439\u043b\u044b", "stat_offline": "100% \u043e\u0444\u043b\u0430\u0439\u043d", "home_what": "\u0427\u0442\u043e \u0432\u044b \u0445\u043e\u0442\u0438\u0442\u0435 \u0441\u0434\u0435\u043b\u0430\u0442\u044c?", "sec_compare": "\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c - \u0447\u0442\u043e \u0438\u0437\u043c\u0435\u043d\u0438\u043b\u043e\u0441\u044c?", "sec_merge": "\u041e\u0431\u044a\u0435\u0434\u0438\u043d\u0438\u0442\u044c \u0438 \u0441\u0438\u043d\u0445\u0440\u043e\u043d\u0438\u0437\u0438\u0440\u043e\u0432\u0430\u0442\u044c - \u0441\u043e\u0431\u0440\u0430\u0442\u044c \u0432\u0441\u0451 \u0432\u043c\u0435\u0441\u0442\u0435", "sec_inspect": "\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0438 \u0438\u0437\u043c\u0435\u043d\u0438\u0442\u044c - \u0437\u0430\u0433\u043b\u044f\u043d\u0443\u0442\u044c \u0432\u043d\u0443\u0442\u0440\u044c", "language": "\u042f\u0437\u044b\u043a", "card_titles": ["\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c \u0444\u0430\u0439\u043b\u044b", "\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c \u043f\u0430\u043f\u043a\u0438", "\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c \u0442\u0430\u0431\u043b\u0438\u0446\u044b", "\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c \u0438\u0437\u043e\u0431\u0440\u0430\u0436\u0435\u043d\u0438\u044f", "\u041e\u0431\u044a\u0435\u0434\u0438\u043d\u0438\u0442\u044c \u0442\u0435\u043a\u0441\u0442", "\u041e\u0431\u044a\u0435\u0434\u0438\u043d\u0438\u0442\u044c \u043f\u0430\u043f\u043a\u0438", "\u0421\u0438\u043d\u0445\u0440\u043e\u043d\u0438\u0437\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u043f\u0430\u043f\u043a\u0438", "\u0420\u0435\u0434\u0430\u043a\u0442\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0442\u0435\u043a\u0441\u0442", "\u0421\u044b\u0440\u044b\u0435 \u0434\u0430\u043d\u043d\u044b\u0435", "\u041e \u043f\u0435\u0441\u043d\u0435", "\u041e \u0444\u0430\u0439\u043b\u0435", "\u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438 Windows"], "card_descs": ["\u0414\u0432\u0430 \u0444\u0430\u0439\u043b\u0430 \u0440\u044f\u0434\u043e\u043c", "\u0414\u0432\u0435 \u043f\u0430\u043f\u043a\u0438, \u0432\u0441\u0435 \u0444\u0430\u0439\u043b\u044b", "Excel / CSV, \u0441\u0442\u0440\u043e\u043a\u0430 \u0437\u0430 \u0441\u0442\u0440\u043e\u043a\u043e\u0439", "\u0418\u0437\u043e\u0431\u0440\u0430\u0436\u0435\u043d\u0438\u044f - \u0440\u0430\u0437\u043c\u0435\u0440, \u0444\u043e\u0440\u043c\u0430\u0442, \u0441\u043e\u0434\u0435\u0440\u0436\u0438\u043c\u043e\u0435", "\u041e\u0440\u0438\u0433\u0438\u043d\u0430\u043b + \u043e\u0431\u0435 \u0432\u0435\u0440\u0441\u0438\u0438, \u043f\u043e\u043a\u0430\u0437\u044b\u0432\u0430\u0435\u0442 \u0440\u0430\u0437\u043b\u0438\u0447\u0438\u044f", "\u0414\u0432\u0435 \u043f\u0430\u043f\u043a\u0438 \u0432 \u043e\u0434\u043d\u0443, \u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u043e", "\u0412 \u043e\u0434\u043d\u0443 \u0441\u0442\u043e\u0440\u043e\u043d\u0443: \u0438\u0441\u0442\u043e\u0447\u043d\u0438\u043a \u2192 \u0446\u0435\u043b\u044c", "\u041e\u0442\u043a\u0440\u043e\u0439\u0442\u0435 \u0444\u0430\u0439\u043b \u0438 \u0438\u0437\u043c\u0435\u043d\u0438\u0442\u0435 \u0435\u0433\u043e", "\u041f\u043e\u0441\u043c\u043e\u0442\u0440\u0438\u0442\u0435, \u0447\u0442\u043e \u043d\u0430 \u0441\u0430\u043c\u043e\u043c \u0434\u0435\u043b\u0435 \u0432\u043d\u0443\u0442\u0440\u0438 \u0444\u0430\u0439\u043b\u0430", "\u041e \u043f\u0435\u0441\u043d\u0435: \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435, \u0438\u0441\u043f\u043e\u043b\u043d\u0438\u0442\u0435\u043b\u044c, \u0430\u043b\u044c\u0431\u043e\u043c", "\u0412\u0435\u0440\u0441\u0438\u044f, \u0440\u0430\u0437\u043c\u0435\u0440, \u0434\u0430\u0442\u0430, \u0441\u043e\u0434\u0435\u0440\u0436\u0438\u043c\u043e\u0435", "\u0421\u0440\u0430\u0432\u043d\u0438\u0442\u044c \u0434\u0432\u0435 \u043d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438 Windows"], "open": "\u041e\u0442\u043a\u0440\u044b\u0442\u044c \u2192", "translate_help": "Введите перевод в правую колонку. Сохранение создаёт файл, который разработчик сможет добавить в приложение.", "translate_save": "\u0421\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c \u043f\u0435\u0440\u0435\u0432\u043e\u0434", "translate_reset": "\u0412\u0435\u0440\u043d\u0443\u0442\u044c\u0441\u044f \u043a \u0438\u0441\u0445\u043e\u0434\u043d\u043e\u043c\u0443 \u0442\u0435\u043a\u0441\u0442\u0443", "yes": "\u0414\u0430", "no": "\u041d\u0435\u0442", "reset_list": "\u21ba \u0421\u0431\u0440\u043e\u0441\u0438\u0442\u044c \u0441\u043f\u0438\u0441\u043e\u043a", "reset_view": "\u21ba \u0421\u0431\u0440\u043e\u0441\u0438\u0442\u044c", "reset_confirm": "\u0423\u0434\u0430\u043b\u0438\u0442\u044c \u0441\u043f\u0438\u0441\u043e\u043a \u0438 \u0441\u0431\u0440\u043e\u0441\u0438\u0442\u044c \u0441\u0447\u0451\u0442\u0447\u0438\u043a\u0438?", "reset_view_confirm": "\u041e\u0447\u0438\u0441\u0442\u0438\u0442\u044c \u0442\u0435\u043a\u0443\u0449\u0435\u0435 \u0441\u0440\u0430\u0432\u043d\u0435\u043d\u0438\u0435?", "reset_done": "\u0421\u043f\u0438\u0441\u043e\u043a \u0443\u0434\u0430\u043b\u0451\u043d - \u0441\u0447\u0451\u0442\u0447\u0438\u043a\u0438 \u0441\u0431\u0440\u043e\u0448\u0435\u043d\u044b"},
}
for _code, _home in HOME_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_home)

# Menu-bar strings. Merged into LOCALES like HOME_STRINGS, so the menu is
# translated in every language and editable from the Translate window.
MENU_STRINGS = {
 "en": {"menu_file": "File", "menu_help": "Help", "menu_recent": "Recent Items", "menu_exit": "Exit",
  "menu_how_to": "How to Use", "menu_about": "About...",
  "recent_empty": "No recent comparisons", "recent_missing": "One of the files no longer exists.",
  "about_title": "About Kavline",
  "about_text": "Kavline {version} - See Every Line\n\nCompare two text files or two folders, side by side.\n100% offline. Your files never leave your computer.\nWebsite: https://github.com/peterg070/kavline",
  "how_to_title": "How to Use",
  "how_to_text": "1. Use File > Open Left / Open Right to load two files, or pick a card on the Workspace.\n2. Differences are highlighted: red = removed, green = added, yellow = changed.\n3. Copy Left / Copy Right overwrite one side - a .bak backup is saved first.\n4. Folder Compare lists files that exist only on one side or that differ.\n5. Export HTML saves the current view as a report.",
  "ok": "OK", "close": "Close"},
 "he": {"menu_file": "קובץ", "menu_help": "עזרה", "menu_recent": "פריטים אחרונים", "menu_exit": "יציאה",
  "menu_how_to": "איך משתמשים", "menu_about": "אודות...",
  "recent_empty": "אין השוואות אחרונות", "recent_missing": "אחד הקבצים כבר לא קיים.",
  "about_title": "אודות Kavline",
  "about_text": "Kavline {version} - רואים כל שורה\n\nהשוואה של שני קבצי טקסט או שתי תיקיות, זה לצד זה.\n100% לא מקוון. הקבצים שלך לא יוצאים מהמחשב.\nאתר: https://github.com/peterg070/kavline",
  "how_to_title": "איך משתמשים",
  "how_to_text": "1. השתמשו בקובץ > פתח שמאל / פתח ימין לטעינת שני קבצים, או בחרו כרטיס בסביבת העבודה.\n2. ההבדלים מודגשים: אדום = נמחק, ירוק = נוסף, צהוב = שונה.\n3. העתק לשמאל / העתק לימין דורסים צד אחד - קודם נשמר גיבוי .bak.\n4. השוואת תיקיות מציגה קבצים שקיימים רק בצד אחד או שונים.\n5. ייצוא HTML שומר את התצוגה הנוכחית כדוח.",
  "ok": "אישור", "close": "סגור"},
 "de": {"menu_file": "Datei", "menu_help": "Hilfe", "menu_recent": "Letzte Elemente", "menu_exit": "Beenden",
  "menu_how_to": "Anleitung", "menu_about": "Über...",
  "recent_empty": "Keine letzten Vergleiche", "recent_missing": "Eine der Dateien existiert nicht mehr.",
  "about_title": "Über Kavline",
  "about_text": "Kavline {version} - Jede Zeile sehen\n\nZwei Textdateien oder zwei Ordner nebeneinander vergleichen.\n100% offline. Deine Dateien verlassen diesen Computer nie.\nWebseite: https://github.com/peterg070/kavline",
  "how_to_title": "Anleitung",
  "how_to_text": "1. Lade zwei Dateien über Datei > Links öffnen / Rechts öffnen, oder wähle eine Karte im Arbeitsbereich.\n2. Unterschiede sind farbig: rot = entfernt, grün = hinzugefügt, gelb = geändert.\n3. Nach links kopieren / Nach rechts kopieren überschreiben eine Seite - vorher wird eine .bak-Sicherung gespeichert.\n4. Ordner vergleichen zeigt Dateien, die nur auf einer Seite existieren oder sich unterscheiden.\n5. HTML exportieren speichert die aktuelle Ansicht als Bericht.",
  "ok": "OK", "close": "Schließen"},
 "fr": {"menu_file": "Fichier", "menu_help": "Aide", "menu_recent": "Éléments récents", "menu_exit": "Quitter",
  "menu_how_to": "Mode d'emploi", "menu_about": "À propos...",
  "recent_empty": "Aucune comparaison récente", "recent_missing": "L'un des fichiers n'existe plus.",
  "about_title": "À propos de Kavline",
  "about_text": "Kavline {version} - Voir chaque ligne\n\nComparez deux fichiers texte ou deux dossiers, côte à côte.\n100% hors ligne. Vos fichiers ne quittent jamais cet ordinateur.\nSite web : https://github.com/peterg070/kavline",
  "how_to_title": "Mode d'emploi",
  "how_to_text": "1. Chargez deux fichiers via Fichier > Ouvrir à gauche / Ouvrir à droite, ou choisissez une carte dans l'espace de travail.\n2. Les différences sont surlignées : rouge = supprimé, vert = ajouté, jaune = modifié.\n3. Copier à gauche / Copier à droite écrasent un côté - une sauvegarde .bak est d'abord enregistrée.\n4. Comparer les dossiers liste les fichiers présents d'un seul côté ou différents.\n5. Exporter HTML enregistre la vue actuelle en rapport.",
  "ok": "OK", "close": "Fermer"},
 "ar": {"menu_file": "ملف", "menu_help": "مساعدة", "menu_recent": "العناصر الأخيرة", "menu_exit": "خروج",
  "menu_how_to": "كيفية الاستخدام", "menu_about": "حول...",
  "recent_empty": "لا توجد مقارنات أخيرة", "recent_missing": "أحد الملفين لم يعد موجودًا.",
  "about_title": "حول Kavline",
  "about_text": "Kavline {version} - رؤية كل سطر\n\nقارن ملفين نصيين أو مجلدين جنبًا إلى جنب.\n100% دون اتصال. ملفاتك لا تغادر هذا الجهاز أبدًا.\nالموقع: https://github.com/peterg070/kavline",
  "how_to_title": "كيفية الاستخدام",
  "how_to_text": "1. حمّل ملفين عبر ملف > فتح اليسار / فتح اليمين، أو اختر بطاقة من مساحة العمل.\n2. الاختلافات مميزة: أحمر = محذوف، أخضر = مضاف، أصفر = متغير.\n3. نسخ لليسار / نسخ لليمين يكتبان فوق جهة واحدة - يُحفظ أولًا نسخة احتياطية .bak.\n4. مقارنة المجلدات تعرض الملفات الموجودة في جهة واحدة فقط أو المختلفة.\n5. تصدير HTML يحفظ العرض الحالي كتقرير.",
  "ok": "موافق", "close": "إغلاق"},
 "es": {"menu_file": "Archivo", "menu_help": "Ayuda", "menu_recent": "Elementos recientes", "menu_exit": "Salir",
  "menu_how_to": "Cómo usar", "menu_about": "Acerca de...",
  "recent_empty": "Sin comparaciones recientes", "recent_missing": "Uno de los archivos ya no existe.",
  "about_title": "Acerca de Kavline",
  "about_text": "Kavline {version} - Ver cada línea\n\nCompara dos archivos de texto o dos carpetas, lado a lado.\n100% sin conexión. Tus archivos nunca salen de este equipo.\nSitio web: https://github.com/peterg070/kavline",
  "how_to_title": "Cómo usar",
  "how_to_text": "1. Carga dos archivos con Archivo > Abrir archivo izquierdo / Abrir archivo derecho, o elige una tarjeta en el espacio de trabajo.\n2. Las diferencias se resaltan: rojo = eliminado, verde = añadido, amarillo = cambiado.\n3. Copiar a la izquierda / Copiar a la derecha sobrescriben un lado - primero se guarda una copia .bak.\n4. Comparar carpetas lista los archivos que solo existen en un lado o que difieren.\n5. Exportar HTML guarda la vista actual como informe.",
  "ok": "Aceptar", "close": "Cerrar"},
 "pt": {"menu_file": "Arquivo", "menu_help": "Ajuda", "menu_recent": "Itens recentes", "menu_exit": "Sair",
  "menu_how_to": "Como usar", "menu_about": "Sobre...",
  "recent_empty": "Sem comparações recentes", "recent_missing": "Um dos arquivos não existe mais.",
  "about_title": "Sobre o Kavline",
  "about_text": "Kavline {version} - Ver cada linha\n\nCompare dois arquivos de texto ou duas pastas, lado a lado.\n100% sem internet. Seus arquivos nunca saem deste computador.\nSite: https://github.com/peterg070/kavline",
  "how_to_title": "Como usar",
  "how_to_text": "1. Carregue dois arquivos com Arquivo > Abrir arquivo da esquerda / Abrir arquivo da direita, ou escolha um cartão no espaço de trabalho.\n2. As diferenças são destacadas: vermelho = removido, verde = adicionado, amarelo = alterado.\n3. Copiar para a esquerda / Copiar para a direita sobrescrevem um lado - primeiro é salva uma cópia .bak.\n4. Comparar pastas lista os arquivos que existem só em um lado ou que diferem.\n5. Exportar HTML salva a vista atual como relatório.",
  "ok": "OK", "close": "Fechar"},
 "it": {"menu_file": "File", "menu_help": "Aiuto", "menu_recent": "Elementi recenti", "menu_exit": "Esci",
  "menu_how_to": "Come usare", "menu_about": "Informazioni...",
  "recent_empty": "Nessun confronto recente", "recent_missing": "Uno dei file non esiste più.",
  "about_title": "Informazioni su Kavline",
  "about_text": "Kavline {version} - Vedi ogni riga\n\nConfronta due file di testo o due cartelle, uno accanto all'altro.\n100% senza connessione. I tuoi file non lasciano mai questo computer.\nSito web: https://github.com/peterg070/kavline",
  "how_to_title": "Come usare",
  "how_to_text": "1. Carica due file con File > Apri il file a sinistra / Apri il file a destra, oppure scegli una scheda nello spazio di lavoro.\n2. Le differenze sono evidenziate: rosso = rimosso, verde = aggiunto, giallo = modificato.\n3. Copia a sinistra / Copia a destra sovrascrivono un lato - prima viene salvato un backup .bak.\n4. Confronta cartelle elenca i file che esistono solo da un lato o che differiscono.\n5. Esporta HTML salva la vista corrente come rapporto.",
  "ok": "OK", "close": "Chiudi"},
 "ru": {"menu_file": "Файл", "menu_help": "Справка", "menu_recent": "Недавние элементы", "menu_exit": "Выход",
  "menu_how_to": "Как пользоваться", "menu_about": "О программе...",
  "recent_empty": "Нет недавних сравнений", "recent_missing": "Один из файлов больше не существует.",
  "about_title": "О Kavline",
  "about_text": "Kavline {version} - Видеть каждую строку\n\nСравните два текстовых файла или две папки, рядом.\n100% офлайн. Ваши файлы никогда не покидают этот компьютер.\nСайт: https://github.com/peterg070/kavline",
  "how_to_title": "Как пользоваться",
  "how_to_text": "1. Загрузите два файла через Файл > Открыть левый файл / Открыть правый файл или выберите карточку в рабочем пространстве.\n2. Различия подсвечены: красный = удалено, зелёный = добавлено, жёлтый = изменено.\n3. Копировать влево / Копировать вправо перезаписывают одну сторону - сначала создаётся резервная копия .bak.\n4. Сравнить папки показывает файлы, которые есть только с одной стороны или различаются.\n5. Экспорт HTML сохраняет текущий вид как отчёт.",
  "ok": "ОК", "close": "Закрыть"},
}
for _code, _menu in MENU_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_menu)

EXTRA_STRINGS = {
    "en": {
        'base_status': 'Base: {name}',
        'cmp_diff_content': '≠ DIFFERENT CONTENT (same size)',
        'cmp_diff_size': '≠ DIFFERENT SIZE',
        'cmp_diff_types': '  |  ⚠ Different types: {lv} vs {rv} - comparison is by extracted text/metadata',
        'cmp_folders_status': 'Folders: {l} files left, {r} files right{trunc} - {n} compared',
        'cmp_folders_trunc': ' | Truncated to 100K files',
        'cmp_large': ' | Large file: showing first 20,000 lines',
        'cmp_only_left': 'ONLY LEFT: {k} ({n} bytes)',
        'cmp_only_right': 'ONLY RIGHT: {k} ({n} bytes)',
        'cmp_same': '✓ SAME',
        'cmp_same_size_hash_fail': '? SAME SIZE - HASH FAILED',
        'cmp_same_size_no_hash': '? SAME SIZE - NOT HASHED (>50MB)',
        'cmp_scanning': 'Scanning folders... (metadata only, fast)',
        'cmp_status': 'Left: {l} [{lv}] ({lt} lines) | Right: {r} [{rv}] ({rt} lines)',
        'copied_lr': 'Copied Left → Right',
        'copied_rl': 'Copied Right → Left',
        'dlg_base': 'Open Base File',
        'dlg_dst_folder': 'Target Folder (sync TO - files here will be overwritten)',
        'dlg_edit_open': 'Open File to Edit',
        'dlg_left': 'Open Left File',
        'dlg_left_folder': 'Left / Source Folder',
        'dlg_left_folder2': 'Left Folder',
        'dlg_right': 'Open Right File',
        'dlg_right_folder': 'Right / Target Folder',
        'dlg_right_folder2': 'Right Folder',
        'dlg_src_folder': 'Source Folder (sync FROM)',
        'dlg_version_left': 'Left File (Version)',
        'dlg_version_right': 'Right File (Version)',
        'edit_label': 'Text Edit - open one file, edit, save',
        'edit_open_btn': 'Open File...',
        'edit_save_btn': 'Save',
        'edit_saveas_btn': 'Save As...',
        'editing_status': 'Editing: {name}',
        'exported': 'Exported to {p}',
        'hint_hex': 'Hex: Open two binary files (.exe / .dll / .bin)',
        'hint_images': 'Images: Open two images (.png / .jpg / .gif) - v1.0 compares metadata + hash',
        'hint_media': 'Media: Open two .mp3 files - compares ID3 tags',
        'hint_merge': 'Merge: Open Base, Left and Right, then Auto Merge',
        'hint_registry_win': 'Registry Compare: Windows only',
        'hint_tables': 'Tables: Open two .xlsx / .csv files',
        'hint_textedit': 'Text Edit: Open File, edit, Save',
        'hint_version': 'Version Compare: size / date / hash / type',
        'html_offline': '100% Offline',
        'html_title': 'Kavline Report',
        'merge_ask': 'Apply merge?\n{n} files will be copied.\nCONFLICT files will be skipped.',
        'merge_ask_title': 'Folder Merge',
        'merge_auto': 'Auto Merge →',
        'merge_conflict': 'CONFLICT (both changed, not auto-merged): {k}',
        'merge_copy_lr': 'COPY Left → Right: {k}',
        'merge_copy_rl': 'COPY Right → Left: {k}',
        'merge_done': 'Folder Merge applied: {n} files copied',
        'merge_frame_label': '3-way Merge: Base / Left / Right',
        'merge_need': 'Merge: open Base, Left and Right first',
        'merge_nothing': 'Nothing merged yet - click Auto Merge first',
        'merge_open_base': 'Open Base...',
        'merge_same': 'SAME: {k}',
        'merge_save': 'Save Merged...',
        'merge_scanning': 'Scanning for Folder Merge...',
        'merge_status': 'Folder Merge: {n} items. CONFLICT files are NOT overwritten.',
        'merged_pane_title': 'Merged result (editable - resolve <<<<<<< blocks, then Save Merged)',
        'merged_saved': 'Merged saved to {p}',
        'merged_status': 'Merged: {n} lines, {c} conflict(s) - resolve <<<<<<< blocks, then Save Merged',
        'reg_bad_key': '[Bad key: {path}] - use HKEY_...\\Sub\\Key',
        'reg_cannot': '[Cannot open {path}: {e}]',
        'reg_compare_btn': 'Compare',
        'reg_key': 'Key: {path}',
        'reg_left_label': 'Left key:',
        'reg_no_winreg': '[winreg not available]',
        'reg_right_label': 'Right key:',
        'reg_status': 'Registry: {l} left lines vs {r} right lines',
        'reg_subkey': 'Subkey: {name}',
        'reg_title': 'Registry Compare',
        'reg_win_only': '[Registry Compare is Windows-only]',
        'reg_value': 'Value: {name} = {val} (type {typ})',
        'saved_status': 'Saved: {path}',
        'sync_ask': 'Sync {n} files from Source to Target?\nTarget files WILL be overwritten.',
        'sync_ask_title': 'Folder Sync',
        'sync_copy': 'COPY Source → Target: {k}',
        'sync_done': 'Folder Sync done: {n} files copied',
        'sync_only_target': 'ONLY in Target (left alone): {k}',
        'sync_overwrite': 'OVERWRITE Target: {k}',
        'sync_status': 'Folder Sync: {n} files would be copied to Target.',
        'unit_bytes': 'bytes',
        'ver_created': 'Created: {dt}',
        'ver_error': '[Error: {e}]',
        'ver_ext': 'Extension: {ext}',
        'ver_file': 'File: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'Modified: {dt}',
        'ver_path': 'Path: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'not a PE file',
        'ver_pe_yes': 'MZ executable',
        'ver_size': 'Size: {n} bytes',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (text)',
        'viewer_picture': 'Picture',
        'viewer_table': 'Table',
        'viewer_table_csv': 'Table (CSV)',
        'viewer_text': 'Text',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (old .doc)',
        'x_album': 'Album (ID3v1): {v}',
        'x_artist': 'Artist (ID3v1): {v}',
        'x_avg_color': 'Average color (32x32): RGB{v}',
        'x_comment': 'Comment (ID3v1): {v}',
        'x_dims': 'Dimensions: {w} x {h}',
        'x_dims_fmt': 'Dimensions: {w} x {h} ({fmt})',
        'x_err': 'Error: {e}',
        'x_err_binary': '[Error reading binary: {e}]',
        'x_err_docx': '[Error reading .docx: {e}]',
        'x_err_image': '[Error reading image: {e}]',
        'x_err_mp3': '[Error reading MP3: {e}]',
        'x_err_odt': '[Error reading .odt: {e}]',
        'x_err_pdf': '[Error reading .pdf: {e}]',
        'x_err_xlsx': '[Error reading .xlsx: {e}]',
        'x_file': 'File: {name}',
        'x_format': 'Format: {v}',
        'x_genre': 'Genre (ID3v1): {v}',
        'x_hex_showing': '[Showing first {n} of {total} bytes]',
        'x_img_dims_fmt': 'Dimensions: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: install Pillow for dimensions - pip install Pillow]',
        'x_img_note': '[Note: v1.0 compares image metadata + hash. Pixel-level visual diff is planned for v1.1.]',
        'x_line_trunc': ' ... [line truncated]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'Mode: {v}',
        'x_mp3_no_tags': '[No ID3 tags found]',
        'x_old_doc': '[Old .doc format is not supported]',
        'x_old_doc_hint': 'Open the file in Word and Save As → .docx, then compare again.',
        'x_old_xls': '[Old .xls is not supported - Save As .xlsx in Excel, then compare]',
        'x_pdf_no_text': '[PDF: no extractable text - scanned image PDF? Use Folder Compare (hash) to check if identical]',
        'x_pillow_fail': '[Pillow could not open image: {e}]',
        'x_sheet': '=== Sheet: {name} ===',
        'x_size': 'Size: {n} bytes',
        'x_tip_pillow': '[Tip: pip install Pillow for full image info]',
        'x_title': 'Title (ID3v1): {v}',
        'x_year': 'Year (ID3v1): {v}',
    },
    "he": {
        'base_status': 'בסיס: {name}',
        'cmp_diff_content': '≠ תוכן שונה (אותו גודל)',
        'cmp_diff_size': '≠ גודל שונה',
        'cmp_diff_types': '  |  ⚠ סוגים שונים: {lv} מול {rv} - ההשוואה היא לפי טקסט / מטא-נתונים שחולצו',
        'cmp_folders_status': 'תיקיות: {l} קבצים משמאל, {r} קבצים מימין{trunc} - {n} הושוו',
        'cmp_folders_trunc': ' | נחתך ל-100K קבצים',
        'cmp_large': ' | קובץ גדול: מוצגות 20,000 השורות הראשונות',
        'cmp_only_left': 'רק משמאל: {k} ({n} בתים)',
        'cmp_only_right': 'רק מימין: {k} ({n} בתים)',
        'cmp_same': '✓ זהה',
        'cmp_same_size_hash_fail': '? אותו גודל - חישוב האש נכשל',
        'cmp_same_size_no_hash': '? אותו גודל - לא הושווה האש (מעל 50MB)',
        'cmp_scanning': 'סורק תיקיות... (מטא-נתונים בלבד, מהיר)',
        'cmp_status': 'שמאל: {l} [{lv}] ({lt} שורות) | ימין: {r} [{rv}] ({rt} שורות)',
        'copied_lr': 'הועתק משמאל לימין',
        'copied_rl': 'הועתק מימין לשמאל',
        'dlg_base': 'פתח קובץ בסיס',
        'dlg_dst_folder': 'תיקיית יעד (סנכרון אל - קבצים כאן יידרסו)',
        'dlg_edit_open': 'פתח קובץ לעריכה',
        'dlg_left': 'פתח קובץ משמאל',
        'dlg_left_folder': 'תיקיית שמאל / מקור',
        'dlg_left_folder2': 'תיקייה שמאלית',
        'dlg_right': 'פתח קובץ מימין',
        'dlg_right_folder': 'תיקיית ימין / יעד',
        'dlg_right_folder2': 'תיקייה ימנית',
        'dlg_src_folder': 'תיקיית מקור (סנכרון מ-)',
        'dlg_version_left': 'קובץ שמאלי (גרסה)',
        'dlg_version_right': 'קובץ ימני (גרסה)',
        'edit_label': 'עריכת טקסט - פתח קובץ אחד, ערוך, שמור',
        'edit_open_btn': 'פתח קובץ...',
        'edit_save_btn': 'שמור',
        'edit_saveas_btn': 'שמור בשם...',
        'editing_status': 'עריכה: {name}',
        'exported': 'יוצא אל {p}',
        'hint_hex': 'הקס: פתח שני קבצים בינאריים (.exe / .dll / .bin)',
        'hint_images': 'תמונות: פתח שתי תמונות (.png / .jpg / .gif) - גרסה 1.0 משווה מטא-נתונים + האש',
        'hint_media': 'מדיה: פתח שני קבצי .mp3 - משווה תגי ID3',
        'hint_merge': 'מיזוג: פתח בסיס, שמאל וימין, ואז מיזוג אוטומטי',
        'hint_registry_win': "השוואת רג'יסטרי: Windows בלבד",
        'hint_tables': 'טבלאות: פתח שני קבצי .xlsx / .csv',
        'hint_textedit': 'עריכת טקסט: פתח קובץ, ערוך, שמור',
        'hint_version': 'השוואת גרסה: גודל / תאריך / האש / סוג',
        'html_offline': '100% לא מקוון',
        'html_title': 'דוח Kavline',
        'merge_ask': 'להחיל מיזוג?\n{n} קבצים יועתקו.\nקבצי קונפליקט ידולגו.',
        'merge_ask_title': 'מיזוג תיקיות',
        'merge_auto': 'מיזוג אוטומטי →',
        'merge_conflict': 'קונפליקט (שניהם השתנו, לא מוזג אוטומטית): {k}',
        'merge_copy_lr': 'העתק שמאל → ימין: {k}',
        'merge_copy_rl': 'העתק ימין → שמאל: {k}',
        'merge_done': 'מיזוג תיקיות הוחל: {n} קבצים הועתקו',
        'merge_frame_label': 'מיזוג תלת-כיווני: בסיס / שמאל / ימין',
        'merge_need': 'מיזוג: פתח קודם בסיס, שמאל וימין',
        'merge_nothing': 'עוד לא מוזג כלום - לחץ קודם על מיזוג אוטומטי',
        'merge_open_base': 'פתח בסיס...',
        'merge_same': 'זהה: {k}',
        'merge_save': 'שמור מיזוג...',
        'merge_scanning': 'סורק למיזוג תיקיות...',
        'merge_status': 'מיזוג תיקיות: {n} פריטים. קבצי קונפליקט לא יידרסו.',
        'merged_pane_title': 'תוצאת המיזוג (ניתנת לעריכה - פתור בלוקים של \u202a<<<<<<<\u202c, ואז שמור מיזוג)',
        'merged_saved': 'המיזוג נשמר אל {p}',
        'merged_status': 'מוזג: {n} שורות, {c} קונפליקט(ים) - פתור בלוקים של \u202a<<<<<<<\u202c, ואז שמור מיזוג',
        'reg_bad_key': '[מפתח שגוי: {path}] - השתמש ב-HKEY_...\\Sub\\Key',
        'reg_cannot': '[לא ניתן לפתוח {path}: {e}]',
        'reg_compare_btn': 'השווה',
        'reg_key': 'מפתח: {path}',
        'reg_left_label': 'מפתח שמאלי:',
        'reg_no_winreg': '[winreg לא זמין]',
        'reg_right_label': 'מפתח ימני:',
        'reg_status': "רג'יסטרי: {l} שורות משמאל מול {r} שורות מימין",
        'reg_subkey': 'מפתח משנה: {name}',
        'reg_title': "השוואת רג'יסטרי",
        'reg_win_only': "[השוואת רג'יסטרי היא ל-Windows בלבד]",
        'reg_value': 'ערך: {name} = {val} (סוג {typ})',
        'saved_status': 'נשמר: {path}',
        'sync_ask': 'לסנכרן {n} קבצים ממקור ליעד?\nקבצי היעד יידרסו.',
        'sync_ask_title': 'סנכרון תיקיות',
        'sync_copy': 'העתק מקור → יעד: {k}',
        'sync_done': 'סנכרון תיקיות הושלם: {n} קבצים הועתקו',
        'sync_only_target': 'רק ביעד (נשאר כמו שהוא): {k}',
        'sync_overwrite': 'דרוס יעד: {k}',
        'sync_status': 'סנכרון תיקיות: {n} קבצים יועתקו ליעד.',
        'unit_bytes': 'בתים',
        'ver_created': 'נוצר: {dt}',
        'ver_error': '[שגיאה: {e}]',
        'ver_ext': 'סיומת: {ext}',
        'ver_file': 'קובץ: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'שונה: {dt}',
        'ver_path': 'נתיב: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'לא קובץ PE',
        'ver_pe_yes': 'קובץ הפעלה MZ',
        'ver_size': 'גודל: {n} בתים',
        'viewer_hex': 'הקס',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (טקסט)',
        'viewer_picture': 'תמונה',
        'viewer_table': 'טבלה',
        'viewer_table_csv': 'טבלה (CSV)',
        'viewer_text': 'טקסט',
        'viewer_word': 'וורד',
        'viewer_word_old': 'וורד (.doc ישן)',
        'x_album': 'אלבום (ID3v1): {v}',
        'x_artist': 'אמן (ID3v1): {v}',
        'x_avg_color': 'צבע ממוצע (32x32): RGB{v}',
        'x_comment': 'הערה (ID3v1): {v}',
        'x_dims': 'ממדים: {w} x {h}',
        'x_dims_fmt': 'ממדים: {w} x {h} ({fmt})',
        'x_err': 'שגיאה: {e}',
        'x_err_binary': '[שגיאה בקריאת קובץ בינארי: {e}]',
        'x_err_docx': '[שגיאה בקריאת .docx: {e}]',
        'x_err_image': '[שגיאה בקריאת תמונה: {e}]',
        'x_err_mp3': '[שגיאה בקריאת MP3: {e}]',
        'x_err_odt': '[שגיאה בקריאת .odt: {e}]',
        'x_err_pdf': '[שגיאה בקריאת .pdf: {e}]',
        'x_err_xlsx': '[שגיאה בקריאת .xlsx: {e}]',
        'x_file': 'קובץ: {name}',
        'x_format': 'פורמט: {v}',
        'x_genre': "ז'אנר (ID3v1): {v}",
        'x_hex_showing': '[מוצגים {n} הראשונים מתוך {total} בתים]',
        'x_img_dims_fmt': 'ממדים: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: התקן את Pillow לממדים - pip install Pillow]',
        'x_img_note': '[הערה: גרסה 1.0 משווה מטא-נתונים של תמונה + האש. השוואה חזותית ברמת פיקסל מתוכננת לגרסה 1.1.]',
        'x_line_trunc': ' ... [השורה נחתכה]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'מצב: {v}',
        'x_mp3_no_tags': '[לא נמצאו תגי ID3]',
        'x_old_doc': '[פורמט .doc ישן לא נתמך]',
        'x_old_doc_hint': 'פתח את הקובץ בוורד ושמור בשם → .docx, ואז השווה שוב.',
        'x_old_xls': '[.xls ישן לא נתמך - שמור בשם .xlsx באקסל, ואז השווה]',
        'x_pdf_no_text': '[PDF: אין טקסט לחילוץ - PDF סרוק? השתמש בהשוואת תיקיות (האש) כדי לבדוק אם זהים]',
        'x_pillow_fail': '[Pillow לא הצליחה לפתוח תמונה: {e}]',
        'x_sheet': '=== גיליון: {name} ===',
        'x_size': 'גודל: {n} בתים',
        'x_tip_pillow': '[טיפ: pip install Pillow למידע מלא על תמונה]',
        'x_title': 'כותרת (ID3v1): {v}',
        'x_year': 'שנה (ID3v1): {v}',
    },
    "de": {
        'base_status': 'Basis: {name}',
        'cmp_diff_content': '≠ UNTERSCHIEDLICHER INHALT (gleiche Größe)',
        'cmp_diff_size': '≠ UNTERSCHIEDLICHE GRÖSSE',
        'cmp_diff_types': '  |  ⚠ Unterschiedliche Typen: {lv} vs {rv} - Vergleich erfolgt über extrahierten Text / Metadaten',
        'cmp_folders_status': 'Ordner: {l} Dateien links, {r} Dateien rechts{trunc} - {n} verglichen',
        'cmp_folders_trunc': ' | Auf 100K Dateien gekürzt',
        'cmp_large': ' | Große Datei: erste 20.000 Zeilen werden angezeigt',
        'cmp_only_left': 'NUR LINKS: {k} ({n} Bytes)',
        'cmp_only_right': 'NUR RECHTS: {k} ({n} Bytes)',
        'cmp_same': '✓ GLEICH',
        'cmp_same_size_hash_fail': '? GLEICHE GRÖSSE - HASH FEHLGESCHLAGEN',
        'cmp_same_size_no_hash': '? GLEICHE GRÖSSE - NICHT GEHASHT (>50MB)',
        'cmp_scanning': 'Ordner werden gescannt... (nur Metadaten, schnell)',
        'cmp_status': 'Links: {l} [{lv}] ({lt} Zeilen) | Rechts: {r} [{rv}] ({rt} Zeilen)',
        'copied_lr': 'Von links nach rechts kopiert',
        'copied_rl': 'Von rechts nach links kopiert',
        'dlg_base': 'Basisdatei öffnen',
        'dlg_dst_folder': 'Zielordner (Sync NACH - Dateien hier werden überschrieben)',
        'dlg_edit_open': 'Datei zum Bearbeiten öffnen',
        'dlg_left': 'Linke Datei öffnen',
        'dlg_left_folder': 'Linker / Quellordner',
        'dlg_left_folder2': 'Linker Ordner',
        'dlg_right': 'Rechte Datei öffnen',
        'dlg_right_folder': 'Rechter / Zielordner',
        'dlg_right_folder2': 'Rechter Ordner',
        'dlg_src_folder': 'Quellordner (Sync VON)',
        'dlg_version_left': 'Linke Datei (Version)',
        'dlg_version_right': 'Rechte Datei (Version)',
        'edit_label': 'Text bearbeiten - eine Datei öffnen, bearbeiten, speichern',
        'edit_open_btn': 'Datei öffnen...',
        'edit_save_btn': 'Speichern',
        'edit_saveas_btn': 'Speichern unter...',
        'editing_status': 'Bearbeiten: {name}',
        'exported': 'Exportiert nach {p}',
        'hint_hex': 'Hex: Zwei Binärdateien öffnen (.exe / .dll / .bin)',
        'hint_images': 'Bilder: Zwei Bilder öffnen (.png / .jpg / .gif) - v1.0 vergleicht Metadaten + Hash',
        'hint_media': 'Medien: Zwei .mp3-Dateien öffnen - vergleicht ID3-Tags',
        'hint_merge': 'Zusammenführen: Basis, Links und Rechts öffnen, dann automatisch zusammenführen',
        'hint_registry_win': 'Registry-Vergleich: nur Windows',
        'hint_tables': 'Tabellen: Zwei .xlsx / .csv-Dateien öffnen',
        'hint_textedit': 'Text bearbeiten: Datei öffnen, bearbeiten, Speichern',
        'hint_version': 'Versionsvergleich: Größe / Datum / Hash / Typ',
        'html_offline': '100% Offline',
        'html_title': 'Kavline-Bericht',
        'merge_ask': 'Zusammenführung anwenden?\n{n} Dateien werden kopiert.\nKONFLIKT-Dateien werden übersprungen.',
        'merge_ask_title': 'Ordner-Zusammenführung',
        'merge_auto': 'Auto-Zusammenführung →',
        'merge_conflict': 'KONFLIKT (beide geändert, nicht automatisch zusammengeführt): {k}',
        'merge_copy_lr': 'KOPIEREN Links → Rechts: {k}',
        'merge_copy_rl': 'KOPIEREN Rechts → Links: {k}',
        'merge_done': 'Ordner-Zusammenführung angewendet: {n} Dateien kopiert',
        'merge_frame_label': '3-Wege-Zusammenführung: Basis / Links / Rechts',
        'merge_need': 'Zusammenführen: zuerst Basis, Links und Rechts öffnen',
        'merge_nothing': 'Noch nichts zusammengeführt - zuerst auf Auto-Zusammenführung klicken',
        'merge_open_base': 'Basis öffnen...',
        'merge_same': 'GLEICH: {k}',
        'merge_save': 'Zusammenführung speichern...',
        'merge_scanning': 'Scanne für Ordner-Zusammenführung...',
        'merge_status': 'Ordner-Zusammenführung: {n} Elemente. KONFLIKT-Dateien werden NICHT überschrieben.',
        'merged_pane_title': 'Zusammenführungsergebnis (bearbeitbar - <<<<<<<-Blöcke auflösen, dann Zusammenführung speichern)',
        'merged_saved': 'Zusammenführung gespeichert in {p}',
        'merged_status': 'Zusammengeführt: {n} Zeilen, {c} Konflikt(e) - <<<<<<<-Blöcke auflösen, dann Zusammenführung speichern',
        'reg_bad_key': '[Ungültiger Schlüssel: {path}] - HKEY_...\\Sub\\Key verwenden',
        'reg_cannot': '[{path} kann nicht geöffnet werden: {e}]',
        'reg_compare_btn': 'Vergleichen',
        'reg_key': 'Schlüssel: {path}',
        'reg_left_label': 'Linker Schlüssel:',
        'reg_no_winreg': '[winreg nicht verfügbar]',
        'reg_right_label': 'Rechter Schlüssel:',
        'reg_status': 'Registry: {l} Zeilen links vs {r} Zeilen rechts',
        'reg_subkey': 'Unterschlüssel: {name}',
        'reg_title': 'Registry-Vergleich',
        'reg_win_only': '[Registry-Vergleich ist nur für Windows]',
        'reg_value': 'Wert: {name} = {val} (Typ {typ})',
        'saved_status': 'Gespeichert: {path}',
        'sync_ask': '{n} Dateien von Quelle nach Ziel synchronisieren?\nZieldateien WERDEN überschrieben.',
        'sync_ask_title': 'Ordner-Sync',
        'sync_copy': 'KOPIEREN Quelle → Ziel: {k}',
        'sync_done': 'Ordner-Sync fertig: {n} Dateien kopiert',
        'sync_only_target': 'NUR im Ziel (bleibt unverändert): {k}',
        'sync_overwrite': 'Ziel ÜBERSCHREIBEN: {k}',
        'sync_status': 'Ordner-Sync: {n} Dateien würden ins Ziel kopiert.',
        'unit_bytes': 'Bytes',
        'ver_created': 'Erstellt: {dt}',
        'ver_error': '[Fehler: {e}]',
        'ver_ext': 'Erweiterung: {ext}',
        'ver_file': 'Datei: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'Geändert: {dt}',
        'ver_path': 'Pfad: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'keine PE-Datei',
        'ver_pe_yes': 'MZ-Ausführungsdatei',
        'ver_size': 'Größe: {n} Bytes',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (Text)',
        'viewer_picture': 'Bild',
        'viewer_table': 'Tabelle',
        'viewer_table_csv': 'Tabelle (CSV)',
        'viewer_text': 'Text',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (altes .doc)',
        'x_album': 'Album (ID3v1): {v}',
        'x_artist': 'Künstler (ID3v1): {v}',
        'x_avg_color': 'Durchschnittsfarbe (32x32): RGB{v}',
        'x_comment': 'Kommentar (ID3v1): {v}',
        'x_dims': 'Abmessungen: {w} x {h}',
        'x_dims_fmt': 'Abmessungen: {w} x {h} ({fmt})',
        'x_err': 'Fehler: {e}',
        'x_err_binary': '[Fehler beim Lesen von Binärdatei: {e}]',
        'x_err_docx': '[Fehler beim Lesen von .docx: {e}]',
        'x_err_image': '[Fehler beim Lesen von Bild: {e}]',
        'x_err_mp3': '[Fehler beim Lesen von MP3: {e}]',
        'x_err_odt': '[Fehler beim Lesen von .odt: {e}]',
        'x_err_pdf': '[Fehler beim Lesen von .pdf: {e}]',
        'x_err_xlsx': '[Fehler beim Lesen von .xlsx: {e}]',
        'x_file': 'Datei: {name}',
        'x_format': 'Format: {v}',
        'x_genre': 'Genre (ID3v1): {v}',
        'x_hex_showing': '[Erste {n} von {total} Bytes werden angezeigt]',
        'x_img_dims_fmt': 'Abmessungen: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: Pillow für Abmessungen installieren - pip install Pillow]',
        'x_img_note': '[Hinweis: v1.0 vergleicht Bild-Metadaten + Hash. Pixelgenauer visueller Vergleich ist für v1.1 geplant.]',
        'x_line_trunc': ' ... [Zeile gekürzt]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'Modus: {v}',
        'x_mp3_no_tags': '[Keine ID3-Tags gefunden]',
        'x_old_doc': '[Altes .doc-Format wird nicht unterstützt]',
        'x_old_doc_hint': 'Datei in Word öffnen und Speichern unter → .docx, dann erneut vergleichen.',
        'x_old_xls': '[Altes .xls wird nicht unterstützt - in Excel als .xlsx speichern, dann vergleichen]',
        'x_pdf_no_text': '[PDF: kein extrahierbarer Text - gescanntes PDF? Mit Ordner-Vergleich (Hash) auf Gleichheit prüfen]',
        'x_pillow_fail': '[Pillow konnte das Bild nicht öffnen: {e}]',
        'x_sheet': '=== Blatt: {name} ===',
        'x_size': 'Größe: {n} Bytes',
        'x_tip_pillow': '[Tipp: pip install Pillow für vollständige Bildinfos]',
        'x_title': 'Titel (ID3v1): {v}',
        'x_year': 'Jahr (ID3v1): {v}',
    },
    "fr": {
        'base_status': 'Base : {name}',
        'cmp_diff_content': '≠ CONTENU DIFFÉRENT (même taille)',
        'cmp_diff_size': '≠ TAILLE DIFFÉRENTE',
        'cmp_diff_types': '  |  ⚠ Types différents : {lv} vs {rv} - la comparaison se fait sur le texte / les métadonnées extraits',
        'cmp_folders_status': 'Dossiers : {l} fichiers à gauche, {r} fichiers à droite{trunc} - {n} comparés',
        'cmp_folders_trunc': ' | Tronqué à 100K fichiers',
        'cmp_large': ' | Gros fichier : affichage des 20 000 premières lignes',
        'cmp_only_left': 'UNIQUEMENT À GAUCHE : {k} ({n} octets)',
        'cmp_only_right': 'UNIQUEMENT À DROITE : {k} ({n} octets)',
        'cmp_same': '✓ IDENTIQUE',
        'cmp_same_size_hash_fail': '? MÊME TAILLE - ÉCHEC DU HASH',
        'cmp_same_size_no_hash': '? MÊME TAILLE - NON HASHÉ (>50MB)',
        'cmp_scanning': 'Analyse des dossiers... (métadonnées uniquement, rapide)',
        'cmp_status': 'Gauche : {l} [{lv}] ({lt} lignes) | Droite : {r} [{rv}] ({rt} lignes)',
        'copied_lr': 'Copié de gauche à droite',
        'copied_rl': 'Copié de droite à gauche',
        'dlg_base': 'Ouvrir le fichier de base',
        'dlg_dst_folder': 'Dossier cible (sync VERS - les fichiers ici seront écrasés)',
        'dlg_edit_open': 'Ouvrir un fichier à modifier',
        'dlg_left': 'Ouvrir le fichier de gauche',
        'dlg_left_folder': 'Dossier gauche / source',
        'dlg_left_folder2': 'Dossier gauche',
        'dlg_right': 'Ouvrir le fichier de droite',
        'dlg_right_folder': 'Dossier droit / cible',
        'dlg_right_folder2': 'Dossier droit',
        'dlg_src_folder': 'Dossier source (sync DEPUIS)',
        'dlg_version_left': 'Fichier gauche (version)',
        'dlg_version_right': 'Fichier droit (version)',
        'edit_label': 'Modifier le texte - ouvrez un fichier, modifiez, enregistrez',
        'edit_open_btn': 'Ouvrir un fichier...',
        'edit_save_btn': 'Enregistrer',
        'edit_saveas_btn': 'Enregistrer sous...',
        'editing_status': 'Modification : {name}',
        'exported': 'Exporté vers {p}',
        'hint_hex': 'Hex : ouvrez deux fichiers binaires (.exe / .dll / .bin)',
        'hint_images': 'Images : ouvrez deux images (.png / .jpg / .gif) - la v1.0 compare métadonnées + hash',
        'hint_media': 'Média : ouvrez deux fichiers .mp3 - compare les balises ID3',
        'hint_merge': 'Fusion : ouvrez Base, Gauche et Droite, puis Fusion auto',
        'hint_registry_win': 'Comparaison du Registre : Windows uniquement',
        'hint_tables': 'Tableaux : ouvrez deux fichiers .xlsx / .csv',
        'hint_textedit': 'Modifier le texte : ouvrez un fichier, modifiez, enregistrez',
        'hint_version': 'Comparaison de version : taille / date / hash / type',
        'html_offline': '100% Hors ligne',
        'html_title': 'Rapport Kavline',
        'merge_ask': 'Appliquer la fusion ?\n{n} fichiers seront copiés.\nLes fichiers en CONFLIT seront ignorés.',
        'merge_ask_title': 'Fusion de dossiers',
        'merge_auto': 'Fusion auto →',
        'merge_conflict': 'CONFLIT (les deux ont changé, non fusionné automatiquement) : {k}',
        'merge_copy_lr': 'COPIER Gauche → Droite : {k}',
        'merge_copy_rl': 'COPIER Droite → Gauche : {k}',
        'merge_done': 'Fusion de dossiers appliquée : {n} fichiers copiés',
        'merge_frame_label': 'Fusion à 3 voies : Base / Gauche / Droite',
        'merge_need': "Fusion : ouvrez d'abord Base, Gauche et Droite",
        'merge_nothing': "Rien de fusionné pour l'instant - cliquez d'abord sur Fusion auto",
        'merge_open_base': 'Ouvrir la base...',
        'merge_same': 'IDENTIQUE : {k}',
        'merge_save': 'Enregistrer la fusion...',
        'merge_scanning': 'Analyse pour la fusion de dossiers...',
        'merge_status': 'Fusion de dossiers : {n} éléments. Les fichiers en CONFLIT ne sont PAS écrasés.',
        'merged_pane_title': 'Résultat de la fusion (modifiable - résolvez les blocs <<<<<<<, puis Enregistrer la fusion)',
        'merged_saved': 'Fusion enregistrée dans {p}',
        'merged_status': 'Fusionné : {n} lignes, {c} conflit(s) - résolvez les blocs <<<<<<<, puis Enregistrer la fusion',
        'reg_bad_key': '[Clé incorrecte : {path}] - utilisez HKEY_...\\Sub\\Key',
        'reg_cannot': "[Impossible d'ouvrir {path} : {e}]",
        'reg_compare_btn': 'Comparer',
        'reg_key': 'Clé : {path}',
        'reg_left_label': 'Clé gauche :',
        'reg_no_winreg': '[winreg non disponible]',
        'reg_right_label': 'Clé droite :',
        'reg_status': 'Registre : {l} lignes à gauche contre {r} lignes à droite',
        'reg_subkey': 'Sous-clé : {name}',
        'reg_title': 'Comparaison du Registre',
        'reg_win_only': '[Comparaison du Registre uniquement sous Windows]',
        'reg_value': 'Valeur : {name} = {val} (type {typ})',
        'saved_status': 'Enregistré : {path}',
        'sync_ask': 'Synchroniser {n} fichiers de la source vers la cible ?\nLes fichiers cibles SERONT écrasés.',
        'sync_ask_title': 'Sync de dossiers',
        'sync_copy': 'COPIER Source → Cible : {k}',
        'sync_done': 'Sync de dossiers terminée : {n} fichiers copiés',
        'sync_only_target': 'UNIQUEMENT dans la cible (laissé tel quel) : {k}',
        'sync_overwrite': 'ÉCRASER la cible : {k}',
        'sync_status': 'Sync de dossiers : {n} fichiers seraient copiés vers la cible.',
        'unit_bytes': 'octets',
        'ver_created': 'Créé : {dt}',
        'ver_error': '[Erreur : {e}]',
        'ver_ext': 'Extension : {ext}',
        'ver_file': 'Fichier : {name}',
        'ver_md5': 'MD5 : {h}',
        'ver_modified': 'Modifié : {dt}',
        'ver_path': 'Chemin : {path}',
        'ver_pe': 'PE : {v}',
        'ver_pe_no': 'pas un fichier PE',
        'ver_pe_yes': 'Exécutable MZ',
        'ver_size': 'Taille : {n} octets',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (texte)',
        'viewer_picture': 'Image',
        'viewer_table': 'Tableau',
        'viewer_table_csv': 'Tableau (CSV)',
        'viewer_text': 'Texte',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (ancien .doc)',
        'x_album': 'Album (ID3v1) : {v}',
        'x_artist': 'Artiste (ID3v1) : {v}',
        'x_avg_color': 'Couleur moyenne (32x32) : RGB{v}',
        'x_comment': 'Commentaire (ID3v1) : {v}',
        'x_dims': 'Dimensions : {w} x {h}',
        'x_dims_fmt': 'Dimensions : {w} x {h} ({fmt})',
        'x_err': 'Erreur : {e}',
        'x_err_binary': '[Erreur de lecture binaire : {e}]',
        'x_err_docx': '[Erreur de lecture .docx : {e}]',
        'x_err_image': "[Erreur de lecture d'image : {e}]",
        'x_err_mp3': '[Erreur de lecture MP3 : {e}]',
        'x_err_odt': '[Erreur de lecture .odt : {e}]',
        'x_err_pdf': '[Erreur de lecture .pdf : {e}]',
        'x_err_xlsx': '[Erreur de lecture .xlsx : {e}]',
        'x_file': 'Fichier : {name}',
        'x_format': 'Format : {v}',
        'x_genre': 'Genre (ID3v1) : {v}',
        'x_hex_showing': '[Affichage des {n} premiers sur {total} octets]',
        'x_img_dims_fmt': 'Dimensions : {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG : installez Pillow pour les dimensions - pip install Pillow]',
        'x_img_note': "[Note : v1.0 compare les métadonnées d'image + hash. La comparaison visuelle au pixel près est prévue pour v1.1.]",
        'x_line_trunc': ' ... [ligne tronquée]',
        'x_md5': 'MD5 : {h}',
        'x_mode': 'Mode : {v}',
        'x_mp3_no_tags': '[Aucune balise ID3 trouvée]',
        'x_old_doc': '[Ancien format .doc non pris en charge]',
        'x_old_doc_hint': 'Ouvrez le fichier dans Word et Enregistrez sous → .docx, puis comparez à nouveau.',
        'x_old_xls': '[Ancien .xls non pris en charge - Enregistrez sous .xlsx dans Excel, puis comparez]',
        'x_pdf_no_text': "[PDF : aucun texte extractible - PDF scanné ? Utilisez Comparaison de dossiers (hash) pour vérifier s'ils sont identiques]",
        'x_pillow_fail': "[Pillow n'a pas pu ouvrir l'image : {e}]",
        'x_sheet': '=== Feuille : {name} ===',
        'x_size': 'Taille : {n} octets',
        'x_tip_pillow': "[Astuce : pip install Pillow pour les infos complètes sur l'image]",
        'x_title': 'Titre (ID3v1) : {v}',
        'x_year': 'Année (ID3v1) : {v}',
    },
    "ar": {
        'base_status': 'الأساس: {name}',
        'cmp_diff_content': '≠ محتوى مختلف (نفس الحجم)',
        'cmp_diff_size': '≠ حجم مختلف',
        'cmp_diff_types': '  |  ⚠ أنواع مختلفة: {lv} مقابل {rv} - المقارنة تتم بالنص / البيانات الوصفية المستخرجة',
        'cmp_folders_status': 'المجلدات: {l} ملف يسار، {r} ملف يمين{trunc} - تمت مقارنة {n}',
        'cmp_folders_trunc': ' | تم الاقتطاع إلى 100K ملف',
        'cmp_large': ' | ملف كبير: عرض أول 20,000 سطر',
        'cmp_only_left': 'يسار فقط: {k} ({n} بايت)',
        'cmp_only_right': 'يمين فقط: {k} ({n} بايت)',
        'cmp_same': '✓ متطابق',
        'cmp_same_size_hash_fail': '? نفس الحجم - فشل التجزئة',
        'cmp_same_size_no_hash': '? نفس الحجم - لم يتم التجزئة (أكثر من 50MB)',
        'cmp_scanning': 'جارٍ فحص المجلدات... (البيانات الوصفية فقط، سريع)',
        'cmp_status': 'يسار: {l} [{lv}] ({lt} سطرًا) | يمين: {r} [{rv}] ({rt} سطرًا)',
        'copied_lr': 'تم النسخ من اليسار إلى اليمين',
        'copied_rl': 'تم النسخ من اليمين إلى اليسار',
        'dlg_base': 'افتح الملف الأساسي',
        'dlg_dst_folder': 'مجلد الهدف (مزامنة إلى - الملفات هنا ستُستبدل)',
        'dlg_edit_open': 'افتح ملفًا للتحرير',
        'dlg_left': 'افتح الملف الأيسر',
        'dlg_left_folder': 'مجلد اليسار / المصدر',
        'dlg_left_folder2': 'المجلد الأيسر',
        'dlg_right': 'افتح الملف الأيمن',
        'dlg_right_folder': 'مجلد اليمين / الهدف',
        'dlg_right_folder2': 'المجلد الأيمن',
        'dlg_src_folder': 'مجلد المصدر (مزامنة من)',
        'dlg_version_left': 'الملف الأيسر (الإصدار)',
        'dlg_version_right': 'الملف الأيمن (الإصدار)',
        'edit_label': 'تحرير النص - افتح ملفًا واحدًا، حرّر، احفظ',
        'edit_open_btn': 'افتح ملفًا...',
        'edit_save_btn': 'حفظ',
        'edit_saveas_btn': 'حفظ باسم...',
        'editing_status': 'تحرير: {name}',
        'exported': 'تم التصدير إلى {p}',
        'hint_hex': 'ست عشري: افتح ملفين ثنائيين (.exe / .dll / .bin)',
        'hint_images': 'الصور: افتح صورتين (.png / .jpg / .gif) - الإصدار 1.0 يقارن البيانات الوصفية + التجزئة',
        'hint_media': 'الوسائط: افتح ملفي .mp3 - يقارن وسوم ID3',
        'hint_merge': 'دمج: افتح الأساس واليسار واليمين، ثم دمج تلقائي',
        'hint_registry_win': 'مقارنة السجل: Windows فقط',
        'hint_tables': 'الجداول: افتح ملفي .xlsx / .csv',
        'hint_textedit': 'تحرير النص: افتح ملفًا، حرّر، احفظ',
        'hint_version': 'مقارنة الإصدار: الحجم / التاريخ / التجزئة / النوع',
        'html_offline': '100% دون اتصال',
        'html_title': 'تقرير Kavline',
        'merge_ask': 'تطبيق الدمج؟\nسيتم نسخ {n} ملفًا.\nسيتم تخطي ملفات التعارض.',
        'merge_ask_title': 'دمج المجلدات',
        'merge_auto': 'دمج تلقائي ←',
        'merge_conflict': 'تعارض (تغيّر الطرفان، لم يتم الدمج التلقائي): {k}',
        'merge_copy_lr': 'نسخ اليسار → اليمين: {k}',
        'merge_copy_rl': 'نسخ اليمين → اليسار: {k}',
        'merge_done': 'تم تطبيق دمج المجلدات: تم نسخ {n} ملفًا',
        'merge_frame_label': 'دمج ثلاثي: الأساس / اليسار / اليمين',
        'merge_need': 'الدمج: افتح الأساس واليسار واليمين أولًا',
        'merge_nothing': 'لم يتم دمج أي شيء بعد - انقر فوق دمج تلقائي أولًا',
        'merge_open_base': 'افتح الأساس...',
        'merge_same': 'متطابق: {k}',
        'merge_save': 'حفظ الدمج...',
        'merge_scanning': 'جارٍ الفحص لدمج المجلدات...',
        'merge_status': 'دمج المجلدات: {n} عنصرًا. ملفات التعارض لن تُستبدل.',
        'merged_pane_title': 'نتيجة الدمج (قابلة للتحرير - احل كتل \u202a<<<<<<<\u202c، ثم احفظ الدمج)',
        'merged_saved': 'تم حفظ الدمج في {p}',
        'merged_status': 'تم الدمج: {n} سطرًا، {c} تعارضًا - حلّ كتل \u202a<<<<<<<\u202c، ثم حفظ الدمج',
        'reg_bad_key': '[مفتاح غير صالح: {path}] - استخدم HKEY_...\\Sub\\Key',
        'reg_cannot': '[تعذر فتح {path}: {e}]',
        'reg_compare_btn': 'مقارنة',
        'reg_key': 'المفتاح: {path}',
        'reg_left_label': 'المفتاح الأيسر:',
        'reg_no_winreg': '[winreg غير متاح]',
        'reg_right_label': 'المفتاح الأيمن:',
        'reg_status': 'السجل: {l} سطرًا يسارًا مقابل {r} سطرًا يمينًا',
        'reg_subkey': 'مفتاح فرعي: {name}',
        'reg_title': 'مقارنة السجل',
        'reg_win_only': '[مقارنة السجل لنظام Windows فقط]',
        'reg_value': 'القيمة: {name} = {val} (النوع {typ})',
        'saved_status': 'تم الحفظ: {path}',
        'sync_ask': 'مزامنة {n} ملفًا من المصدر إلى الهدف؟\nسيتم استبدال ملفات الهدف.',
        'sync_ask_title': 'مزامنة المجلدات',
        'sync_copy': 'نسخ المصدر → الهدف: {k}',
        'sync_done': 'تمت مزامنة المجلدات: تم نسخ {n} ملفًا',
        'sync_only_target': 'في الهدف فقط (يُترك كما هو): {k}',
        'sync_overwrite': 'استبدال الهدف: {k}',
        'sync_status': 'مزامنة المجلدات: سيتم نسخ {n} ملفًا إلى الهدف.',
        'unit_bytes': 'بايت',
        'ver_created': 'تم الإنشاء: {dt}',
        'ver_error': '[خطأ: {e}]',
        'ver_ext': 'الامتداد: {ext}',
        'ver_file': 'الملف: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'تم التعديل: {dt}',
        'ver_path': 'المسار: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'ليس ملف PE',
        'ver_pe_yes': 'ملف تنفيذي MZ',
        'ver_size': 'الحجم: {n} بايت',
        'viewer_hex': 'ست عشري',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (نص)',
        'viewer_picture': 'صورة',
        'viewer_table': 'جدول',
        'viewer_table_csv': 'جدول (CSV)',
        'viewer_text': 'نص',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (.doc قديم)',
        'x_album': 'الألبوم (ID3v1): {v}',
        'x_artist': 'الفنان (ID3v1): {v}',
        'x_avg_color': 'اللون المتوسط (32x32): RGB{v}',
        'x_comment': 'التعليق (ID3v1): {v}',
        'x_dims': 'الأبعاد: {w} x {h}',
        'x_dims_fmt': 'الأبعاد: {w} x {h} ({fmt})',
        'x_err': 'خطأ: {e}',
        'x_err_binary': '[خطأ في قراءة ملف ثنائي: {e}]',
        'x_err_docx': '[خطأ في قراءة .docx: {e}]',
        'x_err_image': '[خطأ في قراءة الصورة: {e}]',
        'x_err_mp3': '[خطأ في قراءة MP3: {e}]',
        'x_err_odt': '[خطأ في قراءة .odt: {e}]',
        'x_err_pdf': '[خطأ في قراءة .pdf: {e}]',
        'x_err_xlsx': '[خطأ في قراءة .xlsx: {e}]',
        'x_file': 'الملف: {name}',
        'x_format': 'الصيغة: {v}',
        'x_genre': 'النوع (ID3v1): {v}',
        'x_hex_showing': '[عرض أول {n} من {total} بايت]',
        'x_img_dims_fmt': 'الأبعاد: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: ثبّت Pillow للأبعاد - pip install Pillow]',
        'x_img_note': '[ملاحظة: الإصدار 1.0 يقارن البيانات الوصفية للصورة + التجزئة. المقارنة المرئية على مستوى البكسل مخطط لها في الإصدار 1.1.]',
        'x_line_trunc': ' ... [تم اقتطاع السطر]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'الوضع: {v}',
        'x_mp3_no_tags': '[لم يتم العثور على وسوم ID3]',
        'x_old_doc': '[تنسيق .doc القديم غير مدعوم]',
        'x_old_doc_hint': 'افتح الملف في Word واحفظ باسم → .docx، ثم قارن مرة أخرى.',
        'x_old_xls': '[ملف .xls القديم غير مدعوم - احفظ باسم .xlsx في Excel، ثم قارن]',
        'x_pdf_no_text': '[PDF: لا يوجد نص قابل للاستخراج - PDF ممسوح؟ استخدم مقارنة المجلدات (التجزئة) للتحقق من التطابق]',
        'x_pillow_fail': '[تعذّر على Pillow فتح الصورة: {e}]',
        'x_sheet': '=== ورقة: {name} ===',
        'x_size': 'الحجم: {n} بايت',
        'x_tip_pillow': '[تلميح: pip install Pillow للحصول على معلومات كاملة عن الصورة]',
        'x_title': 'العنوان (ID3v1): {v}',
        'x_year': 'السنة (ID3v1): {v}',
    },
    "es": {
        'base_status': 'Base: {name}',
        'cmp_diff_content': '≠ CONTENIDO DIFERENTE (mismo tamaño)',
        'cmp_diff_size': '≠ TAMAÑO DIFERENTE',
        'cmp_diff_types': '  |  ⚠ Tipos diferentes: {lv} vs {rv} - la comparación es por texto / metadatos extraídos',
        'cmp_folders_status': 'Carpetas: {l} archivos a la izquierda, {r} a la derecha{trunc} - {n} comparados',
        'cmp_folders_trunc': ' | Truncado a 100K archivos',
        'cmp_large': ' | Archivo grande: mostrando las primeras 20,000 líneas',
        'cmp_only_left': 'SOLO IZQUIERDA: {k} ({n} bytes)',
        'cmp_only_right': 'SOLO DERECHA: {k} ({n} bytes)',
        'cmp_same': '✓ IGUAL',
        'cmp_same_size_hash_fail': '? MISMO TAMAÑO - FALLO EL HASH',
        'cmp_same_size_no_hash': '? MISMO TAMAÑO - SIN HASH (>50MB)',
        'cmp_scanning': 'Escaneando carpetas... (solo metadatos, rápido)',
        'cmp_status': 'Izquierda: {l} [{lv}] ({lt} líneas) | Derecha: {r} [{rv}] ({rt} líneas)',
        'copied_lr': 'Copiado de izquierda a derecha',
        'copied_rl': 'Copiado de derecha a izquierda',
        'dlg_base': 'Abrir archivo base',
        'dlg_dst_folder': 'Carpeta de destino (sincronizar A - los archivos aquí se sobrescribirán)',
        'dlg_edit_open': 'Abrir archivo para editar',
        'dlg_left': 'Abrir archivo izquierdo',
        'dlg_left_folder': 'Carpeta izquierda / origen',
        'dlg_left_folder2': 'Carpeta izquierda',
        'dlg_right': 'Abrir archivo derecho',
        'dlg_right_folder': 'Carpeta derecha / destino',
        'dlg_right_folder2': 'Carpeta derecha',
        'dlg_src_folder': 'Carpeta de origen (sincronizar DESDE)',
        'dlg_version_left': 'Archivo izquierdo (versión)',
        'dlg_version_right': 'Archivo derecho (versión)',
        'edit_label': 'Editar texto - abre un archivo, edita, guarda',
        'edit_open_btn': 'Abrir archivo...',
        'edit_save_btn': 'Guardar',
        'edit_saveas_btn': 'Guardar como...',
        'editing_status': 'Editando: {name}',
        'exported': 'Exportado a {p}',
        'hint_hex': 'Hex: abre dos archivos binarios (.exe / .dll / .bin)',
        'hint_images': 'Imágenes: abre dos imágenes (.png / .jpg / .gif) - v1.0 compara metadatos + hash',
        'hint_media': 'Medios: abre dos archivos .mp3 - compara etiquetas ID3',
        'hint_merge': 'Fusionar: abre Base, Izquierda y Derecha, y luego Fusión automática',
        'hint_registry_win': 'Comparación del Registro: solo Windows',
        'hint_tables': 'Tablas: abre dos archivos .xlsx / .csv',
        'hint_textedit': 'Editar texto: abre un archivo, edita, guarda',
        'hint_version': 'Comparación de versión: tamaño / fecha / hash / tipo',
        'html_offline': '100% sin conexión',
        'html_title': 'Informe Kavline',
        'merge_ask': '¿Aplicar fusión?\nSe copiarán {n} archivos.\nSe omitirán los archivos en CONFLICTO.',
        'merge_ask_title': 'Fusión de carpetas',
        'merge_auto': 'Fusión automática →',
        'merge_conflict': 'CONFLICTO (ambos cambiaron, no fusionado automáticamente): {k}',
        'merge_copy_lr': 'COPIAR Izquierda → Derecha: {k}',
        'merge_copy_rl': 'COPIAR Derecha → Izquierda: {k}',
        'merge_done': 'Fusión de carpetas aplicada: {n} archivos copiados',
        'merge_frame_label': 'Fusión a 3 vías: Base / Izquierda / Derecha',
        'merge_need': 'Fusionar: abre primero Base, Izquierda y Derecha',
        'merge_nothing': 'Nada fusionado aún - haz clic primero en Fusión automática',
        'merge_open_base': 'Abrir base...',
        'merge_same': 'IGUAL: {k}',
        'merge_save': 'Guardar fusión...',
        'merge_scanning': 'Escaneando para fusionar carpetas...',
        'merge_status': 'Fusión de carpetas: {n} elementos. Los archivos en CONFLICTO NO se sobrescriben.',
        'merged_pane_title': 'Resultado de la fusión (editable - resuelve los bloques <<<<<<< y luego Guarda la fusión)',
        'merged_saved': 'Fusión guardada en {p}',
        'merged_status': 'Fusionado: {n} líneas, {c} conflicto(s) - resuelve los bloques <<<<<<< y luego Guarda la fusión',
        'reg_bad_key': '[Clave incorrecta: {path}] - usa HKEY_...\\Sub\\Key',
        'reg_cannot': '[No se puede abrir {path}: {e}]',
        'reg_compare_btn': 'Comparar',
        'reg_key': 'Clave: {path}',
        'reg_left_label': 'Clave izquierda:',
        'reg_no_winreg': '[winreg no disponible]',
        'reg_right_label': 'Clave derecha:',
        'reg_status': 'Registro: {l} líneas a la izquierda frente a {r} a la derecha',
        'reg_subkey': 'Subclave: {name}',
        'reg_title': 'Comparación del Registro',
        'reg_win_only': '[Comparación del Registro solo para Windows]',
        'reg_value': 'Valor: {name} = {val} (tipo {typ})',
        'saved_status': 'Guardado: {path}',
        'sync_ask': '¿Sincronizar {n} archivos de origen a destino?\nLos archivos de destino SE sobrescribirán.',
        'sync_ask_title': 'Sincronización de carpetas',
        'sync_copy': 'COPIAR Origen → Destino: {k}',
        'sync_done': 'Sincronización de carpetas lista: {n} archivos copiados',
        'sync_only_target': 'SOLO en destino (se deja como está): {k}',
        'sync_overwrite': 'SOBRESCRIBIR destino: {k}',
        'sync_status': 'Sincronización de carpetas: se copiarían {n} archivos al destino.',
        'unit_bytes': 'bytes',
        'ver_created': 'Creado: {dt}',
        'ver_error': '[Error: {e}]',
        'ver_ext': 'Extensión: {ext}',
        'ver_file': 'Archivo: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'Modificado: {dt}',
        'ver_path': 'Ruta: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'no es un archivo PE',
        'ver_pe_yes': 'Ejecutable MZ',
        'ver_size': 'Tamaño: {n} bytes',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (texto)',
        'viewer_picture': 'Imagen',
        'viewer_table': 'Tabla',
        'viewer_table_csv': 'Tabla (CSV)',
        'viewer_text': 'Texto',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (.doc antiguo)',
        'x_album': 'Álbum (ID3v1): {v}',
        'x_artist': 'Artista (ID3v1): {v}',
        'x_avg_color': 'Color medio (32x32): RGB{v}',
        'x_comment': 'Comentario (ID3v1): {v}',
        'x_dims': 'Dimensiones: {w} x {h}',
        'x_dims_fmt': 'Dimensiones: {w} x {h} ({fmt})',
        'x_err': 'Error: {e}',
        'x_err_binary': '[Error al leer el archivo binario: {e}]',
        'x_err_docx': '[Error al leer .docx: {e}]',
        'x_err_image': '[Error al leer la imagen: {e}]',
        'x_err_mp3': '[Error al leer MP3: {e}]',
        'x_err_odt': '[Error al leer .odt: {e}]',
        'x_err_pdf': '[Error al leer .pdf: {e}]',
        'x_err_xlsx': '[Error al leer .xlsx: {e}]',
        'x_file': 'Archivo: {name}',
        'x_format': 'Formato: {v}',
        'x_genre': 'Género (ID3v1): {v}',
        'x_hex_showing': '[Mostrando los primeros {n} de {total} bytes]',
        'x_img_dims_fmt': 'Dimensiones: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: instala Pillow para dimensiones - pip install Pillow]',
        'x_img_note': '[Nota: v1.0 compara metadatos de imagen + hash. La comparación visual a nivel de píxel está prevista para v1.1.]',
        'x_line_trunc': ' ... [línea truncada]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'Modo: {v}',
        'x_mp3_no_tags': '[No se encontraron etiquetas ID3]',
        'x_old_doc': '[El formato .doc antiguo no es compatible]',
        'x_old_doc_hint': 'Abre el archivo en Word y Guarda como → .docx, luego compara de nuevo.',
        'x_old_xls': '[.xls antiguo no compatible - Guarda como .xlsx en Excel y luego compara]',
        'x_pdf_no_text': '[PDF: sin texto extraíble - ¿PDF escaneado? Usa Comparación de carpetas (hash) para comprobar si son idénticos]',
        'x_pillow_fail': '[Pillow no pudo abrir la imagen: {e}]',
        'x_sheet': '=== Hoja: {name} ===',
        'x_size': 'Tamaño: {n} bytes',
        'x_tip_pillow': '[Consejo: pip install Pillow para información completa de la imagen]',
        'x_title': 'Título (ID3v1): {v}',
        'x_year': 'Año (ID3v1): {v}',
    },
    "pt": {
        'base_status': 'Base: {name}',
        'cmp_diff_content': '≠ CONTEÚDO DIFERENTE (mesmo tamanho)',
        'cmp_diff_size': '≠ TAMANHO DIFERENTE',
        'cmp_diff_types': '  |  ⚠ Tipos diferentes: {lv} vs {rv} - a comparação é por texto / metadados extraídos',
        'cmp_folders_status': 'Pastas: {l} arquivos à esquerda, {r} à direita{trunc} - {n} comparados',
        'cmp_folders_trunc': ' | Truncado para 100K arquivos',
        'cmp_large': ' | Arquivo grande: mostrando as primeiras 20,000 linhas',
        'cmp_only_left': 'SÓ À ESQUERDA: {k} ({n} bytes)',
        'cmp_only_right': 'SÓ À DIREITA: {k} ({n} bytes)',
        'cmp_same': '✓ IGUAL',
        'cmp_same_size_hash_fail': '? MESMO TAMANHO - FALHA NO HASH',
        'cmp_same_size_no_hash': '? MESMO TAMANHO - SEM HASH (>50MB)',
        'cmp_scanning': 'Verificando pastas... (somente metadados, rápido)',
        'cmp_status': 'Esquerda: {l} [{lv}] ({lt} linhas) | Direita: {r} [{rv}] ({rt} linhas)',
        'copied_lr': 'Copiado da esquerda para a direita',
        'copied_rl': 'Copiado da direita para a esquerda',
        'dlg_base': 'Abrir arquivo base',
        'dlg_dst_folder': 'Pasta de destino (sincronizar PARA - os arquivos aqui serão substituídos)',
        'dlg_edit_open': 'Abrir arquivo para editar',
        'dlg_left': 'Abrir arquivo esquerdo',
        'dlg_left_folder': 'Pasta esquerda / origem',
        'dlg_left_folder2': 'Pasta esquerda',
        'dlg_right': 'Abrir arquivo direito',
        'dlg_right_folder': 'Pasta direita / destino',
        'dlg_right_folder2': 'Pasta direita',
        'dlg_src_folder': 'Pasta de origem (sincronizar DE)',
        'dlg_version_left': 'Arquivo esquerdo (versão)',
        'dlg_version_right': 'Arquivo direito (versão)',
        'edit_label': 'Editar texto - abra um arquivo, edite, salve',
        'edit_open_btn': 'Abrir arquivo...',
        'edit_save_btn': 'Salvar',
        'edit_saveas_btn': 'Salvar como...',
        'editing_status': 'Editando: {name}',
        'exported': 'Exportado para {p}',
        'hint_hex': 'Hex: abra dois arquivos binários (.exe / .dll / .bin)',
        'hint_images': 'Imagens: abra duas imagens (.png / .jpg / .gif) - a v1.0 compara metadados + hash',
        'hint_media': 'Mídia: abra dois arquivos .mp3 - compara tags ID3',
        'hint_merge': 'Mesclar: abra Base, Esquerda e Direita e depois Mesclagem automática',
        'hint_registry_win': 'Comparação do Registro: somente Windows',
        'hint_tables': 'Tabelas: abra dois arquivos .xlsx / .csv',
        'hint_textedit': 'Editar texto: abra um arquivo, edite, salve',
        'hint_version': 'Comparação de versão: tamanho / data / hash / tipo',
        'html_offline': '100% Offline',
        'html_title': 'Relatório Kavline',
        'merge_ask': 'Aplicar mesclagem?\n{n} arquivos serão copiados.\nArquivos em CONFLITO serão ignorados.',
        'merge_ask_title': 'Mesclagem de pastas',
        'merge_auto': 'Mesclagem automática →',
        'merge_conflict': 'CONFLITO (ambos alterados, não mesclado automaticamente): {k}',
        'merge_copy_lr': 'COPIAR Esquerda → Direita: {k}',
        'merge_copy_rl': 'COPIAR Direita → Esquerda: {k}',
        'merge_done': 'Mesclagem de pastas aplicada: {n} arquivos copiados',
        'merge_frame_label': 'Mesclagem de 3 vias: Base / Esquerda / Direita',
        'merge_need': 'Mesclar: abra primeiro Base, Esquerda e Direita',
        'merge_nothing': 'Nada mesclado ainda - clique primeiro em Mesclagem automática',
        'merge_open_base': 'Abrir base...',
        'merge_same': 'IGUAL: {k}',
        'merge_save': 'Salvar mesclagem...',
        'merge_scanning': 'Verificando para mesclar pastas...',
        'merge_status': 'Mesclagem de pastas: {n} itens. Arquivos em CONFLITO NÃO são substituídos.',
        'merged_pane_title': 'Resultado da mesclagem (editável - resolva os blocos <<<<<<< e depois Salve a mesclagem)',
        'merged_saved': 'Mesclagem salva em {p}',
        'merged_status': 'Mesclado: {n} linhas, {c} conflito(s) - resolva os blocos <<<<<<< e depois Salve a mesclagem',
        'reg_bad_key': '[Chave inválida: {path}] - use HKEY_...\\Sub\\Key',
        'reg_cannot': '[Não foi possível abrir {path}: {e}]',
        'reg_compare_btn': 'Comparar',
        'reg_key': 'Chave: {path}',
        'reg_left_label': 'Chave esquerda:',
        'reg_no_winreg': '[winreg indisponível]',
        'reg_right_label': 'Chave direita:',
        'reg_status': 'Registro: {l} linhas à esquerda vs {r} linhas à direita',
        'reg_subkey': 'Subchave: {name}',
        'reg_title': 'Comparação do Registro',
        'reg_win_only': '[Comparação do Registro somente no Windows]',
        'reg_value': 'Valor: {name} = {val} (tipo {typ})',
        'saved_status': 'Salvo: {path}',
        'sync_ask': 'Sincronizar {n} arquivos da origem para o destino?\nOs arquivos de destino SERÃO substituídos.',
        'sync_ask_title': 'Sincronização de pastas',
        'sync_copy': 'COPIAR Origem → Destino: {k}',
        'sync_done': 'Sincronização de pastas concluída: {n} arquivos copiados',
        'sync_only_target': 'SÓ no destino (deixado como está): {k}',
        'sync_overwrite': 'SUBSTITUIR destino: {k}',
        'sync_status': 'Sincronização de pastas: {n} arquivos seriam copiados para o destino.',
        'unit_bytes': 'bytes',
        'ver_created': 'Criado: {dt}',
        'ver_error': '[Erro: {e}]',
        'ver_ext': 'Extensão: {ext}',
        'ver_file': 'Arquivo: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'Modificado: {dt}',
        'ver_path': 'Caminho: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'não é um arquivo PE',
        'ver_pe_yes': 'Executável MZ',
        'ver_size': 'Tamanho: {n} bytes',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (texto)',
        'viewer_picture': 'Imagem',
        'viewer_table': 'Tabela',
        'viewer_table_csv': 'Tabela (CSV)',
        'viewer_text': 'Texto',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (.doc antigo)',
        'x_album': 'Álbum (ID3v1): {v}',
        'x_artist': 'Artista (ID3v1): {v}',
        'x_avg_color': 'Cor média (32x32): RGB{v}',
        'x_comment': 'Comentário (ID3v1): {v}',
        'x_dims': 'Dimensões: {w} x {h}',
        'x_dims_fmt': 'Dimensões: {w} x {h} ({fmt})',
        'x_err': 'Erro: {e}',
        'x_err_binary': '[Erro ao ler o arquivo binário: {e}]',
        'x_err_docx': '[Erro ao ler .docx: {e}]',
        'x_err_image': '[Erro ao ler a imagem: {e}]',
        'x_err_mp3': '[Erro ao ler MP3: {e}]',
        'x_err_odt': '[Erro ao ler .odt: {e}]',
        'x_err_pdf': '[Erro ao ler .pdf: {e}]',
        'x_err_xlsx': '[Erro ao ler .xlsx: {e}]',
        'x_file': 'Arquivo: {name}',
        'x_format': 'Formato: {v}',
        'x_genre': 'Gênero (ID3v1): {v}',
        'x_hex_showing': '[Mostrando os primeiros {n} de {total} bytes]',
        'x_img_dims_fmt': 'Dimensões: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: instale Pillow para dimensões - pip install Pillow]',
        'x_img_note': '[Nota: a v1.0 compara metadados de imagem + hash. A comparação visual em nível de pixel está planejada para a v1.1.]',
        'x_line_trunc': ' ... [linha truncada]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'Modo: {v}',
        'x_mp3_no_tags': '[Nenhuma tag ID3 encontrada]',
        'x_old_doc': '[O formato .doc antigo não é compatível]',
        'x_old_doc_hint': 'Abra o arquivo no Word e Salve como → .docx, depois compare novamente.',
        'x_old_xls': '[.xls antigo não é compatível - Salve como .xlsx no Excel e depois compare]',
        'x_pdf_no_text': '[PDF: sem texto extraível - PDF digitalizado? Use Comparação de pastas (hash) para verificar se são idênticos]',
        'x_pillow_fail': '[Pillow não conseguiu abrir a imagem: {e}]',
        'x_sheet': '=== Planilha: {name} ===',
        'x_size': 'Tamanho: {n} bytes',
        'x_tip_pillow': '[Dica: pip install Pillow para informações completas da imagem]',
        'x_title': 'Título (ID3v1): {v}',
        'x_year': 'Ano (ID3v1): {v}',
    },
    "it": {
        'base_status': 'Base: {name}',
        'cmp_diff_content': '≠ CONTENUTO DIVERSO (stessa dimensione)',
        'cmp_diff_size': '≠ DIMENSIONE DIVERSA',
        'cmp_diff_types': '  |  ⚠ Tipi diversi: {lv} vs {rv} - il confronto avviene sul testo / metadati estratti',
        'cmp_folders_status': 'Cartelle: {l} file a sinistra, {r} file a destra{trunc} - {n} confrontati',
        'cmp_folders_trunc': ' | Troncato a 100K file',
        'cmp_large': ' | File grande: mostrate le prime 20.000 righe',
        'cmp_only_left': 'SOLO A SINISTRA: {k} ({n} byte)',
        'cmp_only_right': 'SOLO A DESTRA: {k} ({n} byte)',
        'cmp_same': '✓ UGUALE',
        'cmp_same_size_hash_fail': '? STESSA DIMENSIONE - HASH NON RIUSCITO',
        'cmp_same_size_no_hash': '? STESSA DIMENSIONE - HASH NON CALCOLATO (>50MB)',
        'cmp_scanning': 'Scansione cartelle... (solo metadati, veloce)',
        'cmp_status': 'Sinistra: {l} [{lv}] ({lt} righe) | Destra: {r} [{rv}] ({rt} righe)',
        'copied_lr': 'Copiato da sinistra a destra',
        'copied_rl': 'Copiato da destra a sinistra',
        'dlg_base': 'Apri file base',
        'dlg_dst_folder': 'Cartella destinazione (sincronizza A - i file qui saranno sovrascritti)',
        'dlg_edit_open': 'Apri file da modificare',
        'dlg_left': 'Apri file sinistro',
        'dlg_left_folder': 'Cartella sinistra / origine',
        'dlg_left_folder2': 'Cartella sinistra',
        'dlg_right': 'Apri file destro',
        'dlg_right_folder': 'Cartella destra / destinazione',
        'dlg_right_folder2': 'Cartella destra',
        'dlg_src_folder': 'Cartella origine (sincronizza DA)',
        'dlg_version_left': 'File sinistro (versione)',
        'dlg_version_right': 'File destro (versione)',
        'edit_label': 'Modifica testo - apri un file, modifica, salva',
        'edit_open_btn': 'Apri file...',
        'edit_save_btn': 'Salva',
        'edit_saveas_btn': 'Salva con nome...',
        'editing_status': 'Modifica: {name}',
        'exported': 'Esportato in {p}',
        'hint_hex': 'Hex: apri due file binari (.exe / .dll / .bin)',
        'hint_images': 'Immagini: apri due immagini (.png / .jpg / .gif) - la v1.0 confronta metadati + hash',
        'hint_media': 'Media: apri due file .mp3 - confronta i tag ID3',
        'hint_merge': 'Unione: apri Base, Sinistra e Destra, poi Unione automatica',
        'hint_registry_win': 'Confronto Registro: solo Windows',
        'hint_tables': 'Tabelle: apri due file .xlsx / .csv',
        'hint_textedit': 'Modifica testo: apri un file, modifica, salva',
        'hint_version': 'Confronto versione: dimensione / data / hash / tipo',
        'html_offline': '100% Offline',
        'html_title': 'Rapporto Kavline',
        'merge_ask': "Applicare l'unione?\n{n} file saranno copiati.\nI file in CONFLITTO saranno ignorati.",
        'merge_ask_title': 'Unione cartelle',
        'merge_auto': 'Unione automatica →',
        'merge_conflict': 'CONFLITTO (entrambi modificati, non uniti automaticamente): {k}',
        'merge_copy_lr': 'COPIA Sinistra → Destra: {k}',
        'merge_copy_rl': 'COPIA Destra → Sinistra: {k}',
        'merge_done': 'Unione cartelle applicata: {n} file copiati',
        'merge_frame_label': 'Unione a 3 vie: Base / Sinistra / Destra',
        'merge_need': 'Unione: apri prima Base, Sinistra e Destra',
        'merge_nothing': 'Ancora niente di unito - fai prima clic su Unione automatica',
        'merge_open_base': 'Apri base...',
        'merge_same': 'UGUALE: {k}',
        'merge_save': 'Salva unione...',
        'merge_scanning': 'Scansione per unione cartelle...',
        'merge_status': 'Unione cartelle: {n} elementi. I file in CONFLITTO NON saranno sovrascritti.',
        'merged_pane_title': 'Risultato unione (modificabile - risolvi i blocchi <<<<<<<, poi Salva unione)',
        'merged_saved': 'Unione salvata in {p}',
        'merged_status': 'Unito: {n} righe, {c} conflitto/i - risolvi i blocchi <<<<<<<, poi Salva unione',
        'reg_bad_key': '[Chiave non valida: {path}] - usa HKEY_...\\Sub\\Key',
        'reg_cannot': '[Impossibile aprire {path}: {e}]',
        'reg_compare_btn': 'Confronta',
        'reg_key': 'Chiave: {path}',
        'reg_left_label': 'Chiave sinistra:',
        'reg_no_winreg': '[winreg non disponibile]',
        'reg_right_label': 'Chiave destra:',
        'reg_status': 'Registro: {l} righe a sinistra vs {r} righe a destra',
        'reg_subkey': 'Sottochiave: {name}',
        'reg_title': 'Confronto Registro',
        'reg_win_only': '[Confronto Registro solo su Windows]',
        'reg_value': 'Valore: {name} = {val} (tipo {typ})',
        'saved_status': 'Salvato: {path}',
        'sync_ask': "Sincronizzare {n} file dall'origine alla destinazione?\nI file di destinazione SARANNO sovrascritti.",
        'sync_ask_title': 'Sincronizzazione cartelle',
        'sync_copy': 'COPIA Origine → Destinazione: {k}',
        'sync_done': 'Sincronizzazione cartelle completata: {n} file copiati',
        'sync_only_target': "SOLO nella destinazione (lasciato com'è): {k}",
        'sync_overwrite': 'SOVRASCRIVI destinazione: {k}',
        'sync_status': 'Sincronizzazione cartelle: {n} file verrebbero copiati nella destinazione.',
        'unit_bytes': 'byte',
        'ver_created': 'Creato: {dt}',
        'ver_error': '[Errore: {e}]',
        'ver_ext': 'Estensione: {ext}',
        'ver_file': 'File: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'Modificato: {dt}',
        'ver_path': 'Percorso: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'non è un file PE',
        'ver_pe_yes': 'Eseguibile MZ',
        'ver_size': 'Dimensione: {n} byte',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (testo)',
        'viewer_picture': 'Immagine',
        'viewer_table': 'Tabella',
        'viewer_table_csv': 'Tabella (CSV)',
        'viewer_text': 'Testo',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (vecchio .doc)',
        'x_album': 'Album (ID3v1): {v}',
        'x_artist': 'Artista (ID3v1): {v}',
        'x_avg_color': 'Colore medio (32x32): RGB{v}',
        'x_comment': 'Commento (ID3v1): {v}',
        'x_dims': 'Dimensioni: {w} x {h}',
        'x_dims_fmt': 'Dimensioni: {w} x {h} ({fmt})',
        'x_err': 'Errore: {e}',
        'x_err_binary': '[Errore lettura file binario: {e}]',
        'x_err_docx': '[Errore lettura .docx: {e}]',
        'x_err_image': '[Errore lettura immagine: {e}]',
        'x_err_mp3': '[Errore lettura MP3: {e}]',
        'x_err_odt': '[Errore lettura .odt: {e}]',
        'x_err_pdf': '[Errore lettura .pdf: {e}]',
        'x_err_xlsx': '[Errore lettura .xlsx: {e}]',
        'x_file': 'File: {name}',
        'x_format': 'Formato: {v}',
        'x_genre': 'Genere (ID3v1): {v}',
        'x_hex_showing': '[Mostrati i primi {n} di {total} byte]',
        'x_img_dims_fmt': 'Dimensioni: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: installa Pillow per le dimensioni - pip install Pillow]',
        'x_img_note': '[Nota: la v1.0 confronta metadati immagine + hash. La diff visiva a livello di pixel è prevista per la v1.1.]',
        'x_line_trunc': ' ... [riga troncata]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'Modalità: {v}',
        'x_mp3_no_tags': '[Nessun tag ID3 trovato]',
        'x_old_doc': '[Vecchio formato .doc non supportato]',
        'x_old_doc_hint': 'Apri il file in Word e Salva con nome → .docx, poi confronta di nuovo.',
        'x_old_xls': '[Vecchio .xls non supportato - Salva come .xlsx in Excel, poi confronta]',
        'x_pdf_no_text': '[PDF: nessun testo estraibile - PDF scansionato? Usa Confronto cartelle (hash) per verificare se sono identici]',
        'x_pillow_fail': "[Pillow non ha potuto aprire l'immagine: {e}]",
        'x_sheet': '=== Foglio: {name} ===',
        'x_size': 'Dimensione: {n} byte',
        'x_tip_pillow': "[Suggerimento: pip install Pillow per le info complete sull'immagine]",
        'x_title': 'Titolo (ID3v1): {v}',
        'x_year': 'Anno (ID3v1): {v}',
    },
    "ru": {
        'base_status': 'База: {name}',
        'cmp_diff_content': '≠ РАЗНОЕ СОДЕРЖИМОЕ (тот же размер)',
        'cmp_diff_size': '≠ РАЗНЫЙ РАЗМЕР',
        'cmp_diff_types': '  |  ⚠ Разные типы: {lv} vs {rv} - сравнение по извлечённому тексту / метаданным',
        'cmp_folders_status': 'Папки: {l} файлов слева, {r} файлов справа{trunc} - сравнено {n}',
        'cmp_folders_trunc': ' | Обрезано до 100K файлов',
        'cmp_large': ' | Большой файл: показаны первые 20 000 строк',
        'cmp_only_left': 'ТОЛЬКО СЛЕВА: {k} ({n} байт)',
        'cmp_only_right': 'ТОЛЬКО СПРАВА: {k} ({n} байт)',
        'cmp_same': '✓ ОДИНАКОВЫЙ',
        'cmp_same_size_hash_fail': '? ТОТ ЖЕ РАЗМЕР - ОШИБКА ХЕША',
        'cmp_same_size_no_hash': '? ТОТ ЖЕ РАЗМЕР - ХЕШ НЕ ПОСЧИТАН (>50MB)',
        'cmp_scanning': 'Сканирование папок... (только метаданные, быстро)',
        'cmp_status': 'Слева: {l} [{lv}] ({lt} строк) | Справа: {r} [{rv}] ({rt} строк)',
        'copied_lr': 'Скопировано слева направо',
        'copied_rl': 'Скопировано справа налево',
        'dlg_base': 'Открыть базовый файл',
        'dlg_dst_folder': 'Целевая папка (синхронизация В - файлы здесь будут перезаписаны)',
        'dlg_edit_open': 'Открыть файл для редактирования',
        'dlg_left': 'Открыть левый файл',
        'dlg_left_folder': 'Левая / исходная папка',
        'dlg_left_folder2': 'Левая папка',
        'dlg_right': 'Открыть правый файл',
        'dlg_right_folder': 'Правая / целевая папка',
        'dlg_right_folder2': 'Правая папка',
        'dlg_src_folder': 'Исходная папка (синхронизация ИЗ)',
        'dlg_version_left': 'Левый файл (версия)',
        'dlg_version_right': 'Правый файл (версия)',
        'edit_label': 'Редактирование текста - откройте файл, измените, сохраните',
        'edit_open_btn': 'Открыть файл...',
        'edit_save_btn': 'Сохранить',
        'edit_saveas_btn': 'Сохранить как...',
        'editing_status': 'Редактирование: {name}',
        'exported': 'Экспортировано в {p}',
        'hint_hex': 'Hex: откройте два бинарных файла (.exe / .dll / .bin)',
        'hint_images': 'Изображения: откройте два изображения (.png / .jpg / .gif) - v1.0 сравнивает метаданные + хеш',
        'hint_media': 'Медиа: откройте два файла .mp3 - сравнивает теги ID3',
        'hint_merge': 'Слияние: откройте базу, левую и правую версии, затем Автослияние',
        'hint_registry_win': 'Сравнение реестра: только Windows',
        'hint_tables': 'Таблицы: откройте два файла .xlsx / .csv',
        'hint_textedit': 'Редактирование текста: откройте файл, измените, сохраните',
        'hint_version': 'Сравнение версий: размер / дата / хеш / тип',
        'html_offline': '100% офлайн',
        'html_title': 'Отчёт Kavline',
        'merge_ask': 'Применить слияние?\nБудет скопировано файлов: {n}.\nФайлы с КОНФЛИКТОМ будут пропущены.',
        'merge_ask_title': 'Слияние папок',
        'merge_auto': 'Автослияние →',
        'merge_conflict': 'КОНФЛИКТ (обе изменены, не объединены автоматически): {k}',
        'merge_copy_lr': 'КОПИРОВАТЬ слева → вправо: {k}',
        'merge_copy_rl': 'КОПИРОВАТЬ справа → влево: {k}',
        'merge_done': 'Слияние папок применено: скопировано файлов: {n}',
        'merge_frame_label': 'Трёхстороннее слияние: База / Слева / Справа',
        'merge_need': 'Слияние: сначала откройте базу, левую и правую версии',
        'merge_nothing': 'Ещё ничего не объединено - сначала нажмите Автослияние',
        'merge_open_base': 'Открыть базу...',
        'merge_same': 'ОДИНАКОВЫЙ: {k}',
        'merge_save': 'Сохранить слияние...',
        'merge_scanning': 'Сканирование для слияния папок...',
        'merge_status': 'Слияние папок: {n} элементов. Файлы с КОНФЛИКТОМ НЕ перезаписываются.',
        'merged_pane_title': 'Результат слияния (можно редактировать - разрешите блоки <<<<<<< и нажмите Сохранить слияние)',
        'merged_saved': 'Слияние сохранено в {p}',
        'merged_status': 'Объединено: {n} строк, конфликтов: {c} - разрешите блоки <<<<<<<, затем Сохранить слияние',
        'reg_bad_key': '[Неверный ключ: {path}] - используйте HKEY_...\\Sub\\Key',
        'reg_cannot': '[Не удаётся открыть {path}: {e}]',
        'reg_compare_btn': 'Сравнить',
        'reg_key': 'Ключ: {path}',
        'reg_left_label': 'Левый ключ:',
        'reg_no_winreg': '[winreg недоступен]',
        'reg_right_label': 'Правый ключ:',
        'reg_status': 'Реестр: {l} строк слева против {r} строк справа',
        'reg_subkey': 'Подключ: {name}',
        'reg_title': 'Сравнение реестра',
        'reg_win_only': '[Сравнение реестра только в Windows]',
        'reg_value': 'Значение: {name} = {val} (тип {typ})',
        'saved_status': 'Сохранено: {path}',
        'sync_ask': 'Синхронизировать {n} файлов из источника в цель?\nФайлы цели БУДУТ перезаписаны.',
        'sync_ask_title': 'Синхронизация папок',
        'sync_copy': 'КОПИРОВАТЬ источник → цель: {k}',
        'sync_done': 'Синхронизация папок завершена: скопировано файлов: {n}',
        'sync_only_target': 'ТОЛЬКО в цели (оставлен как есть): {k}',
        'sync_overwrite': 'ПЕРЕЗАПИСАТЬ цель: {k}',
        'sync_status': 'Синхронизация папок: {n} файлов будет скопировано в цель.',
        'unit_bytes': 'байт',
        'ver_created': 'Создан: {dt}',
        'ver_error': '[Ошибка: {e}]',
        'ver_ext': 'Расширение: {ext}',
        'ver_file': 'Файл: {name}',
        'ver_md5': 'MD5: {h}',
        'ver_modified': 'Изменён: {dt}',
        'ver_path': 'Путь: {path}',
        'ver_pe': 'PE: {v}',
        'ver_pe_no': 'не PE-файл',
        'ver_pe_yes': 'Исполняемый MZ',
        'ver_size': 'Размер: {n} байт',
        'viewer_hex': 'Hex',
        'viewer_mp3': 'MP3',
        'viewer_odt': 'ODT',
        'viewer_pdf': 'PDF (текст)',
        'viewer_picture': 'Изображение',
        'viewer_table': 'Таблица',
        'viewer_table_csv': 'Таблица (CSV)',
        'viewer_text': 'Текст',
        'viewer_word': 'Word',
        'viewer_word_old': 'Word (старый .doc)',
        'x_album': 'Альбом (ID3v1): {v}',
        'x_artist': 'Исполнитель (ID3v1): {v}',
        'x_avg_color': 'Средний цвет (32x32): RGB{v}',
        'x_comment': 'Комментарий (ID3v1): {v}',
        'x_dims': 'Размеры: {w} x {h}',
        'x_dims_fmt': 'Размеры: {w} x {h} ({fmt})',
        'x_err': 'Ошибка: {e}',
        'x_err_binary': '[Ошибка чтения бинарного файла: {e}]',
        'x_err_docx': '[Ошибка чтения .docx: {e}]',
        'x_err_image': '[Ошибка чтения изображения: {e}]',
        'x_err_mp3': '[Ошибка чтения MP3: {e}]',
        'x_err_odt': '[Ошибка чтения .odt: {e}]',
        'x_err_pdf': '[Ошибка чтения .pdf: {e}]',
        'x_err_xlsx': '[Ошибка чтения .xlsx: {e}]',
        'x_file': 'Файл: {name}',
        'x_format': 'Формат: {v}',
        'x_genre': 'Жанр (ID3v1): {v}',
        'x_hex_showing': '[Показаны первые {n} из {total} байт]',
        'x_img_dims_fmt': 'Размеры: {w} x {h} ({fmt})',
        'x_jpeg': '[JPEG: установите Pillow для размеров - pip install Pillow]',
        'x_img_note': '[Примечание: v1.0 сравнивает метаданные изображения + хеш. Визуальное сравнение на уровне пикселей запланировано в v1.1.]',
        'x_line_trunc': ' ... [строка обрезана]',
        'x_md5': 'MD5: {h}',
        'x_mode': 'Режим: {v}',
        'x_mp3_no_tags': '[Теги ID3 не найдены]',
        'x_old_doc': '[Старый формат .doc не поддерживается]',
        'x_old_doc_hint': 'Откройте файл в Word и сохраните как → .docx, затем сравните снова.',
        'x_old_xls': '[Старый .xls не поддерживается - сохраните как .xlsx в Excel, затем сравните]',
        'x_pdf_no_text': '[PDF: нет извлекаемого текста - отсканированный PDF? Используйте сравнение папок (хеш) для проверки идентичности]',
        'x_pillow_fail': '[Pillow не смогла открыть изображение: {e}]',
        'x_sheet': '=== Лист: {name} ===',
        'x_size': 'Размер: {n} байт',
        'x_tip_pillow': '[Совет: pip install Pillow для полной информации об изображении]',
        'x_title': 'Название (ID3v1): {v}',
        'x_year': 'Год (ID3v1): {v}',
    },
}
for _code, _extra in EXTRA_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_extra)

# Confirmation dialogs that were missing from every language, so .get()
# always fell back to the English defaults: the Copy Left / Copy Right
# confirm and the close-with-unsaved-changes ask. Same merge pattern as
# MENU_STRINGS.
DIALOG_STRINGS = {
 "en": {"copy_ask_title": "Overwrite file?",
  "copy_ask_rl": "Copy RIGHT over LEFT?\nThe LEFT file will be replaced. A .bak backup is created first.",
  "copy_ask_lr": "Copy LEFT over RIGHT?\nThe RIGHT file will be replaced. A .bak backup is created first.",
  "close_ask_title": "Unsaved changes", "close_ask": "Save changes before closing?", "merge_rerun_dirty_ask": "The merged result has unsaved edits. Save it before merging again?"},
 "he": {"copy_ask_title": "לדרוס את הקובץ?",
  "copy_ask_rl": "להעתיק את ימין על שמאל?\nהקובץ משמאל יוחלף. קודם ייווצר גיבוי .bak.",
  "copy_ask_lr": "להעתיק את שמאל על ימין?\nהקובץ מימין יוחלף. קודם ייווצר גיבוי .bak.",
  "close_ask_title": "שינויים שלא נשמרו", "close_ask": "לשמור את השינויים לפני הסגירה?", "merge_rerun_dirty_ask": "לתוצאת המיזוג יש שינויים שלא נשמרו. לשמור אותה לפני מיזוג חוזר?"},
 "de": {"copy_ask_title": "Datei überschreiben?",
  "copy_ask_rl": "RECHTS über LINKS kopieren?\nDie LINKE Datei wird ersetzt. Zuerst wird eine .bak-Sicherung erstellt.",
  "copy_ask_lr": "LINKS über RECHTS kopieren?\nDie RECHTE Datei wird ersetzt. Zuerst wird eine .bak-Sicherung erstellt.",
  "close_ask_title": "Nicht gespeicherte Änderungen", "close_ask": "Änderungen vor dem Schließen speichern?", "merge_rerun_dirty_ask": "Das Zusammenführungsergebnis hat ungespeicherte Änderungen. Vor dem erneuten Zusammenführen speichern?"},
 "fr": {"copy_ask_title": "Écraser le fichier ?",
  "copy_ask_rl": "Copier la DROITE sur la GAUCHE ?\nLe fichier de GAUCHE sera remplacé. Une sauvegarde .bak est d'abord créée.",
  "copy_ask_lr": "Copier la GAUCHE sur la DROITE ?\nLe fichier de DROITE sera remplacé. Une sauvegarde .bak est d'abord créée.",
  "close_ask_title": "Modifications non enregistrées", "close_ask": "Enregistrer les modifications avant de fermer ?", "merge_rerun_dirty_ask": "Le résultat de la fusion contient des modifications non enregistrées. L’enregistrer avant de fusionner à nouveau ?"},
 "ar": {"copy_ask_title": "استبدال الملف؟",
  "copy_ask_rl": "نسخ اليمين فوق اليسار؟\nسيتم استبدال الملف الأيسر. سيتم إنشاء نسخة احتياطية .bak أولاً.",
  "copy_ask_lr": "نسخ اليسار فوق اليمين؟\nسيتم استبدال الملف الأيمن. سيتم إنشاء نسخة احتياطية .bak أولاً.",
  "close_ask_title": "تغييرات غير محفوظة", "close_ask": "حفظ التغييرات قبل الإغلاق؟", "merge_rerun_dirty_ask": "نتيجة الدمج بها تعديلات غير محفوظة. هل تريد حفظها قبل الدمج مرة أخرى؟"},
 "es": {"copy_ask_title": "¿Sobrescribir el archivo?",
  "copy_ask_rl": "¿Copiar la DERECHA sobre la IZQUIERDA?\nEl archivo IZQUIERDO será reemplazado. Primero se crea una copia .bak.",
  "copy_ask_lr": "¿Copiar la IZQUIERDA sobre la DERECHA?\nEl archivo DERECHO será reemplazado. Primero se crea una copia .bak.",
  "close_ask_title": "Cambios sin guardar", "close_ask": "¿Guardar los cambios antes de cerrar?", "merge_rerun_dirty_ask": "El resultado de la fusión tiene cambios sin guardar. ¿Guardarlo antes de fusionar de nuevo?"},
 "pt": {"copy_ask_title": "Substituir o arquivo?",
  "copy_ask_rl": "Copiar a DIREITA sobre a ESQUERDA?\nO arquivo ESQUERDO será substituído. Primeiro será criada uma cópia .bak.",
  "copy_ask_lr": "Copiar a ESQUERDA sobre a DIREITA?\nO arquivo DIREITO será substituído. Primeiro será criada uma cópia .bak.",
  "close_ask_title": "Alterações não salvas", "close_ask": "Salvar as alterações antes de fechar?", "merge_rerun_dirty_ask": "O resultado da mesclagem tem alterações não salvas. Salvá-lo antes de mesclar novamente?"},
 "it": {"copy_ask_title": "Sovrascrivere il file?",
  "copy_ask_rl": "Copiare DESTRA su SINISTRA?\nIl file di SINISTRA sarà sostituito. Prima verrà creato un backup .bak.",
  "copy_ask_lr": "Copiare SINISTRA su DESTRA?\nIl file di DESTRA sarà sostituito. Prima verrà creato un backup .bak.",
  "close_ask_title": "Modifiche non salvate", "close_ask": "Salvare le modifiche prima di chiudere?", "merge_rerun_dirty_ask": "Il risultato dell’unione ha modifiche non salvaste. Salvarlo prima di unire di nuovo?"},
 "ru": {"copy_ask_title": "Перезаписать файл?",
  "copy_ask_rl": "Скопировать СПРАВА налево?\nЛевый файл будет заменён. Сначала будет создана резервная копия .bak.",
  "copy_ask_lr": "Скопировать СЛЕВА направо?\nПравый файл будет заменён. Сначала будет создана резервная копия .bak.",
  "close_ask_title": "Несохранённые изменения", "close_ask": "Сохранить изменения перед закрытием?", "merge_rerun_dirty_ask": "Результат слияния содержит несохранённые правки. Сохранить его перед повторным слиянием?"},
}
for _code, _dlg in DIALOG_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_dlg)

# Compare-toolbar controls that were created with hardcoded English and
# never re-translated on language change: Ignore whitespace / Ignore case /
# Wrap on-off / Find. Same merge pattern as MENU_STRINGS.
TOOLBAR_STRINGS = {
 "en": {"ignore_ws": "Ignore whitespace", "ignore_case": "Ignore case",
  "wrap_on": "Wrap: On", "wrap_off": "Wrap: Off", "find": "Find"},
 "he": {"ignore_ws": "התעלם מרווחים", "ignore_case": "התעלם מאותיות גדולות/קטנות",
  "wrap_on": "גלישה: פעילה", "wrap_off": "גלישה: כבויה", "find": "חפש"},
 "de": {"ignore_ws": "Leerzeichen ignorieren", "ignore_case": "Groß-/Kleinschreibung ignorieren",
  "wrap_on": "Umbruch: Ein", "wrap_off": "Umbruch: Aus", "find": "Suchen"},
 "fr": {"ignore_ws": "Ignorer les espaces", "ignore_case": "Ignorer majuscules/minuscules",
  "wrap_on": "Retour à la ligne : activé", "wrap_off": "Retour à la ligne : désactivé", "find": "Rechercher"},
 "ar": {"ignore_ws": "تجاهل المسافات", "ignore_case": "تجاهل الحروف الكبيرة والصغيرة",
  "wrap_on": "التفاف: تشغيل", "wrap_off": "التفاف: إيقاف", "find": "بحث"},
 "es": {"ignore_ws": "Ignorar espacios", "ignore_case": "Ignorar mayúsculas/minúsculas",
  "wrap_on": "Ajuste: activado", "wrap_off": "Ajuste: desactivado", "find": "Buscar"},
 "pt": {"ignore_ws": "Ignorar espaços", "ignore_case": "Ignorar maiúsculas/minúsculas",
  "wrap_on": "Quebra: ativada", "wrap_off": "Quebra: desativada", "find": "Pesquisar"},
 "it": {"ignore_ws": "Ignora spazi", "ignore_case": "Ignora maiuscole/minuscole",
  "wrap_on": "A capo: attivo", "wrap_off": "A capo: disattivo", "find": "Trova"},
 "ru": {"ignore_ws": "Игнорировать пробелы", "ignore_case": "Игнорировать регистр букв",
  "wrap_on": "Перенос: вкл.", "wrap_off": "Перенос: выкл.", "find": "Найти"},
}
for _code, _tb in TOOLBAR_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_tb)

# Language-dropdown menu items, the compare-header Home button, and the
# Translate window title - all three were created with hardcoded English
# and never updated on language change.
EXTRA_MENU_STRINGS = {
 "en": {"translate_menu": "✏️ Translate... (new language)",
  "rtl_auto": "Auto RTL - flip layout for Hebrew / Arabic",
  "rtl_manual": "RTL layout - force right-to-left (manual)",
  "translate_title": "Translate Kavline", "home": "⌂ Home"},
 "he": {"translate_menu": "✏️ תרגום... (שפה חדשה)",
  "rtl_auto": "RTL אוטומטי - הפיכת הפריסה לעברית / ערבית",
  "rtl_manual": "פריסת RTL - כפייה מימין לשמאל (ידני)",
  "translate_title": "תרגום Kavline", "home": "⌂ בית"},
 "de": {"translate_menu": "✏️ Übersetzen... (neue Sprache)",
  "rtl_auto": "Auto-RTL - Layout für Hebräisch / Arabisch spiegeln",
  "rtl_manual": "RTL-Layout - rechts-nach-links erzwingen (manuell)",
  "translate_title": "Kavline übersetzen", "home": "⌂ Start"},
 "fr": {"translate_menu": "✏️ Traduire... (nouvelle langue)",
  "rtl_auto": "RTL auto - inverser la mise en page pour l'hébreu / l'arabe",
  "rtl_manual": "Mise en page RTL - forcer de droite à gauche (manuel)",
  "translate_title": "Traduire Kavline", "home": "⌂ Accueil"},
 "ar": {"translate_menu": "✏️ ترجمة... (لغة جديدة)",
  "rtl_auto": "RTL تلقائي - قلب التخطيط للعبرية / العربية",
  "rtl_manual": "تخطيط RTL - فرض من اليمين إلى اليسار (يدوي)",
  "translate_title": "ترجمة Kavline", "home": "⌂ الرئيسية"},
 "es": {"translate_menu": "✏️ Traducir... (idioma nuevo)",
  "rtl_auto": "RTL automático - invertir el diseño para hebreo / árabe",
  "rtl_manual": "Diseño RTL - forzar de derecha a izquierda (manual)",
  "translate_title": "Traducir Kavline", "home": "⌂ Inicio"},
 "pt": {"translate_menu": "✏️ Traduzir... (idioma novo)",
  "rtl_auto": "RTL automático - inverter o layout para hebraico / árabe",
  "rtl_manual": "Layout RTL - forçar da direita para a esquerda (manual)",
  "translate_title": "Traduzir Kavline", "home": "⌂ Início"},
 "it": {"translate_menu": "✏️ Traduci... (nuova lingua)",
  "rtl_auto": "RTL automatico - specchia il layout per ebraico / arabo",
  "rtl_manual": "Layout RTL - forza da destra a sinistra (manuale)",
  "translate_title": "Traduci Kavline", "home": "⌂ Home"},
 "ru": {"translate_menu": "✏️ Перевести... (новый язык)",
  "rtl_auto": "Авто-RTL - зеркалить макет для иврита / арабского",
  "rtl_manual": "RTL-макет - принудительно справа налево (вручную)",
  "translate_title": "Перевести Kavline", "home": "⌂ Главная"},
}
for _code, _em in EXTRA_MENU_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_em)

# Translate window (create a NEW translation): source selector, target
# language code/name, empty target column, export to a JSON file.
TRANSLATE_WIN_STRINGS = {
 "en": {"translate_source": "Source language:", "translate_target_code": "New language code (e.g. ja):",
  "translate_target_name": "New language name (e.g. 日本語):", "translate_target_name_en": "Name in English (optional):",
  "translate_target_col": "Your translation", "translate_new": "New language",
  "translate_close": "Close", "translate_save_title": "Save translation file",
  "translate_code_missing": "Enter a language code and a language name first.",
  "translate_save_failed": "Save failed: {e}",
  "translate_saved": "Saved {n} of {total} keys to {file}. Empty keys were skipped - they will show English until translated.", "translate_export_txt": "Export as text file", "translate_load_txt": "Load text file", "translate_export_title": "Export translation as text file", "translate_load_title": "Load translation text file", "translate_exported": "Exported {n} keys to {file}. Translate the text after ' = ' in any text editor, then load the file back here.", "translate_loaded": "Loaded {n} translations from {file}.", "translate_load_ignored": "{m} lines were ignored.", "translate_load_failed": "Could not load text file: {e}", "translate_howto": "In the app: type your translation in the right column and press Save.\nOutside the app: press Export as text file, translate it in any text editor, then press Load text file and Save."},
 "he": {"translate_source": "שפת מקור:", "translate_target_code": "קוד השפה החדשה (לדוגמה ja):",
  "translate_target_name": "שם השפה החדשה (לדוגמה 日本語):", "translate_target_name_en": "שם באנגלית (לא חובה):",
  "translate_target_col": "התרגום שלך", "translate_new": "שפה חדשה",
  "translate_close": "סגירה", "translate_save_title": "שמירת קובץ תרגום",
  "translate_code_missing": "קודם הזינו קוד שפה ושם שפה.",
  "translate_save_failed": "השמירה נכשלה: {e}",
  "translate_saved": "נשמרו {n} מתוך {total} מפתחות בקובץ {file}. מפתחות ריקים דולגו - הם יוצגו באנגלית עד שיתורגמו.", "translate_export_txt": "ייצוא כקובץ טקסט", "translate_load_txt": "טעינת קובץ טקסט", "translate_export_title": "ייצוא תרגום כקובץ טקסט", "translate_load_title": "טעינת קובץ טקסט של תרגום", "translate_exported": "יוצאו {n} מפתחות לקובץ {file}. תרגמו את הטקסט שאחרי ' = ' בכל עורך טקסט, ואז טענו את הקובץ בחזרה כאן.", "translate_loaded": "נטענו {n} תרגומים מהקובץ {file}.", "translate_load_ignored": "{m} שורות התעלמו.", "translate_load_failed": "לא ניתן לטעון את קובץ הטקסט: {e}", "translate_howto": "בתוכנה עצמה: כותבים את התרגום בעמודה הימנית ולוחצים שמור.\nמחוץ לתוכנה: לוחצים ייצוא כקובץ טקסט, מתרגמים בכל עורך טקסט, ואז לוחצים טעינת קובץ טקסט ושמור."},
 "de": {"translate_source": "Ausgangssprache:", "translate_target_code": "Code der neuen Sprache (z.B. ja):",
  "translate_target_name": "Name der neuen Sprache (z.B. 日本語):", "translate_target_name_en": "Name auf Englisch (optional):",
  "translate_target_col": "Ihre Übersetzung", "translate_new": "Neue Sprache",
  "translate_close": "Schließen", "translate_save_title": "Übersetzungsdatei speichern",
  "translate_code_missing": "Geben Sie zuerst einen Sprachcode und einen Sprachnamen ein.",
  "translate_save_failed": "Speichern fehlgeschlagen: {e}",
  "translate_saved": "{n} von {total} Schlüsseln in {file} gespeichert. Leere Schlüssel wurden übersprungen - sie werden auf Englisch angezeigt, bis sie übersetzt sind.", "translate_export_txt": "Als Textdatei exportieren", "translate_load_txt": "Textdatei laden", "translate_export_title": "Übersetzung als Textdatei exportieren", "translate_load_title": "Übersetzungs-Textdatei laden", "translate_exported": "{n} Schlüssel nach {file} exportiert. Übersetzen Sie den Text nach ' = ' in einem beliebigen Texteditor und laden Sie die Datei dann hier wieder.", "translate_loaded": "{n} Übersetzungen aus {file} geladen.", "translate_load_ignored": "{m} Zeilen wurden ignoriert.", "translate_load_failed": "Textdatei konnte nicht geladen werden: {e}", "translate_howto": "In der App: Übersetzung in die rechte Spalte tippen und auf Speichern klicken.\nAußerhalb der App: Als Textdatei exportieren klicken, in einem beliebigen Texteditor übersetzen, dann Textdatei laden klicken und Speichern."},
 "fr": {"translate_source": "Langue source :", "translate_target_code": "Code de la nouvelle langue (ex. ja) :",
  "translate_target_name": "Nom de la nouvelle langue (ex. 日本語) :", "translate_target_name_en": "Nom en anglais (facultatif) :",
  "translate_target_col": "Votre traduction", "translate_new": "Nouvelle langue",
  "translate_close": "Fermer", "translate_save_title": "Enregistrer le fichier de traduction",
  "translate_code_missing": "Saisissez d'abord un code de langue et un nom de langue.",
  "translate_save_failed": "Échec de l'enregistrement : {e}",
  "translate_saved": "{n} clés sur {total} enregistrées dans {file}. Les clés vides ont été ignorées - elles s'afficheront en anglais jusqu'à leur traduction.", "translate_export_txt": "Exporter en fichier texte", "translate_load_txt": "Charger un fichier texte", "translate_export_title": "Exporter la traduction en fichier texte", "translate_load_title": "Charger un fichier texte de traduction", "translate_exported": "{n} clés exportées vers {file}. Traduisez le texte après ' = ' dans n'importe quel éditeur de texte, puis rechargez le fichier ici.", "translate_loaded": "{n} traductions chargées depuis {file}.", "translate_load_ignored": "{m} lignes ont été ignorées.", "translate_load_failed": "Impossible de charger le fichier texte : {e}", "translate_howto": "Dans l'app : tapez votre traduction dans la colonne de droite et cliquez sur Enregistrer.\nEn dehors de l'app : cliquez sur Exporter en fichier texte, traduisez dans n'importe quel éditeur de texte, puis cliquez sur Charger un fichier texte et Enregistrer."},
 "ar": {"translate_source": "اللغة المصدر:", "translate_target_code": "رمز اللغة الجديدة (مثل ja):",
  "translate_target_name": "اسم اللغة الجديدة (مثل 日本語):", "translate_target_name_en": "الاسم بالإنجليزية (اختياري):",
  "translate_target_col": "ترجمتك", "translate_new": "لغة جديدة",
  "translate_close": "إغلاق", "translate_save_title": "حفظ ملف الترجمة",
  "translate_code_missing": "أدخل رمز اللغة واسم اللغة أولًا.",
  "translate_save_failed": "فشل الحفظ: {e}",
  "translate_saved": "تم حفظ {n} من أصل {total} مفتاحًا في {file}. تم تخطي المفاتيح الفارغة - ستظهر بالإنجليزية حتى تُترجم.", "translate_export_txt": "تصدير كملف نصي", "translate_load_txt": "تحميل ملف نصي", "translate_export_title": "تصدير الترجمة كملف نصي", "translate_load_title": "تحميل ملف نصي للترجمة", "translate_exported": "تم تصدير {n} مفتاحًا إلى {file}. ترجم النص بعد ' = ' في أي محرر نصوص، ثم حمّل الملف هنا مجددًا.", "translate_loaded": "تم تحميل {n} ترجمة من {file}.", "translate_load_ignored": "تم تجاهل {m} سطرًا.", "translate_load_failed": "تعذر تحميل الملف النصي: {e}", "translate_howto": "داخل التطبيق: اكتب ترجمتك في العمود الأيمن واضغط حفظ.\nخارج التطبيق: اضغط تصدير كملف نصي، ترجم في أي محرر نصوص، ثم اضغط تحميل ملف نصي وحفظ."},
 "es": {"translate_source": "Idioma de origen:", "translate_target_code": "Código del idioma nuevo (p. ej. ja):",
  "translate_target_name": "Nombre del idioma nuevo (p. ej. 日本語):", "translate_target_name_en": "Nombre en inglés (opcional):",
  "translate_target_col": "Tu traducción", "translate_new": "Idioma nuevo",
  "translate_close": "Cerrar", "translate_save_title": "Guardar archivo de traducción",
  "translate_code_missing": "Escribe primero un código de idioma y un nombre de idioma.",
  "translate_save_failed": "Error al guardar: {e}",
  "translate_saved": "Se guardaron {n} de {total} claves en {file}. Las claves vacías se omitieron - se mostrarán en inglés hasta que se traduzcan.", "translate_export_txt": "Exportar como archivo de texto", "translate_load_txt": "Cargar archivo de texto", "translate_export_title": "Exportar traducción como archivo de texto", "translate_load_title": "Cargar archivo de texto de traducción", "translate_exported": "Se exportaron {n} claves a {file}. Traduce el texto después de ' = ' en cualquier editor de texto y luego carga el archivo aquí.", "translate_loaded": "Se cargaron {n} traducciones desde {file}.", "translate_load_ignored": "Se ignoraron {m} líneas.", "translate_load_failed": "No se pudo cargar el archivo de texto: {e}", "translate_howto": "En la app: escribe tu traducción en la columna derecha y pulsa Guardar.\nFuera de la app: pulsa Exportar como archivo de texto, traduce en cualquier editor de texto, luego pulsa Cargar archivo de texto y Guardar."},
 "pt": {"translate_source": "Idioma de origem:", "translate_target_code": "Código do idioma novo (ex. ja):",
  "translate_target_name": "Nome do idioma novo (ex. 日本語):", "translate_target_name_en": "Nome em inglês (opcional):",
  "translate_target_col": "A tua tradução", "translate_new": "Idioma novo",
  "translate_close": "Fechar", "translate_save_title": "Guardar ficheiro de tradução",
  "translate_code_missing": "Escreve primeiro um código de idioma e um nome de idioma.",
  "translate_save_failed": "Falha ao guardar: {e}",
  "translate_saved": "Foram guardadas {n} de {total} chaves em {file}. As chaves vazias foram ignoradas - serão mostradas em inglês até serem traduzidas.", "translate_export_txt": "Exportar como ficheiro de texto", "translate_load_txt": "Carregar ficheiro de texto", "translate_export_title": "Exportar tradução como ficheiro de texto", "translate_load_title": "Carregar ficheiro de texto de tradução", "translate_exported": "Foram exportadas {n} chaves para {file}. Traduza o texto depois de ' = ' em qualquer editor de texto e depois carregue o ficheiro aqui.", "translate_loaded": "Foram carregadas {n} traduções de {file}.", "translate_load_ignored": "{m} linhas foram ignoradas.", "translate_load_failed": "Não foi possível carregar o ficheiro de texto: {e}", "translate_howto": "Na app: escreva a sua tradução na coluna da direita e carregue em Guardar.\nFora da app: carregue em Exportar como ficheiro de texto, traduza em qualquer editor de texto, depois carregue em Carregar ficheiro de texto e Guardar."},
 "it": {"translate_source": "Lingua di origine:", "translate_target_code": "Codice della nuova lingua (es. ja):",
  "translate_target_name": "Nome della nuova lingua (es. 日本語):", "translate_target_name_en": "Nome in inglese (facoltativo):",
  "translate_target_col": "La tua traduzione", "translate_new": "Nuova lingua",
  "translate_close": "Chiudi", "translate_save_title": "Salva file di traduzione",
  "translate_code_missing": "Inserisci prima un codice lingua e un nome lingua.",
  "translate_save_failed": "Salvataggio non riuscito: {e}",
  "translate_saved": "{n} chiavi su {total} salvate in {file}. Le chiavi vuote sono state saltate - saranno mostrate in inglese finché non saranno tradotte.", "translate_export_txt": "Esporta come file di testo", "translate_load_txt": "Carica file di testo", "translate_export_title": "Esporta traduzione come file di testo", "translate_load_title": "Carica file di testo di traduzione", "translate_exported": "{n} chiavi esportate in {file}. Traduci il testo dopo ' = ' in un qualsiasi editor di testo, poi ricarica il file qui.", "translate_loaded": "{n} traduzioni caricate da {file}.", "translate_load_ignored": "{m} righe sono state ignorate.", "translate_load_failed": "Impossibile caricare il file di testo: {e}", "translate_howto": "Nell'app: scrivi la traduzione nella colonna di destra e premi Salva.\nFuori dall'app: premi Esporta come file di testo, traduci in un qualsiasi editor di testo, poi premi Carica file di testo e Salva."},
 "ru": {"translate_source": "Исходный язык:", "translate_target_code": "Код нового языка (напр. ja):",
  "translate_target_name": "Название нового языка (напр. 日本語):", "translate_target_name_en": "Название на английском (необязательно):",
  "translate_target_col": "Ваш перевод", "translate_new": "Новый язык",
  "translate_close": "Закрыть", "translate_save_title": "Сохранить файл перевода",
  "translate_code_missing": "Сначала введите код языка и название языка.",
  "translate_save_failed": "Ошибка сохранения: {e}",
  "translate_saved": "Сохранено {n} из {total} ключей в {file}. Пустые ключи пропущены - они будут показаны на английском, пока не будут переведены.", "translate_export_txt": "Экспорт в текстовый файл", "translate_load_txt": "Загрузить текстовый файл", "translate_export_title": "Экспорт перевода в текстовый файл", "translate_load_title": "Загрузить текстовый файл перевода", "translate_exported": "Экспортировано {n} ключей в {file}. Переведите текст после ' = ' в любом текстовом редакторе, затем загрузите файл обратно сюда.", "translate_loaded": "Загружено {n} переводов из {file}.", "translate_load_ignored": "Пропущено строк: {m}.", "translate_load_failed": "Не удалось загрузить текстовый файл: {e}", "translate_howto": "В приложении: введите перевод в правую колонку и нажмите Сохранить.\nВне приложения: нажмите Экспорт в текстовый файл, переведите в любом текстовом редакторе, затем нажмите Загрузить текстовый файл и Сохранить."},
}
for _code, _tw in TRANSLATE_WIN_STRINGS.items():
    if _code in LOCALES:
        LOCALES[_code].update(_tw)
# P4: the first five LOCALES one-liners close after "swapped", so their 20 Home
# keys spilled to the top level of LOCALES (last writer = Arabic wins). The
# HOME_STRINGS merge above already restored the correct per-language values,
# so the stray top-level keys are dead weight - drop them.
for _k in [k for k in list(LOCALES) if k not in ("en", "he", "de", "fr", "ar", "es", "pt", "it", "ru")]:
    del LOCALES[_k]

def _x(key, lang="en"):
    """Built-in string for an extractor / viewer line, by language code.
    Extractors run outside the app object, so they take `lang` explicitly
    (threaded through load_text_lazy). Falls back to English."""
    d = LOCALES.get(lang) or LOCALES["en"]
    v = d.get(key)
    if v is None:
        v = LOCALES["en"].get(key, key)
    return v

_BIDI_CONTROLS = ("\u200f", "\u202b", "\u202c", "\u2068", "\u2069")
_HEB_AR = re.compile(r"[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
def _strip_bidi(s):
    for _c in _BIDI_CONTROLS: s = s.replace(_c, "")
    return s
def _bidi_wrap(s):
    """RTL wrapping for Hebrew/Arabic strings. RLE...PDF forces the paragraph
    RTL (this is what moves '?' to the left end and puts Kavline after the
    Hebrew). Do NOT use FSI/PDI isolates: the Windows font has no glyph for
    them, so Tk renders them as visible 'FSI'/'PDI' boxes in the UI.
    Strings whose first letter is Latin (e.g. 'Excel / CSV, ...') stay LTR.
    Wrapped PER LINE: the bidi algorithm restarts at every newline, so
    wrapping a multi-line string once only fixed its first line - the other
    lines rendered LTR and their final '.' landed at the visual START of
    the sentence (the About dialog bug: the About text starts with
    'Kavline', a Latin word, so it was not wrapped at all)."""
    if not isinstance(s, str): return s
    out = []
    for line in s.split("\n"):
        wrapped = line
        for ch in line:
            if ch.isalpha():
                if _HEB_AR.match(ch): wrapped = "\u202b" + line + "\u202c"
                break
        out.append(wrapped)
    return "\n".join(out)

def load_locale(code):
    try:
        with open(os.path.join(SCRIPT_DIR, "locales", code + ".json"), encoding="utf-8") as f:
            d = json.load(f)
            # Base = the built-in translation for THIS language, not English:
            # a partial JSON (he.json has ~100 of ~290 keys) used to fall back
            # to English for every missing key, hiding the built-in Hebrew.
            strings = d.get("strings") if isinstance(d, dict) and isinstance(d.get("strings"), dict) else d
            base = LOCALES.get(code, LOCALES["en"]).copy()
            if isinstance(strings, dict): base.update(strings)
            return base
    except Exception: return LOCALES.get(code, LOCALES["en"]).copy()
def detect_encoding(path):
    try:
        with open(path, 'rb') as f: data = f.read()
    except Exception: return 'utf-8'
    if data.startswith(b'\xef\xbb\xbf'): return 'utf-8-sig'
    if data.startswith(b'\xff\xfe\x00\x00'): return 'utf-32-le'
    if data.startswith(b'\x00\x00\xfe\xff'): return 'utf-32-be'
    if data.startswith(b'\xff\xfe') or data.startswith(b'\xfe\xff'): return 'utf-16'
    # The WHOLE file is scanned, not a 32KB sample: a file that starts with
    # English and continues in cp1255 Hebrew was misdetected as utf-8, loaded
    # with U+FFFD replacement chars, and the replacements were written to disk
    # on save - permanent corruption. Strict UTF-8 over the whole file catches
    # the cp1255 bytes wherever they are. final=True: a truncated multi-byte
    # char at the very end of the file is an error, not buffered away.
    try:
        codecs.getincrementaldecoder('utf-8')().decode(data, final=True); return 'utf-8'
    except UnicodeDecodeError: pass
    # Hebrew letters are 0xE0-0xFA in cp1255, but the same byte range holds
    # accented Latin letters in cp1252 (é, è, ü...). Three signals separate them:
    # 1. RUNS: Hebrew words are runs of Hebrew letters; in European text the
    #    accented letters are isolated inside ASCII words (café, résumé, Grüße).
    #    Even one 2-letter Hebrew word ("שלום" = a run of 4) proves cp1255.
    # 2. DENSITY in short files: a short dense file is Hebrew even with no run.
    # 3. MAJORITY in long files: real Hebrew prose is mostly Hebrew letters;
    #    even accent-dense French stays far below a Hebrew majority.
    hb = sum(1 for b in data if 0xE0 <= b <= 0xFA)
    if hb < 2: return 'cp1252'
    # A WHOLE word made only of Hebrew-range bytes (2+ letters) is Hebrew. In Portuguese
    # 'ção' has an adjacent pair (ç+ã) but the word also holds ASCII letters, so it is not
    # a whole-token match.
    for tok in re.findall(rb'[A-Za-z\x80-\xff]+', data):
        if len(tok) >= 2 and all(0xE0 <= b <= 0xFA for b in tok): return 'cp1255'
    run = max_run = 0
    for b in data:
        run = run + 1 if 0xE0 <= b <= 0xFA else 0
        max_run = max(max_run, run)
    # Density tie-break, DELIBERATE: a 4-byte file holding only "ação" (cp1252)
    # hits 2 > 4*0.4 and is read as Hebrew - at that size it is indistinguishable
    # from a tiny Hebrew file (e.g. "א ב"), and Hebrew wins because it is the
    # app's primary audience. Any real sentence is decided by the rules above.
    if max_run >= 3 or hb > len(data) * 0.4: return 'cp1255'
    return 'cp1252'
_MAX_ZIP_XML_BYTES = 25 * 1024 * 1024
_MAX_ZIP_ENTRIES = 10000
def _safe_zip_read(zf, member_name, max_bytes=_MAX_ZIP_XML_BYTES, max_entries=_MAX_ZIP_ENTRIES):
    if max_entries is not None and len(zf.infolist()) > max_entries:
        raise ValueError(f"ZIP entry count exceeded limit ({len(zf.infolist())} > {max_entries})")
    info = zf.getinfo(member_name)
    if info.file_size > max_bytes:
        raise ValueError(f"ZIP member too large ({info.file_size} bytes): {member_name}")
    with zf.open(info) as f:
        data = f.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"ZIP member exceeded limit: {member_name}")
    return data
def extract_docx_lines(path, lang="en"):
    try:
        with zipfile.ZipFile(path) as z: xml_bytes = _safe_zip_read(z, 'word/document.xml')
        root = ET.fromstring(xml_bytes); lines=[]; total=0
        W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        for para in root.iter(W+'p'):
            parts=[]
            # Walk the paragraph, but skip w:pPr (its w:tabs are tab-STOP
            # settings, not tab characters) and w:txbxContent (its w:p is
            # visited separately - counting it here would double it).
            # A w:t / w:tab / w:br only counts when its parent is a w:r,
            # so runs inside w:hyperlink / w:ins still count.
            def _collect(elem, parent_tag):
                tag=elem.tag.split('}')[-1]
                if tag in ('pPr','txbxContent'): return
                if parent_tag=='r':
                    if tag=='t': parts.append(elem.text or '')
                    elif tag=='tab': parts.append('\t')
                    elif tag=='br': parts.append('\n')
                for child in elem: _collect(child, tag)
            _collect(para, None)
            for piece in ''.join(parts).split('\n'):
                total+=1
                if len(lines)<MAX_PREVIEW_LINES: lines.append(piece[:MAX_CHARS_PER_LINE])
        return lines,total,total>MAX_PREVIEW_LINES
    except Exception as e: return [_x("x_err_docx", lang).format(e=e)],0,True
def extract_odt_lines(path, lang="en"):
    try:
        with zipfile.ZipFile(path) as z: xml_bytes=_safe_zip_read(z, 'content.xml')
        root=ET.fromstring(xml_bytes); lines=[]; total=0
        for para in root.iter():
            if para.tag.split('}')[-1] not in ('p','h'): continue
            parts=[]
            # Walk the paragraph explicitly: itertext() drops the empty
            # elements text:s (spaces), text:tab and text:line-break, so
            # "a   b<TAB>c" came out as "abc". A draw:text-box is skipped -
            # its text:p is visited separately, counting it here would
            # double it (same as docx text boxes).
            def _collect(elem):
                if elem.text: parts.append(elem.text)
                for child in elem:
                    tag=child.tag.split('}')[-1]
                    if tag=='s':
                        n=1
                        for k, v in child.attrib.items():
                            if k.split('}')[-1]=='c':
                                try: n=int(v)
                                except Exception: n=1
                        parts.append(' ' * n)
                    elif tag=='tab': parts.append('\t')
                    elif tag=='line-break': parts.append('\n')
                    elif tag=='text-box': pass
                    else: _collect(child)
                    if child.tail: parts.append(child.tail)
            _collect(para)
            for piece in ''.join(parts).split('\n'):
                total+=1
                if len(lines)<MAX_PREVIEW_LINES: lines.append(piece[:MAX_CHARS_PER_LINE])
        return lines,total,total>MAX_PREVIEW_LINES
    except Exception as e: return [_x("x_err_odt", lang).format(e=e)],0,True
def _xlsx_col_of(ref):
    m=re.match(r'([A-Z]+)', ref or '')
    if not m: return None
    col=0
    for ch in m.group(1): col=col*26+(ord(ch)-64)
    return col-1
def _xlsx_strip_format_literals(code):
    """Remove quoted literal text ("mm", "kg") and backslash-escaped chars
    from an xlsx number-format code, so a unit suffix is not mistaken for
    a date token: 0.00"mm" is millimeters, not a month. Excel renders the
    quoted text literally, so it must not take part in date detection."""
    out = []; i = 0
    while i < len(code):
        ch = code[i]
        if ch == '"':
            j = code.find('"', i + 1)
            if j == -1: break
            i = j + 1
        elif ch == '\\' and i + 1 < len(code):
            i += 2
        else:
            out.append(ch); i += 1
    return ''.join(out)
def extract_xlsx_lines(path, lang="en"):
    try:
        with zipfile.ZipFile(path) as z:
            names=z.namelist(); shared=[]
            if 'xl/sharedStrings.xml' in names:
                sroot=ET.fromstring(_safe_zip_read(z, 'xl/sharedStrings.xml'))
                for si in sroot: shared.append(''.join(si.itertext()))
            # styles: which number formats are dates (builtin + custom)
            date_fmts={14,15,16,17,18,19,20,21,22,27,28,29,30,36,45,46,47,50,57}; xf_fmts=[]  # 49 is @ = TEXT, not a date
            try:
                stroot=ET.fromstring(_safe_zip_read(z, 'xl/styles.xml'))
                for nf in stroot.iter():
                    if nf.tag.split('}')[-1]=='numFmt':
                        code=(nf.get('formatCode') or '').lower()
                        code=_xlsx_strip_format_literals(code)
                        if any(tok in code for tok in ('yyyy','yy','mm','dd','hh')): date_fmts.add(int(nf.get('numFmtId')))
                for cfs in stroot.iter():
                    if cfs.tag.split('}')[-1]=='cellXfs':
                        for xf in cfs:
                            try: xf_fmts.append(int(xf.get('numFmtId','0')))
                            except Exception: xf_fmts.append(0)
            except Exception: pass
            # workbook.xml: real sheet names in workbook order + 1904 date system
            sheet_names={}; date1904=False
            try:
                wbroot=ET.fromstring(_safe_zip_read(z, 'xl/workbook.xml'))
                for wp in wbroot.iter():
                    if wp.tag.split('}')[-1]=='workbookPr' and wp.get('date1904') in ('1','true'): date1904=True
                rels={}
                try:
                    rroot=ET.fromstring(_safe_zip_read(z, 'xl/_rels/workbook.xml.rels'))
                    for rel in rroot.iter():
                        if rel.tag.split('}')[-1]=='Relationship': rels[rel.get('Id')]=rel.get('Target','')
                except Exception: pass
                for sh in wbroot.iter():
                    if sh.tag.split('}')[-1]=='sheet':
                        rid=sh.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                        target=rels.get(rid,'')
                        if target.startswith('worksheets/'): sheet_names['xl/'+target]=sh.get('name','')
                        elif target.startswith('/xl/worksheets/'): sheet_names[target[1:]]=sh.get('name','')
            except Exception: pass
            names=[n for n in names if n.startswith('xl/worksheets/sheet')]
            sheets=[n for n in sheet_names if n in names] + [n for n in names if n not in sheet_names]
            lines=[]; total=0
            for sh in sheets:
                lines.append(_x("x_sheet", lang).format(name=sheet_names.get(sh, sh.split('/')[-1]))); total+=1
                root=ET.fromstring(_safe_zip_read(z, sh))
                for row in root.iter():
                    if row.tag.split('}')[-1]!='row': continue
                    cells=[]; next_col=0
                    for c in row:
                        if c.tag.split('}')[-1]!='c': continue
                        col=_xlsx_col_of(c.get('r',''))
                        if col is None: col=next_col
                        while len(cells)<col: cells.append('')
                        t=c.get('t'); v=None
                        for child in c:
                            if child.tag.split('}')[-1]=='v': v=child.text
                            if child.tag.split('}')[-1]=='is': v=''.join(child.itertext())
                        if t=='s' and v is not None:
                            try: v=shared[int(v)]
                            except Exception: pass
                        elif t=='b' and v is not None: v='TRUE' if v=='1' else 'FALSE'
                        elif t=='e' and v is not None: v='ERROR:'+v
                        elif t in (None, 'n') and v is not None:
                            # numeric: convert date serials to real dates
                            try:
                                num=float(v); sidx=c.get('s'); fmt=None
                                if sidx is not None and sidx.isdigit() and int(sidx)<len(xf_fmts): fmt=xf_fmts[int(sidx)]
                                if fmt in date_fmts:
                                    base=datetime(1904,1,1) if date1904 else datetime(1899,12,30)
                                    dt=base+timedelta(seconds=round(num*86400))
                                    v=dt.strftime('%Y-%m-%d %H:%M') if num%1 else dt.strftime('%Y-%m-%d')
                            except Exception: pass
                        cells.append('' if v is None else str(v)); next_col=col+1
                    total+=1
                    if len(lines)<MAX_PREVIEW_LINES: lines.append(' | '.join(cells))
            return lines,total,total>MAX_PREVIEW_LINES
    except Exception as e: return [_x("x_err_xlsx", lang).format(e=e)],0,True
def extract_pdf_lines(path, lang="en"):
    # Real parser first: it applies ToUnicode CMaps, so embedded-font Hebrew
    # comes out as Hebrew instead of raw glyph codes.
    for _mod in ("pypdf", "PyPDF2"):
        try: _pdfmod=__import__(_mod)
        except ImportError: continue
        try:
            reader=_pdfmod.PdfReader(path); lines=[]; total=0
            for page in reader.pages:
                try: t=page.extract_text() or ""
                except Exception: t=""
                for ln in t.splitlines():
                    total+=1
                    if len(lines)<MAX_PREVIEW_LINES: lines.append(ln)
            if lines: return lines,total,total>MAX_PREVIEW_LINES
            return [_x("x_pdf_no_text", lang)],1,False
        except Exception as e: return [_x("x_err_pdf", lang).format(e=e)],0,True
    import zlib; lines=[]; total=0
    try:
        # Stream the file: never hold the whole PDF in RAM. The old code
        # read it all (data) and built several full copies (texts, blob),
        # so a 100MB PDF blew RAM. Now one stream object is held at a time,
        # and lines are counted/kept incrementally.
        _LINE_SPLIT=re.compile(r'\r\n|[\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]')
        _BOUND=set('\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029')
        _cur=[]; _prev_cr=False; _ended_boundary=False; _first=True; pdf_incomplete=False
        def _flush():
            nonlocal total
            total+=1
            if len(lines)<MAX_PREVIEW_LINES: lines.append(''.join(_cur))
            _cur.clear()
        def _feed(text):
            # Same line splitting as blob.splitlines() on '\n'.join(texts),
            # but incremental: a '\r\n' split across two strings is one break.
            nonlocal _prev_cr, _ended_boundary
            if _prev_cr and text:
                if text.startswith('\n'): text=text[1:]
                _prev_cr=False
            if not text: return
            _ended_boundary=text[-1] in _BOUND
            if text.endswith('\r'): _prev_cr=True
            parts=_LINE_SPLIT.split(text)
            _cur.append(parts[0])
            for piece in parts[1:]:
                _flush(); _cur.append(piece)
        def _emit(text):
            nonlocal _first
            if not _first: _feed('\n')
            _first=False
            _feed(text)
        def _process_stream(raw):
            nonlocal pdf_incomplete
            try:
                # Cap the DECOMPRESSED size too: a small compressed stream
                # can expand to hundreds of MB (zlib bomb). decompressobj
                # with max_length stops at the cap; the tail is discarded.
                _d=zlib.decompressobj()
                dec=_d.decompress(raw, _STREAM_CAP+1)
                if len(dec)>_STREAM_CAP: pdf_incomplete=True; dec=dec[:_STREAM_CAP]
            except Exception: dec=raw
            for t in re.findall(rb'\((?:[^()\\]|\\.)*\)\s*Tj', dec):
                s=t[1:t.rfind(b')')].replace(b'\\(',b'(').replace(b'\\)',b')').replace(b'\\\\',b'\\')
                try: _emit(s.decode('utf-8'))
                except Exception: _emit(s.decode('cp1252', errors='replace'))
            for arr in re.findall(rb'\[(.*?)\]\s*TJ', dec, re.S):
                for t in re.findall(rb'\((?:[^()\\]|\\.)*\)', arr):
                    s=t[1:-1]
                    try: _emit(s.decode('utf-8'))
                    except Exception: _emit(s.decode('cp1252', errors='replace'))
        _STREAM_CAP=64*1024*1024
        with open(path,'rb') as f:
            buf=b''; eof=False
            def _read_more():
                nonlocal buf, eof
                if eof: return False
                chunk=f.read(1024*1024)
                if not chunk: eof=True; return False
                buf+=chunk; return True
            while True:
                idx=buf.find(b'stream')
                while idx<0 and not eof:
                    # Keep a tail that could be a 'stream' split across chunks.
                    buf=buf[-5:] if len(buf)>5 else buf
                    if not _read_more(): break
                    idx=buf.find(b'stream')
                if idx<0: break
                while len(buf)<idx+8 and not eof: _read_more()
                after=buf[idx+6:idx+8]
                if after.startswith(b'\r\n'): start=idx+8
                elif after.startswith(b'\n'): start=idx+7
                else:
                    buf=buf[idx+6:]; continue
                parts=[]; plen=0; skipped=False; pos=start
                while True:
                    e=buf.find(b'endstream', pos)
                    if e>=0:
                        if not skipped: parts.append(buf[pos:e])
                        buf=buf[e+9:]; break
                    if eof:
                        # Stream ends without endstream: content is cut off.
                        pdf_incomplete=True
                        if not skipped: parts.append(buf[pos:])
                        buf=b''; break
                    if len(buf)-pos>8:
                        # Flush all but a tail that could be a split 'endstream'.
                        if not skipped:
                            parts.append(buf[pos:len(buf)-8]); plen+=len(buf)-pos-8
                            if plen>_STREAM_CAP:
                                # A huge stream is image data, not text: skip it
                                # instead of holding it in RAM.
                                skipped=True; parts=[]; pdf_incomplete=True
                        buf=buf[len(buf)-8:]; pos=0
                    _read_more()
                if not skipped: _process_stream(b''.join(parts))
        # Trailing '' after a final boundary is not a line (splitlines).
        if not _ended_boundary and _cur: _flush()
        # The old "no line breaks -> fixed chunks" fallback was dead code:
        # it only ran when texts was empty, and re.sub of '' yields nothing.
        if not lines: lines=[_x("x_pdf_no_text", lang)]; total=1
        return lines,total,pdf_incomplete or total>MAX_PREVIEW_LINES
    except Exception as e: return [_x("x_err_pdf", lang).format(e=e)],0,True
def extract_mp3_lines(path, lang="en"):
    lines=[]
    try:
        # Never read the whole file: a 100MB+ MP3 would sit in RAM just to
        # show a few tag frames. Only the ID3v2 tag (header + declared size)
        # and the trailing ID3v1 tag are needed; the MD5 streams in chunks.
        fsize=os.path.getsize(path)
        lines.append(_x("x_file", lang).format(name=os.path.basename(path))); lines.append(_x("x_size", lang).format(n=fsize)); lines.append(_x("x_md5", lang).format(h=file_hash_lazy(path)))
        data=b''; tail=b''
        try:
            with open(path,'rb') as f:
                head=f.read(10)
                if head[:3]==b'ID3' and len(head)>=10:
                    tag_size=((head[6]&0x7F)<<21)|((head[7]&0x7F)<<14)|((head[8]&0x7F)<<7)|(head[9]&0x7F)
                    # A corrupt tag size must not pull the whole file into RAM.
                    data=head+f.read(min(tag_size, 32*1024*1024))
                else:
                    data=head
                if fsize>=128:
                    f.seek(-128, 2); tail=f.read(128)
        except Exception:
            pass
        if data[:3]==b'ID3':
            lines.append(f"ID3v2.{data[3]}"); pos=10
            for _ in range(60):
                if pos+10>len(data): break
                fid=data[pos:pos+4]
                if not fid.isalnum(): break
                try: fid_s=fid.decode('ascii')
                except Exception: break
                _sz=data[pos+4:pos+8]
                if data[3]==4: size=((_sz[0]&0x7F)<<21)|((_sz[1]&0x7F)<<14)|((_sz[2]&0x7F)<<7)|(_sz[3]&0x7F)   # v2.4: synchsafe
                else: size=int.from_bytes(_sz,'big')                                                           # v2.3: plain
                if size>len(data): break
                payload=data[pos+10:pos+10+size]
                if payload:
                    enc=payload[0]; txt_bytes=payload[1:]
                    if enc==3: txt=txt_bytes.decode('utf-8', errors='replace')
                    elif enc==1: txt=txt_bytes.decode('utf-16', errors='replace')
                    elif enc==2: txt=txt_bytes.decode('utf-16-be', errors='replace')
                    else: txt=txt_bytes.decode('iso-8859-1', errors='replace')
                    txt=txt.strip('\x00').strip()
                    if txt: lines.append(f"{fid_s}: {txt}")
                pos+=10+size
        if len(tail)>=128 and tail[-128:-125]==b'TAG':
            tag=tail
            def f1(a,b):
                raw=tag[a:b]
                try:
                    as1255=raw.decode('cp1255')
                    if any('\u0590' <= ch <= '\u05FF' for ch in as1255): return as1255.strip('\x00').strip()
                except Exception: pass
                return raw.decode('iso-8859-1', errors='replace').strip('\x00').strip()
            lines.append(_x("x_title", lang).format(v=f1(3,33))); lines.append(_x("x_artist", lang).format(v=f1(33,63)))
            lines.append(_x("x_album", lang).format(v=f1(63,93))); lines.append(_x("x_year", lang).format(v=f1(93,97)))
            lines.append(_x("x_comment", lang).format(v=f1(97,127))); lines.append(_x("x_genre", lang).format(v=tag[127]))
        if len(lines)<=3: lines.append(_x("x_mp3_no_tags", lang))
        return lines,len(lines),False
    except Exception as e: return [_x("x_err_mp3", lang).format(e=e)],0,True
def extract_image_lines(path, lang="en"):
    try:
        size=os.path.getsize(path); h=file_hash_lazy(path)
        lines=[_x("x_file", lang).format(name=os.path.basename(path)), _x("x_size", lang).format(n=size), _x("x_md5", lang).format(h=h)]
        if PILImage is not None:
            try:
                with PILImage.open(path) as im:
                    lines.append(_x("x_format", lang).format(v=im.format)); lines.append(_x("x_dims", lang).format(w=im.size[0], h=im.size[1])); lines.append(_x("x_mode", lang).format(v=im.mode))
                    thumb=im.convert('RGB').resize((32,32)); px=list(thumb.getdata()); avg=tuple(sum(c[i] for c in px)//len(px) for i in range(3))
                    lines.append(_x("x_avg_color", lang).format(v=avg))
            except Exception as e: lines.append(_x("x_pillow_fail", lang).format(e=e))
        else:
            data=open(path,'rb').read(64)
            try:
                if data[:8]==b'\x89PNG\r\n\x1a\n': w,ht=struct.unpack('>II', data[16:24]); lines.append(_x("x_dims_fmt", lang).format(w=w, h=ht, fmt="PNG"))
                elif data[:6] in (b'GIF87a',b'GIF89a'): w,ht=struct.unpack('<HH', data[6:10]); lines.append(_x("x_dims_fmt", lang).format(w=w, h=ht, fmt="GIF"))
                elif data[:2]==b'BM': w,ht=struct.unpack('<ii', data[18:26]); lines.append(_x("x_dims_fmt", lang).format(w=w, h=abs(ht), fmt="BMP"))
                elif data[:2]==b'\xff\xd8': lines.append(_x("x_jpeg", lang))
            except Exception: pass
            lines.append(_x("x_tip_pillow", lang))
        lines.append(_x("x_img_note", lang))
        return lines,len(lines),False
    except Exception as e: return [_x("x_err_image", lang).format(e=e)],0,True
def extract_hex_lines(path, lang="en"):
    try:
        data=open(path,'rb').read(MAX_HEX_BYTES); lines=[]; total_bytes=os.path.getsize(path)
        for off in range(0, len(data), 16):
            chunk=data[off:off+16]; hexs=' '.join(f"{b:02X}" for b in chunk); asc=''.join(chr(b) if 32<=b<127 else '.' for b in chunk)
            lines.append(f"{off:08X}  {hexs:<48}  |{asc}|")
        lines.append(_x("x_hex_showing", lang).format(n=len(data), total=total_bytes))
        return lines, (total_bytes+15)//16, total_bytes>MAX_HEX_BYTES
    except Exception as e: return [_x("x_err_binary", lang).format(e=e)],0,True
BINARY_EXTS={'.exe','.dll','.bin','.dat','.obj','.o','.a','.lib','.so','.dylib','.class'}
IMAGE_EXTS={'.png','.jpg','.jpeg','.gif','.bmp','.webp','.ico','.tiff','.tif'}
AUDIO_EXTS={'.mp3'}
_NON_TEXT_EXTS=set(AUDIO_EXTS) | set(IMAGE_EXTS) | set(BINARY_EXTS) | {
    ".docx", ".odt", ".xlsx", ".xls", ".pdf", ".doc",
    ".pptx", ".ppt", ".odp", ".ods", ".xlsm", ".docm",
    ".zip", ".7z", ".rar", ".gz", ".bz2", ".xz", ".tar", ".tgz", ".zst", ".jar", ".war", ".apk", ".cab", ".dmg", ".iso",
    ".sqlite", ".sqlite3", ".db", ".mdb", ".accdb",
    ".wav", ".flac", ".ogg", ".m4a", ".mp4", ".mkv", ".avi", ".mov",
    ".pyc", ".pyd", ".ttf", ".otf", ".woff", ".woff2", ".psd"}
_BINARY_MAGIC=(b"PK\x03\x04", b"\x1f\x8b", b"\x7fELF", b"SQLite format 3\x00", b"7z\xbc\xaf\x27\x1c",
               b"\xd0\xcf\x11\xe0", b"\x89PNG", b"\xff\xd8\xff", b"%PDF-")
def _looks_binary(path):
    """Detect a binary file by CONTENT, regardless of its extension."""
    try:
        with open(path, "rb") as f: head=f.read(8192)
    except Exception: return False
    if not head: return False
    if head.startswith((b"\xff\xfe", b"\xfe\xff")): return False      # UTF-16 BOM = text
    if head.startswith(_BINARY_MAGIC): return True
    if b"\x00" in head:
        try: return detect_encoding(path) != "utf-16"                 # NULs are normal in UTF-16 only
        except Exception: return True
    ctrl=sum(1 for b in head if b < 32 and b not in (9, 10, 12, 13, 27))
    return ctrl/len(head) > 0.10
def _has_mixed_newlines(path, encoding):
    """True if the file mixes CRLF / LF / CR (saving would silently unify them)."""
    try:
        with open(path, "rb") as f: raw=f.read(1 << 20)
        text=raw.decode(encoding, errors="replace")
    except Exception: return False
    crlf=text.count("\r\n"); lf=text.count("\n")-crlf; cr=text.count("\r")-crlf
    return sum(1 for n in (crlf, lf, cr) if n > 0) > 1
def _utf16_bom_for(path):
    """The BOM of an existing UTF-16 file: (bom_bytes, codec). A BE file's
    BOM is FE FF; default LE (FF FE) for LE files and files without a BOM."""
    try:
        with open(path, 'rb') as f: bom = f.read(2)
        if bom == b'\xfe\xff': return bom, 'utf-16-be'
    except Exception: pass
    return b'\xff\xfe', 'utf-16-le'
def _encode_text(text, encoding, path=None):
    """Encode text for saving. Plain 'utf-16' always writes a LE BOM, so a
    UTF-16 BE file silently became LE on save - preserve the file's own
    BOM and byte order instead."""
    if encoding == 'utf-16' and path:
        bom, codec = _utf16_bom_for(path)
        return bom + text.encode(codec)
    return text.encode(encoding)
def _encode_lines(lines, encoding, newline, ends_with_newline, path=None):
    """Build the bytes to write. Newline conversion happens in TEXT, once."""
    text="\n".join(lines)
    if ends_with_newline: text=text+"\n"
    if newline != "\n": text=text.replace("\n", newline)
    return _encode_text(text, encoding, path)
def _encode_lines_keep_endings(lines, encoding, newline, ends_with_newline, endings, path=None):
    """Per-line endings when they line up with the lines (save stays byte-identical);
    otherwise fall back to the uniform newline in _encode_lines."""
    if endings is not None and len(endings)==len(lines):
        return _encode_text("".join(l+e for l, e in zip(lines, endings)), encoding, path)
    return _encode_lines(lines, encoding, newline, ends_with_newline, path)

_LINE_SPLIT_RE = re.compile(rb'[^\r\n]*(?:\r\n|\r(?!\n)|\n)?')
def _split_bytes_lines(chunk):
    """Split one binary chunk (from iterating a file by LF) into raw lines,
    splitting also on lone CR (old-Mac endings). Binary iteration splits on
    LF only, so a CR-only file would otherwise arrive as a single chunk and
    display as one line. The empty match at the very end is never a line:
    a chunk ending with a newline has no unterminated tail, and a chunk not
    ending with one has exactly one (non-empty) tail."""
    if not chunk: return []
    parts=[m.group(0) for m in _LINE_SPLIT_RE.finditer(chunk)]
    if parts and parts[-1]==b'': parts.pop()
    return parts
def _line_endings_for(path, encoding):
    """Per-line newline of a file: ['\\r\\n', '\\n', ...], one entry per line.

    The last entry is '' when the file has no trailing newline. Returns
    None for UTF-16 (binary reads lose its endings) and for oversized
    files - callers fall back to the single dominant newline then."""
    if encoding == 'utf-16': return None
    try:
        if os.path.getsize(path) > MAX_FILE_SIZE: return None
    except Exception: return None
    endings = []
    try:
        with open(path, 'rb') as f:
            for raw in f:
                # A CR-only file is one chunk when split by LF - split it
                # further on lone CR (see _split_bytes_lines).
                for piece in _split_bytes_lines(raw):
                    if len(endings) >= MAX_PREVIEW_LINES: break
                    if piece.endswith(b'\r\n'): endings.append('\r\n')
                    elif piece.endswith(b'\n'): endings.append('\n')
                    elif piece.endswith(b'\r'): endings.append('\r')
                    else: endings.append('')
                if len(endings) >= MAX_PREVIEW_LINES: break
    except Exception: return None
    return endings
def detect_viewer(path, lang="en"):
    ext=os.path.splitext(path)[1].lower()
    if ext=='.docx': return _x("viewer_word", lang)
    if ext=='.odt': return _x("viewer_odt", lang)
    if ext in ('.xlsx','.xls',): return _x("viewer_table", lang)
    if ext in ('.csv','.tsv',): return _x("viewer_table_csv", lang)
    if ext=='.pdf': return _x("viewer_pdf", lang)
    if ext in AUDIO_EXTS: return _x("viewer_mp3", lang)
    if ext in IMAGE_EXTS: return _x("viewer_picture", lang)
    if ext in BINARY_EXTS: return _x("viewer_hex", lang)
    if ext=='.doc': return _x("viewer_word_old", lang)
    # Archives, office containers (pptx/xlsm/docm), SQLite and media files
    # have no text extractor - they used to fall through to the text viewer
    # and display as garbled text. They now get the hex viewer.
    if ext in _NON_TEXT_EXTS: return _x("viewer_hex", lang)
    return _x("viewer_text", lang)
def load_text_lazy(path, max_preview_lines=MAX_PREVIEW_LINES, lang="en"):
    ext=os.path.splitext(path)[1].lower()
    if ext=='.docx': return extract_docx_lines(path, lang)
    if ext=='.odt': return extract_odt_lines(path, lang)
    if ext=='.xlsx': return extract_xlsx_lines(path, lang)
    if ext=='.xls': return [_x("x_old_xls", lang)],1,False
    if ext=='.pdf': return extract_pdf_lines(path, lang)
    if ext in AUDIO_EXTS: return extract_mp3_lines(path, lang)
    if ext in IMAGE_EXTS: return extract_image_lines(path, lang)
    if ext in BINARY_EXTS: return extract_hex_lines(path, lang)
    if ext=='.doc': return [_x("x_old_doc", lang), _x("x_old_doc_hint", lang)],2,False
    if ext in _NON_TEXT_EXTS or _looks_binary(path):
        # A container/archive (pptx, zip, sqlite...) or content that looks
        # binary must never be shown as regular text - show hex instead.
        return extract_hex_lines(path, lang)
    lines=[]; total_lines=0; total_bytes=0; truncated=False
    try:
        if os.path.getsize(path)>MAX_FILE_SIZE: truncated=True
    except Exception: pass
    encoding=detect_encoding(path)
    try:
        if encoding=='utf-16':
            # Text mode: the codec consumes the BOM and decodes surrogate pairs.
            # The old binary loop split on a lone 0x0A byte, leaving a stray 0x00
            # at the start of every line and mangling the text.
            fobj=open(path,'r',encoding='utf-16',errors='replace')
            def _iter_lines():
                for ln in fobj: yield ln, len(ln)*2
        else:
            fobj=open(path,'rb')
            def _iter_lines():
                # Binary iteration splits on LF only - a CR-only file would
                # arrive as a single chunk and display as one line. Split
                # further on lone CR (old-Mac endings).
                for raw in fobj:
                    for piece in _split_bytes_lines(raw):
                        try: yield piece.decode(encoding, errors='strict'), len(piece)
                        except Exception: yield piece.decode(encoding, errors='replace'), len(piece)
        with fobj:
            for line, nbytes in _iter_lines():
                total_bytes+=nbytes
                total_lines+=1
                if len(line)>MAX_CHARS_PER_LINE: line=line[:MAX_CHARS_PER_LINE]+_x("x_line_trunc", lang); truncated=True
                if len(lines)<max_preview_lines: lines.append(line.rstrip('\r\n'))
                if total_bytes>MAX_FILE_SIZE: truncated=True; break
    except Exception as e: return [_x("x_err", lang).format(e=e)],0,True
    if total_lines>len(lines): truncated=True
    return lines,total_lines,truncated
IGNORED_DIRS = {".git", ".svn", ".hg", "__pycache__", "node_modules", ".idea", ".vscode"}
IGNORED_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}
IGNORED_GLOBS = ("*.tmp", "*.bak", "*.swp", "*.swo", "*~")
def _is_ignored_file(name):
    import fnmatch
    if name in IGNORED_FILES: return True
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, pat) for pat in IGNORED_GLOBS)
def scan_folder_fast(path, max_files=MAX_FOLDER_FILES, exts=None, ignore_globs=None):
    """Fast folder scan: {relative_path: (size, mtime)}. Skips VCS/cache dirs
    (.git, node_modules, ...) and common temp/OS files. `exts` is an optional
    set of lowercase extensions (with leading dot) to keep."""
    import fnmatch
    result={}; count=0; truncated=False; had_error=False; stack=[path]; seen_dirs=set()
    extra_globs=list(p.lower() for p in (ignore_globs or ()))
    gitignore_path = os.path.join(path, ".gitignore")
    try:
        if os.path.isfile(gitignore_path):
            with open(gitignore_path, "r", encoding="utf-8", errors="ignore") as gf:
                for raw in gf:
                    line = raw.strip().strip("/")
                    if line and not line.startswith("#") and not line.startswith("!"):
                        extra_globs.append(line.lower())
    except Exception:
        pass
    extra_globs = tuple(extra_globs)
    while stack:
        if count>=max_files: truncated=True; break
        current=stack.pop()
        try:
            real_cur=os.path.realpath(current)
            if real_cur in seen_dirs: continue
            seen_dirs.add(real_cur)
        except Exception: pass
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if count>=max_files: truncated=True; break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name in IGNORED_DIRS: continue
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            if _is_ignored_file(entry.name): continue
                            if extra_globs and any(fnmatch.fnmatchcase(entry.name.lower(), g) for g in extra_globs): continue
                            if exts is not None and os.path.splitext(entry.name)[1].lower() not in exts: continue
                            st=entry.stat(follow_symlinks=False); rel=os.path.relpath(entry.path, path); result[rel]=(st.st_size, st.st_mtime); count+=1
                    except Exception:
                        try:
                            if entry.is_symlink():
                                rel = os.path.relpath(entry.path, path)
                                result[rel] = (-1, 0.0)
                                count += 1
                                continue
                        except Exception:
                            pass
                        had_error=True; continue
        except Exception: had_error=True; continue
    return result,count,truncated,had_error
def _path_below_has_symlink(base, rel):
    """True if rel itself or any directory under base on the way to it is a
    symlink. The base itself is the folder the user picked - following it is
    their explicit choice, so it is not checked. Used before every folder
    copy: copy2 follows a destination symlink and would overwrite a file
    outside both folders."""
    cur=base
    for part in rel.split(os.sep):
        if not part or part in ('.', '..'): continue
        cur=os.path.join(cur, part)
        if os.path.islink(cur): return True
    return False
def _folders_overlap(a, b):
    """True if the two folders are the same, or one contains the other
    (after resolving symlinks and case). Syncing overlapping folders copies
    the target into itself, adding a nesting level on every run."""
    try:
        ra=os.path.normcase(os.path.realpath(a)); rb=os.path.normcase(os.path.realpath(b))
        return ra==rb or os.path.commonpath([ra, rb]) in (ra, rb)
    except Exception: return False
def file_hash_lazy(path, chunk=1024*1024, algo="sha256"):
    try:
        h = hashlib.new(algo)
    except Exception:
        h = hashlib.sha256()
    try:
        with open(path,'rb') as f:
            while True:
                data=f.read(chunk)
                if not data: break
                h.update(data)
        return h.hexdigest()
    except Exception: return ""
FILETYPES=[("All supported","*.txt *.md *.csv *.tsv *.json *.xml *.html *.py *.js *.docx *.odt *.xlsx *.pdf *.mp3 *.png *.jpg *.jpeg *.gif *.bmp *.webp *.exe *.dll *.bin *.*"),("Word","*.docx"),("Excel","*.xlsx"),("PDF","*.pdf"),("Text","*.txt *.md *.csv"),("Images","*.png *.jpg *.jpeg *.gif *.bmp *.webp"),("All files","*.*")]
def _diff_opcodes(a, b):
    """Same opcodes as SequenceMatcher, but a common prefix/suffix is stripped first.
    Files with long runs of identical lines (logs, blank-heavy files) took tens of
    seconds in the quadratic core; stripping makes the typical case instant."""
    n=min(len(a), len(b)); p=0
    while p < n and a[p] == b[p]: p+=1
    s=0
    while s < n-p and a[len(a)-1-s] == b[len(b)-1-s]: s+=1
    ops=[]
    if p: ops.append(('equal', 0, p, 0, p))
    sm=difflib.SequenceMatcher(None, a[p:len(a)-s], b[p:len(b)-s], autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes(): ops.append((tag, i1+p, i2+p, j1+p, j2+p))
    if s: ops.append(('equal', len(a)-s, len(a), len(b)-s, len(b)))
    return ops
def _intervals_intersect(a_s, a_e, b_s, b_e):
    """Do two change intervals intersect? Insertions (empty intervals) count as
    intersecting a change that covers their position, or another insertion at
    the same point. Adjacent changes (one ends where the other starts) do not."""
    if a_s == a_e and b_s == b_e: return a_s == b_s
    if a_s == a_e: return b_s <= a_s < b_e
    if b_s == b_e: return a_s <= b_s < a_e
    return max(a_s, b_s) < min(a_e, b_e)
def _three_way_merge(base, left, right):
    """Real 3-way merge: diff base->left and base->right, then walk the base
    once, applying non-overlapping changes from either side. Overlapping changes
    become a <<<<<<< conflict block. Identical changes on both sides apply once.
    Returns (merged_lines, conflict_count)."""
    def _changes(other):
        return [(i1, i2, other[j1:j2]) for tag, i1, i2, j1, j2 in _diff_opcodes(base, other) if tag != 'equal']
    events=sorted([(s, e, 'L', nl) for s, e, nl in _changes(left)] + [(s, e, 'R', nl) for s, e, nl in _changes(right)])
    out=[]; conflicts=0; p=0; idx=0
    while idx < len(events):
        s, e, side, nl = events[idx]
        if s > p: out.extend(base[p:s]); p = s
        group=[events[idx]]; g_end=e; idx+=1
        while idx < len(events) and any(_intervals_intersect(events[idx][0], events[idx][1], g[0], g[1]) for g in group):
            group.append(events[idx]); g_end=max(g_end, events[idx][1]); idx+=1
        # Build each side from the WHOLE group span: base lines with that side's
        # changes applied. Concatenating only the changed lines dropped base
        # lines sitting between two changes of one side.
        def _side_span(side):
            _out=[]; _p=s
            for _gs, _ge, _gside, _gnl in sorted(g for g in group if g[2]==side):
                if _gs>_p: _out.extend(base[_p:_gs])
                _out.extend(_gnl); _p=max(_p, _ge)
            if _p<g_end: _out.extend(base[_p:g_end])
            return _out
        l_has=any(g[2]=='L' for g in group); r_has=any(g[2]=='R' for g in group)
        llines=_side_span('L') if l_has else []; rlines=_side_span('R') if r_has else []
        if not l_has: out.extend(rlines)
        elif not r_has: out.extend(llines)
        elif llines == rlines: out.extend(llines)
        else:
            conflicts+=1; out.append("<<<<<<< LEFT"); out.extend(llines); out.append("======="); out.extend(rlines); out.append(">>>>>>> RIGHT")
        p=max(p, g_end)
    out.extend(base[p:])
    return out, conflicts
def _file_version_info(path):
    """Real version resource (FileVersion / ProductVersion / CompanyName /
    FileDescription) via GetFileVersionInfo on Windows. {} elsewhere."""
    if os.name != 'nt': return {}
    try:
        import ctypes
        from ctypes import wintypes
        GetFileVersionInfoSizeW=ctypes.windll.version.GetFileVersionInfoSizeW
        GetFileVersionInfoW=ctypes.windll.version.GetFileVersionInfoW
        VerQueryValueW=ctypes.windll.version.VerQueryValueW
        size=GetFileVersionInfoSizeW(path, None)
        if not size: return {}
        buf=ctypes.create_string_buffer(size)
        if not GetFileVersionInfoW(path, 0, size, buf): return {}
        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_=[("dwSignature",ctypes.c_ulong),("dwStrucVersion",ctypes.c_ulong),("dwFileVersionMS",ctypes.c_ulong),("dwFileVersionLS",ctypes.c_ulong),("dwProductVersionMS",ctypes.c_ulong),("dwProductVersionLS",ctypes.c_ulong),("dwFileFlagsMask",ctypes.c_ulong),("dwFileFlags",ctypes.c_ulong),("dwFileOS",ctypes.c_ulong),("dwFileType",ctypes.c_ulong),("dwFileSubtype",ctypes.c_ulong),("dwFileDateMS",ctypes.c_ulong),("dwFileDateLS",ctypes.c_ulong)]
        ffi=ctypes.c_void_p(); ulen=wintypes.UINT()
        out={}
        if VerQueryValueW(buf, "\\", ctypes.byref(ffi), ctypes.byref(ulen)):
            info=ctypes.cast(ffi, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
            def _ver(ms, ls): return f"{ms>>16}.{ms&0xFFFF}.{ls>>16}.{ls&0xFFFF}"
            out["FileVersion"]=_ver(info.dwFileVersionMS, info.dwFileVersionLS)
            out["ProductVersion"]=_ver(info.dwProductVersionMS, info.dwProductVersionLS)
        trans=ctypes.c_void_p(); tlen=wintypes.UINT()
        if VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(trans), ctypes.byref(tlen)) and tlen.value>=4:
            lang=ctypes.cast(trans, ctypes.POINTER(ctypes.c_ushort))
            codepage=f"{lang[0]:04x}{lang[1]:04x}"
            for key in ("CompanyName", "FileDescription", "InternalName", "OriginalFilename", "ProductName"):
                val=ctypes.c_void_p(); vlen=wintypes.UINT()
                if VerQueryValueW(buf, f"\\StringFileInfo\\{codepage}\\{key}", ctypes.byref(val), ctypes.byref(vlen)):
                    out[key]=ctypes.wstring_at(val.value)
        return out
    except Exception:
        logger.exception("version info failed: %s", path); return {}
class KavlineApp:
    def __init__(self, root):
        self.root=root; self.root.title(f"{APP_NAME} {VERSION} - See Every Line"); self.root.geometry("1280x800")
        _saved = load_settings()
        self.lang = _saved.get("lang", "en") if _saved.get("lang") in LOCALES else "en"
        self.dark_mode = bool(_saved.get("dark_mode", False)); self.theme = DARK if self.dark_mode else LIGHT
        self.strings = self._load_strings_for(self.lang)
        self.left_path=""; self.right_path=""; self.left_lines=[]; self.right_lines=[]; self._syncing_scroll=False; self._panes_are_file_content=False; self.left_endings=None; self.right_endings=None; self.edit_endings=None
        self.recent = _saved.get("recent", []) if isinstance(_saved.get("recent"), list) else []
        self.current_tool="Text"; self.base_path=""; self.base_lines=[]; self.merged_lines=[]; self._logo_imgs=[]; self._logo_labels=[]
        self._undo_stack=[]; self.edit_dirty=False; self.left_dirty=False; self.right_dirty=False; self.merged_dirty=False; self.edit_encoding="utf-8"; self.edit_newline="\n"
        self.build_ui()
        try: self.home_lang_var.set(self.lang)
        except Exception: pass
        self.apply_language(); self.apply_theme(); self._apply_direction(); self._apply_window_icon(); self._build_menu()
        if _saved.get("geometry"):
            try: self.root.geometry(_saved["geometry"])
            except Exception: pass
        try: self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        except Exception: pass
    def _save_settings(self):
        try: save_settings({"lang": getattr(self, "lang", "en"), "dark_mode": bool(getattr(self, "dark_mode", False)), "recent": list(getattr(self, "recent", []))[:10], "geometry": self.root.geometry()})
        except Exception: pass
    def _on_close(self):
        """Ask about unsaved edits, persist settings, then close."""
        try:
            # A new document has no edit_path yet - the old check skipped it
            # and silently dropped unsaved typing on close.
            if getattr(self, "edit_dirty", False):
                ans=self.ask_yes_no_cancel(self.strings.get("close_ask_title", "Unsaved changes"), self.strings.get("close_ask", "Save changes before closing?"))
                if ans=="cancel": return
                if ans=="save":
                    try: self.edit_save()
                    except Exception: logger.exception("save on close failed")
                    if getattr(self, "edit_dirty", False): return
            # Compare-pane edits (Copy Block) and merged-pane edits are
            # unsaved too - ask for each dirty pane before closing.
            for _side in ("left", "right", "merged"):
                if not self._confirm_discard_pane(_side, self.strings.get("close_ask", "Save changes before closing?")): return
            self._save_settings()
            try:
                _ud=globals().get("_UNDO_DIR")
                if _ud: shutil.rmtree(_ud, ignore_errors=True)
            except Exception: pass
        except Exception: pass
        try: self.root.destroy()
        except Exception: pass
    def _apply_window_icon(self):
        try:
            base = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "."
            ico = os.path.join(base, "kavline.ico"); png = os.path.join(base, "kavline_icon.png")
            if os.path.exists(ico):
                try: self.root.iconbitmap(ico)
                except Exception: pass
            if os.path.exists(png):
                try:
                    img = tk.PhotoImage(file=png); self._icon_img = img; self.root.iconphoto(True, img)
                except Exception: pass
        except Exception: pass
    def _draw_logo(self, canvas, size):
        """Draw the K logo: a real letter K in Arial Bold, ALL ORANGE -
        the same orange as the rest of the UI - in BOTH light and dark
        themes. No two-tone bar: the whole letter is one colour, so there
        is nothing to misalign and no sliver can ever appear."""
        try:
            canvas.delete("all")
            orange = "#D9732B"   # theme accent, same as the rest of the UI
            s = size
            canvas.configure(bg=self.theme["bg"], highlightthickness=0, width=s, height=s)
            # Arial cap height is ~0.716em, so a font size of ~1.05*s makes
            # the K span 0.75*s vertically (same footprint as before).
            fsize = max(8, int(round(s * 1.05)))
            canvas.create_text(s * 0.50, s * 0.535, text="K",
                               font=("Arial", fsize, "bold"),
                               fill=orange, anchor="center")
        except Exception:
            pass
    def _logo_image(self, parent, size=110):
        cv = tk.Canvas(parent, width=size, height=size, highlightthickness=0)
        self._logo_labels.append((cv, size))
        self._draw_logo(cv, size)
        return cv
    def _refresh_logos(self):
        # Redraw both logos (home + compare) for the current theme, same sizes.
        for cv, size in getattr(self, "_logo_labels", []):
            try: self._draw_logo(cv, size)
            except Exception: pass
    def build_ui(self):
        self.home_frame=tk.Frame(self.root); self.compare_frame=tk.Frame(self.root)
        self.home_frame.pack(fill="both", expand=True)
        # ===== KAVLINE HOME - own design: sidebar + grouped workflow sections =====
        side=tk.Frame(self.home_frame, width=200); side.pack(side="left", fill="y", padx=12, pady=12); self.home_side=side
        self.home_logo_label = self._logo_image(side, size=110); self.home_logo_label.pack(anchor="center", pady=(0,4))
        self.home_tagline_label = tk.Label(side, text="See Every Line\n100% Free\n100% Offline", font=("Segoe UI", 9))
        self.home_tagline_label.pack(anchor="center", pady=(0,12))
        tk.Label(side, text="KAVLINE", font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(8,2))
        self.home_nav_btns = {}
        # Sidebar = filter of the Home workspace: Workspace shows everything,
        # Compare / Merge / Inspect show only that workflow group. The cards
        # themselves are what open a tool. This is why the sidebar never "opens"
        # a window - it filters the Home screen you are already on.
        for key, name, group in [("nav_workspace", "Workspace", None), ("nav_compare", "Compare", "compare"), ("nav_merge", "Merge", "merge"), ("nav_inspect", "Inspect", "inspect")]:
            b = tk.Button(side, text=name, anchor="w", relief="flat", padx=10, pady=6, command=(lambda g=group: self.goto_section(g)))
            b.pack(fill="x", pady=1); self.home_nav_btns[key] = b
        # Language lives in ONE button that opens a hidden popup menu - it scales
        # to any number of languages. RTL settings live in the same menu.
        self.home_lang_var = tk.StringVar(value=getattr(self, "lang", "en")); self.lang_var = self.home_lang_var
        self.lang_btns = {}  # kept for compat: no visible language buttons anymore
        self.rtl_auto_var = tk.BooleanVar(value=True)
        self.rtl_manual_var = tk.BooleanVar(value=False)
        self.home_lang_label = tk.Label(side, text="Language", font=("Segoe UI", 9, "bold")); self.home_lang_label.pack(anchor="w", pady=(16, 2))
        self.home_lang_menu_btn = tk.Button(side, text="🌐 Language: EN", anchor="w", relief="flat", padx=10, pady=6,
                                           command=self._show_lang_menu)
        self.home_lang_menu_btn.pack(fill="x", pady=2)
        self.lang_menu = tk.Menu(self.root, tearoff=0)
        _lang_names = {"en": "English", "he": "\u05e2\u05d1\u05e8\u05d9\u05ea (Hebrew)", "de": "Deutsch (German)", "fr": "Fran\u00e7ais (French)", "ar": "\u0627\u0644\u0639\u0631\u0628\u064a\u0629 (Arabic)", "es": "Espa\u00f1ol (Spanish)", "pt": "Portugu\u00eas (Portuguese)", "it": "Italiano (Italian)", "ru": "\u0420\u0443\u0441\u0441\u043a\u0438\u0439 (Russian)"}
        for _code, _name in _lang_names.items():
            self.lang_menu.add_radiobutton(label=_name, variable=self.home_lang_var, value=_code,
                                           command=(lambda c=_code: self.set_language(c)))
        self.lang_menu.add_separator()
        self.lang_menu.add_command(label=self.strings.get("translate_menu", "✏️ Translate... (new language)"), command=self._open_translate_window)
        self.lang_menu.add_separator()
        self.lang_menu.add_checkbutton(label=self.strings.get("rtl_auto", "Auto RTL - flip layout for Hebrew / Arabic"), variable=self.rtl_auto_var,
                                       command=self._on_rtl_option)
        self.lang_menu.add_checkbutton(label=self.strings.get("rtl_manual", "RTL layout - force right-to-left (manual)"), variable=self.rtl_manual_var,
                                       command=self._on_rtl_option)
        # Language menu layout: N language radiobuttons, separator,
        # Translate, separator, Auto RTL, RTL manual - indices follow from
        # len(_lang_names), so adding a language shifts them automatically.
        self._langmenu_translate_idx = len(_lang_names) + 1
        self._langmenu_rtl_auto_idx = len(_lang_names) + 3
        self._langmenu_rtl_manual_idx = len(_lang_names) + 4
        self.home_theme_btn = tk.Button(side, text="🌙 Dark", anchor="w", relief="flat", padx=10, pady=6,
                                        command=self.toggle_theme)
        self.home_theme_btn.pack(fill="x", pady=(10, 1))
        self.home_lang_status = tk.Label(side, text="", font=("Segoe UI", 8))
        self.home_lang_status.pack(side="bottom", anchor="w", fill="x", pady=(2, 0))
        self.home_recent_label = tk.Label(side, text="Your recent comparisons", font=("Segoe UI", 9, "bold")); self.home_recent_label.pack(anchor="w", pady=(16,4))
        self.recent_listbox=tk.Listbox(side, height=8, font=("Segoe UI", 8)); self.recent_listbox.pack(fill="x")
        # Bottom-left reset: clears the recent list AND both counters
        # (Sessions + Files Compared both count self.recent).
        self.home_reset_btn = tk.Button(side, text=self.strings.get("reset_list", "↺ Reset List"), anchor="w", relief="flat", padx=10, pady=6, command=self.reset_history)
        self.home_reset_btn.pack(fill="x", pady=(8, 0))
        main=tk.Frame(self.home_frame); main.pack(side="left", fill="both", expand=True, padx=12, pady=12); self.home_main=main
        top=tk.Frame(main); top.pack(fill="x")
        self.home_title_label = tk.Label(top, text="Kavline Workspace", font=("Segoe UI", 22, "bold")); self.home_title_label.pack(side="left")
        self.home_search_var=tk.StringVar()
        self.home_search_entry = tk.Entry(top, textvariable=self.home_search_var, font=("Segoe UI", 10), width=28); self.home_search_entry.pack(side="left", padx=16); self.home_search_entry.insert(0, "Search Kavline...")
        self.home_search_entry.bind("<KeyRelease>", lambda e: self.filter_cards())
        self.home_subtitle_label = tk.Label(main, text="Pick what you want to do - compare, merge, or look inside a file. Nothing leaves your computer.", font=("Segoe UI", 10)); self.home_subtitle_label.pack(anchor="w", pady=(2,12))
        stats=tk.Frame(main); stats.pack(fill="x", pady=(0,6))
        self.stat_sessions=tk.Label(stats, text="Sessions\n0", font=("Segoe UI", 12, "bold"), justify="center"); self.stat_sessions.pack(side="left", padx=(0,24))
        self.stat_files=tk.Label(stats, text="Files Compared\n0", font=("Segoe UI", 12, "bold"), justify="center"); self.stat_files.pack(side="left", padx=(0,24))
        self.home_what_label = tk.Label(main, text="What do you want to do?", font=("Segoe UI", 14, "bold")); self.home_what_label.pack(anchor="w", pady=(20,2))
        self.card_frame=tk.Frame(main); self.card_frame.pack(fill="both", expand=True)
        # Grouped by workflow - Kavline's own order and wording, not a flat icon grid
        sections=[
            ("Compare - what changed?", [("Compare Files","📄","Two files, side by side","Text"),("Compare Folders","📁","Two folders, every file","Folders"),("Compare Tables","▦","Excel / CSV, row by row","Tables"),("Compare Pictures","🖼","Images - size, format, content","Images")]),
            ("Merge & Sync - bring things together", [("Merge Text","⇄","Original + both versions, shows disagreements","Merge"),("Merge Folders","📂","Two folders into one, safely","Folder Merge"),("Sync Folders","🔄","One-way: source → target","Folder Sync")]),
            ("Inspect & Edit - look inside", [("Edit Text","✏️","Open one file and edit it","Text Edit"),("Raw View","⬡","See what's really inside the file","Hex"),("Song Info","🎵","Song info: title, artist, album","Media"),("File Info","🏷","Version, size, date, content","Version"),("Windows Settings","🧩","Compare two Windows settings","Registry")]),
        ]
        self.cards=[]; self.section_labels=[]; self.section_rows=[]; self.card_group={}; self.home_filter_group=None
        sec_keys = ["sec_compare", "sec_merge", "sec_inspect"]
        sec_groups = ["compare", "merge", "inspect"]
        for sec_idx, (sec_title, items) in enumerate(sections):
            sl = tk.Label(self.card_frame, text=sec_title, font=("Segoe UI", 13, "bold"), fg="#111827")
            sl.pack(anchor="w", pady=(14,6)); self.section_labels.append(sl)
            row=tk.Frame(self.card_frame); row.pack(fill="x"); self.section_rows.append(row)
            for title, icon, desc, tool in items:
                card=tk.Frame(row, relief="flat", borderwidth=1, padx=12, pady=10, highlightthickness=1, highlightbackground="#E2E8F0")
                card.pack(side="left", fill="both", expand=True, padx=4, pady=2)
                tl = tk.Label(card, text=f"{icon}  {title}", font=("Segoe UI", 11, "bold")); tl.pack(anchor="w")
                dl = tk.Label(card, text=desc, font=("Segoe UI", 9), wraplength=200, justify="left"); dl.pack(anchor="w", pady=(2,8))
                # Wrap at the card's REAL width (minus padding), not a fixed
                # 200px: a long desc (e.g. Merge Text) must not drop its
                # last word to a second line while the card still has room.
                def _fit_desc(_e=None, _dl=dl, _card=card):
                    try:
                        _w = _card.winfo_width() - 24
                        if _w > 60: _dl.configure(wraplength=_w)
                    except Exception: pass
                card.bind("<Configure>", _fit_desc)
                ob = tk.Button(card, text="Open →", bg="#D9732B", fg="white", activebackground="#C25E1F", relief="flat", padx=12, pady=4, command=lambda tt=tool: self.open_tool(tt)); ob.pack(anchor="w")
                self.cards.append((card, title, desc, tl, dl, ob, icon)); self.card_group[id(card)] = sec_groups[sec_idx]
        # ===== COMPARE =====
        cf=self.compare_frame
        self.top=tk.Frame(cf); self.top.pack(fill="x", padx=12, pady=10)
        self.btn_home=tk.Button(self.top, text=self.strings.get("home", "⌂ Home"), command=self.show_home, font=("Segoe UI", 11, "bold")); self.btn_home.pack(side="left", padx=(0,10))
        self.logo_label = self._logo_image(self.top, size=36); self.logo_label.pack(side="left", padx=(0,6))
        self.tagline_label=tk.Label(self.top, text="  See Every Line  •  100% Offline", font=("Segoe UI", 10)); self.tagline_label.pack(side="left")
        self.tool_label=tk.Label(self.top, text=f"  •  {self._tool_title()}", font=("Segoe UI", 10, "bold")); self.tool_label.pack(side="left")
        ctrl=tk.Frame(cf); ctrl.pack(fill="x", padx=12, pady=4); self.ctrl_frame=ctrl
        self.btn_left=tk.Button(ctrl, text="Open Left File", command=self.open_left); self.btn_left.pack(side="left", padx=2)
        self.btn_right=tk.Button(ctrl, text="Open Right File", command=self.open_right); self.btn_right.pack(side="left", padx=2)
        self.btn_swap=tk.Button(ctrl, text="⇄ Swap", command=self.swap); self.btn_swap.pack(side="left", padx=2)
        # No Folder Compare button here on purpose: this toolbar is shared
        # by every compare window, and Folder Compare is started from the
        # Home card (Compare Folders) - it has no meaning inside a text /
        # table / picture comparison.
        self.btn_export=tk.Button(ctrl, text="Export HTML", command=self.export_html); self.btn_export.pack(side="left", padx=2)
        # One shared toolbar serves every tool window, so this Reset sits
        # next to Export HTML in all of them. It clears the current
        # comparison only - it never touches the recent list / counters.
        self.btn_reset=tk.Button(ctrl, text=self.strings.get("reset_view", "↺ Reset"), command=self.reset_view); self.btn_reset.pack(side="left", padx=2)
        self.btn_next_diff=tk.Button(ctrl, text=self.strings.get("next_diff", "▼ Next Diff"), command=self.goto_next_diff); self.btn_next_diff.pack(side="left", padx=2)
        self.btn_prev_diff=tk.Button(ctrl, text=self.strings.get("prev_diff", "▲ Prev Diff"), command=self.goto_prev_diff); self.btn_prev_diff.pack(side="left", padx=2)
        self.btn_copy_block=tk.Button(ctrl, text=self.strings.get("copy_block", "Copy Block →"), command=self.copy_block); self.btn_copy_block.pack(side="left", padx=2)
        self.btn_copy_block_rev=tk.Button(ctrl, text=self.strings.get("copy_block_rev", "← Copy Block"), command=lambda: self.copy_block("rl")); self.btn_copy_block_rev.pack(side="left", padx=2)
        self.btn_undo=tk.Button(ctrl, text=self.strings.get("undo", "↩ Undo"), command=self.undo); self.btn_undo.pack(side="left", padx=2)
        self.ignore_ws_var=tk.BooleanVar(value=False); self.ignore_case_var=tk.BooleanVar(value=False)
        self.cb_ignore_ws=tk.Checkbutton(ctrl, text=self.strings.get("ignore_ws", "Ignore whitespace"), variable=self.ignore_ws_var, command=self.render_diff); self.cb_ignore_ws.pack(side="left", padx=2)
        self.cb_ignore_case=tk.Checkbutton(ctrl, text=self.strings.get("ignore_case", "Ignore case"), variable=self.ignore_case_var, command=self.render_diff); self.cb_ignore_case.pack(side="left", padx=2)
        self.btn_wrap=tk.Button(ctrl, text=self.strings.get("wrap_on", "Wrap: On") if getattr(self, "_wrap_on", False) else self.strings.get("wrap_off", "Wrap: Off"), command=self.toggle_wrap); self.btn_wrap.pack(side="left", padx=2)
        self.search_var=tk.StringVar(); self.search_entry=tk.Entry(ctrl, textvariable=self.search_var, width=16); self.search_entry.pack(side="left", padx=2)
        self.btn_find=tk.Button(ctrl, text=self.strings.get("find", "Find"), command=self.find_in_panes); self.btn_find.pack(side="left", padx=2)
        # No theme / language controls here - both live only in the Home sidebar.
        status_row = tk.Frame(cf)
        status_row.pack(fill="x", padx=12, pady=2)
        self.status=tk.Label(status_row, text=self.strings.get("ready", "Ready - Open two files or two folders"), anchor="w", font=("Segoe UI", 9)); self.status.pack(side="left", fill="x", expand=True)
        self.status_pill=tk.Label(status_row, text=format_status_pill(lang=getattr(self, "lang", "en")), anchor="e", font=("Consolas", 8, "bold"), padx=8, pady=1); self.status_pill.pack(side="right")
        self.merge_frame=tk.Frame(cf)
        self.merge_label=tk.Label(self.merge_frame, text=self.strings.get("merge_frame_label", "3-way Merge: Base / Left / Right"), font=("Segoe UI", 10, "bold")); self.merge_label.pack(side="left", padx=4)
        self.btn_open_base=tk.Button(self.merge_frame, text=self.strings.get("merge_open_base", "Open Base..."), command=self.open_base); self.btn_open_base.pack(side="left", padx=2)
        self.btn_auto_merge=tk.Button(self.merge_frame, text=self.strings.get("merge_auto", "Auto Merge →"), command=self.auto_merge); self.btn_auto_merge.pack(side="left", padx=6)
        self.btn_save_merged=tk.Button(self.merge_frame, text=self.strings.get("merge_save", "Save Merged..."), command=self.save_merged); self.btn_save_merged.pack(side="left", padx=2)
        self.btn_hide_merged=tk.Button(self.merge_frame, text=self.strings.get("merge_hide", "Hide Merged"), command=self._hide_merged_pane); self.btn_hide_merged.pack(side="left", padx=2)
        panes=tk.PanedWindow(cf, orient="horizontal", sashwidth=6); panes.pack(fill="both", expand=True, padx=12, pady=4); self.panes=panes
        left_frame=tk.Frame(panes); panes.add(left_frame, minsize=300); self.left_frame=left_frame
        self.left_label=tk.Label(left_frame, text="LEFT", font=("Segoe UI", 9, "bold")); self.left_label.pack(anchor="w")
        self.left_gutter=tk.Text(left_frame, width=5, wrap="none", font=("Consolas", 10), state="disabled", takefocus=0, bg="#F3F4F6", fg="#6B7280"); self.left_gutter.pack(side="left", fill="y"); self.left_gutter.bind("<MouseWheel>", lambda e: self._on_left_scroll("scroll", -1 if e.delta>0 else 1, "units")); self.left_gutter.bind("<Button-4>", lambda e: self._on_left_scroll("scroll", -1, "units")); self.left_gutter.bind("<Button-5>", lambda e: self._on_left_scroll("scroll", 1, "units"))
        self.left_text=tk.Text(left_frame, wrap="none", font=("Consolas", 10), undo=True); self.left_text.pack(side="left", fill="both", expand=True)
        left_scroll=tk.Scrollbar(left_frame, orient="vertical", command=self._on_left_scroll); left_scroll.pack(side="right", fill="y")
        self.left_text.config(yscrollcommand=self._left_yscroll); self.left_scroll=left_scroll
        right_frame=tk.Frame(panes); panes.add(right_frame, minsize=300); self.right_frame=right_frame
        self.right_label=tk.Label(right_frame, text="RIGHT", font=("Segoe UI", 9, "bold")); self.right_label.pack(anchor="w")
        self.right_gutter=tk.Text(right_frame, width=5, wrap="none", font=("Consolas", 10), state="disabled", takefocus=0, bg="#F3F4F6", fg="#6B7280"); self.right_gutter.pack(side="left", fill="y"); self.right_gutter.bind("<MouseWheel>", lambda e: self._on_right_scroll("scroll", -1 if e.delta>0 else 1, "units")); self.right_gutter.bind("<Button-4>", lambda e: self._on_right_scroll("scroll", -1, "units")); self.right_gutter.bind("<Button-5>", lambda e: self._on_right_scroll("scroll", 1, "units"))
        self.right_text=tk.Text(right_frame, wrap="none", font=("Consolas", 10), undo=True); self.right_text.pack(side="left", fill="both", expand=True)
        right_scroll=tk.Scrollbar(right_frame, orient="vertical", command=self._on_right_scroll); right_scroll.pack(side="right", fill="y")
        self.right_text.config(yscrollcommand=self._right_yscroll); self.right_scroll=right_scroll
        bottom=tk.Frame(cf); bottom.pack(fill="x", padx=12, pady=6); self.bottom_frame=bottom
        self.btn_copy_left=tk.Button(bottom, text="← Copy Left", command=self.copy_left); self.btn_copy_left.pack(side="left", padx=4)
        self.btn_copy_right=tk.Button(bottom, text="Copy Right →", command=self.copy_right); self.btn_copy_right.pack(side="left", padx=4)
        self.btn_save_left=tk.Button(bottom, text=self.strings.get("save_left", "Save Left"), command=self.save_left); self.btn_save_left.pack(side="left", padx=4)
        self.btn_save_right=tk.Button(bottom, text=self.strings.get("save_right", "Save Right"), command=self.save_right); self.btn_save_right.pack(side="left", padx=4)
        self.footer_label=tk.Label(bottom, text="Kavline v1.0 • Offline • Your files never leave this computer", font=("Segoe UI", 8)); self.footer_label.pack(side="right")
    def show_home(self):
        self.compare_frame.pack_forget(); self.home_frame.pack(fill="both", expand=True); self.refresh_home()
    def refresh_home(self):
        try:
            self.stat_sessions.config(text=f"{self.strings.get('stat_sessions','Sessions')}\n{len(self.recent)}"); self.stat_files.config(text=f"{self.strings.get('stat_files','Files Compared')}\n{len(self.recent)}")
            self.recent_listbox.delete(0, "end")
            for r in self.recent[:10]: self.recent_listbox.insert("end", r[2] if isinstance(r, (list, tuple)) and len(r) >= 3 else r)
        except Exception: pass
    def filter_cards(self):
        q = _strip_bidi(self.home_search_var.get()).strip().lower()
        ph = _strip_bidi(self.strings.get("home_search", "")).strip().lower()
        if q in ("", ph): q = ""
        group = getattr(self, "home_filter_group", None)
        side = "right" if self._effective_rtl() else "left"
        _tool_order = ["Text", "Folders", "Tables", "Images", "Merge", "Folder Merge", "Folder Sync", "Text Edit", "Hex", "Media", "Version", "Registry"]
        for _idx, (card, title, desc, *_rest) in enumerate(self.cards):
            show = (q in _strip_bidi(title).lower() or q in _strip_bidi(desc).lower()) if q else True
            if group is not None and self.card_group.get(id(card)) != group: show = False
            if getattr(self, "home_hide_secondary", False) and not q and _idx < len(_tool_order):
                if is_secondary_tool(_tool_order[_idx]): show = False
            try:
                if show: card.pack(side=side, fill="both", expand=True, padx=4, pady=2)
                else: card.pack_forget()
            except Exception: pass
        # Hide whole sections that the group filter excludes.
        _groups = ["compare", "merge", "inspect"]
        for _i, (_lbl, _row) in enumerate(zip(getattr(self, "section_labels", []), getattr(self, "section_rows", []))):
            try:
                if group is not None and _groups[_i] != group:
                    _lbl.pack_forget(); _row.pack_forget()
                else:
                    _lbl.pack(anchor="e" if self._effective_rtl() else "w", pady=(14, 6)); _row.pack(fill="x")
            except Exception: pass
    def goto_section(self, group):
        """Sidebar meaning: filter the Home workspace to one workflow group
        (None = Workspace = show everything). Cards open tools; the sidebar filters."""
        self.home_filter_group = group
        self.show_home()
        try:
            self.home_search_entry.delete(0, "end")
            self.home_search_entry.insert(0, self.strings.get("home_search", ""))
        except Exception: pass
        self.filter_cards()
        self._update_nav_buttons()
    def _update_nav_buttons(self):
        _map = {"nav_workspace": None, "nav_compare": "compare", "nav_merge": "merge", "nav_inspect": "inspect"}
        for key, btn in getattr(self, "home_nav_btns", {}).items():
            try:
                active = (_map.get(key) == getattr(self, "home_filter_group", None))
                btn.configure(bg=self.theme["button"] if active else self.theme["panel"],
                              fg=self.theme["button_text"] if active else self.theme["text"])
            except Exception: pass
    def _tool_title(self):
        # The compare header shows the current tool by its translated card
        # title - card_titles order matches the card sections in build_ui.
        order = ["Text", "Folders", "Tables", "Images", "Merge", "Folder Merge", "Folder Sync", "Text Edit", "Hex", "Media", "Version", "Registry"]
        titles = self.strings.get("card_titles", [])
        try: idx = order.index(getattr(self, "current_tool", "Text"))
        except ValueError: return getattr(self, "current_tool", "Text")
        return titles[idx] if idx < len(titles) else getattr(self, "current_tool", "Text")
    def open_tool(self, tool):
        self.current_tool=tool or "Text"
        try: self.tool_label.config(text=f"  •  {self._tool_title()}")
        except Exception: pass
        self.home_frame.pack_forget(); self.compare_frame.pack(fill="both", expand=True)
        try: self.merge_frame.pack_forget()
        except Exception: pass
        try: self.edit_frame.pack_forget(); self.panes.pack(fill="both", expand=True, padx=12, pady=4)
        except Exception: pass
        if self.current_tool=="Merge":
            self.merge_frame.pack(fill="x", padx=12, pady=2); self.status.config(text=self.strings.get("hint_merge", "Merge: Open Base, Left and Right, then Auto Merge"))
        elif self.current_tool=="Folders": self.compare_folders()
        elif self.current_tool=="Folder Merge": self.folder_merge()
        elif self.current_tool=="Folder Sync": self.folder_sync()
        elif self.current_tool=="Text Edit": self.show_text_edit()
        elif self.current_tool=="Registry": self.registry_compare()
        elif self.current_tool=="Version": self.version_compare()
        elif self.current_tool=="Media": self.status.config(text=self.strings.get("hint_media", "Media: Open two .mp3 files - compares ID3 tags"))
        elif self.current_tool=="Hex": self.status.config(text=self.strings.get("hint_hex", "Hex: Open two binary files (.exe / .dll / .bin)"))
        elif self.current_tool=="Images": self.status.config(text=self.strings.get("hint_images", "Images: Open two images (.png / .jpg / .gif) - v1.0 compares metadata + hash"))
        elif self.current_tool=="Tables": self.status.config(text=self.strings.get("hint_tables", "Tables: Open two .xlsx / .csv files"))
        elif self.current_tool=="Text": self.status.config(text=self.strings.get("ready", "Ready - Open two files or two folders"))
    def _pick_two_folders(self):
        a=filedialog.askdirectory(title=self.strings.get("dlg_left_folder", "Left / Source Folder"))
        if not a: return None, None
        b=filedialog.askdirectory(title=self.strings.get("dlg_right_folder", "Right / Target Folder"))
        if not b: return None, None
        return a, b
    def _ask_merge_rule(self):
        """Both sides changed some files and there is no common base. Ask once
        which side wins instead of declaring every differing file a conflict."""
        result={"v": "skip"}
        win=tk.Toplevel(self.root); win.title(self.strings.get("merge_rule_title", "Both sides changed")); win.geometry("460x200"); win.transient(self.root); win.grab_set()
        tk.Label(win, text=self.strings.get("merge_rule_q", "Some files changed on BOTH sides. Which version wins?"), wraplength=420).pack(padx=12, pady=10)
        for label, val in [(self.strings.get("merge_rule_newest", "Newest wins (by modification time)"), "newest"), (self.strings.get("merge_rule_left", "Left wins"), "left"), (self.strings.get("merge_rule_skip", "Skip conflicts (do not overwrite)"), "skip")]:
            tk.Button(win, text=label, command=lambda v=val: (result.__setitem__("v", v), win.destroy())).pack(fill="x", padx=12, pady=3)
        self.apply_theme(win)
        self.root.wait_window(win)
        return result["v"]
    def folder_merge(self):
        left, right=self._pick_two_folders()
        if not left: return
        if _folders_overlap(left, right):
            self.status.config(text=self.strings.get("folders_overlap", "The two folders overlap (one contains the other). Pick two separate folders.")); return
        self.status.config(text=self.strings.get("merge_scanning", "Scanning for Folder Merge...")); self.root.update()
        ld,_,ltrunc,lerr=scan_folder_fast(left); rd,_,rtrunc,rerr=scan_folder_fast(right)
        ld={k:v for k,v in ld.items() if not k.lower().endswith(".bak")}; rd={k:v for k,v in rd.items() if not k.lower().endswith(".bak")}
        if ltrunc or rtrunc or lerr or rerr:
            self.status.config(text=self.strings.get("scan_incomplete", "Folder scan was incomplete - Merge/Sync refused. Some files may be missing or unreadable.")); return
        diffs=[]
        for k in sorted(set(ld)|set(rd)):
            if k in ld and k in rd:
                # No size cap: a large file with the same size but different
                # content used to be reported SAME and never merged.
                # A failed hash ("") proves nothing either: treat
                # unverifiable files as different, like folder compare's
                # HASH FAILED, instead of silently skipping them.
                # Different size already proves different content - hashing
                # both files first only wastes disk reads (60MB files).
                if ld[k][0]!=rd[k][0]: diffs.append(k)
                else:
                    lh=file_hash_lazy(os.path.join(left,k)); rh=file_hash_lazy(os.path.join(right,k))
                    if not lh or not rh or lh!=rh: diffs.append(k)
        rule="skip"
        if diffs: rule=self._ask_merge_rule()
        keys=sorted(set(ld)|set(rd)); actions=[]; self._merge_actions=[]
        for k in keys:
            if k in ld and k not in rd: actions.append(self.strings.get("merge_copy_lr", "COPY Left → Right: {k}").format(k=k)); self._merge_actions.append(("L2R", left, right, k))
            elif k in rd and k not in ld: actions.append(self.strings.get("merge_copy_rl", "COPY Right → Left: {k}").format(k=k)); self._merge_actions.append(("R2L", left, right, k))
            elif k in diffs:
                if rule=="newest":
                    if ld[k][1] >= rd[k][1]: actions.append(self.strings.get("merge_newest_left", "MERGE Newest (Left) → Right: {k}").format(k=k)); self._merge_actions.append(("L2R", left, right, k))
                    else: actions.append(self.strings.get("merge_newest_right", "MERGE Newest (Right) → Left: {k}").format(k=k)); self._merge_actions.append(("R2L", left, right, k))
                elif rule=="left": actions.append(self.strings.get("merge_rule_left_applied", "MERGE Left wins → Right: {k}").format(k=k)); self._merge_actions.append(("L2R", left, right, k))
                else: actions.append(self.strings.get("merge_conflict", "CONFLICT (both changed, not auto-merged): {k}").format(k=k)); self._merge_actions.append(("CONFLICT", left, right, k))
            else: actions.append(self.strings.get("merge_same", "SAME: {k}").format(k=k))
        self.left_lines=actions; self.right_lines=[""]*len(actions); self._panes_are_file_content=False; self.render_diff()
        to_copy=[a for a in self._merge_actions if a[0]!='CONFLICT']
        if not to_copy:
            self.status.config(text=self.strings.get("merge_nothing_to_apply", "Folder Merge: nothing to apply - all files are identical (CONFLICT files are skipped)."))
            return
        self.status.config(text=self.strings.get("merge_status", "Folder Merge: {n} items. CONFLICT files are NOT overwritten.").format(n=len(actions)))
        if self.ask_yes_no(self.strings.get("merge_ask_title", "Folder Merge"), self.strings.get("merge_ask", "Apply merge?\n{n} files will be copied.\nCONFLICT files will be skipped.").format(n=len(to_copy))): self.apply_folder_merge()
    def apply_folder_merge(self):
        import shutil; done=0; errors=[]
        for kind, left, right, k in getattr(self, "_merge_actions", []):
            try:
                if kind=="L2R": src, dst=os.path.join(left,k), os.path.join(right,k)
                elif kind=="R2L": src, dst=os.path.join(right,k), os.path.join(left,k)
                else: continue
                # Never copy through a symlink at the destination: copy2
                # would follow it and overwrite a file outside both folders.
                if _path_below_has_symlink(right if kind=="L2R" else left, k):
                    errors.append(f"{k}: destination is a symlink - skipped"); continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.exists(dst) and not backup_file(dst):
                    errors.append(f"{k}: backup failed - skipped"); continue
                shutil.copy2(src,dst); done+=1
            except Exception as e:
                errors.append(f"{k}: {e}"); logger.exception("folder merge failed: %s", k)
        msg=self.strings.get("merge_done", "Folder Merge applied: {n} files copied").format(n=done)
        if errors: msg += self.strings.get("merge_errors", " | FAILED ({n}): {e}").format(n=len(errors), e="; ".join(errors[:3]))
        self.status.config(text=msg)
    def folder_sync(self):
        src=filedialog.askdirectory(title=self.strings.get("dlg_src_folder", "Source Folder (sync FROM)"))
        if not src: return
        dst=filedialog.askdirectory(title=self.strings.get("dlg_dst_folder", "Target Folder (sync TO - files here will be overwritten)"))
        if not dst: return
        if _folders_overlap(src, dst):
            self.status.config(text=self.strings.get("folders_overlap", "The two folders overlap (one contains the other). Pick two separate folders.")); return
        sd,_,strunc,serr=scan_folder_fast(src); td,_,ttrunc,terr=scan_folder_fast(dst)
        sd={k:v for k,v in sd.items() if not k.lower().endswith(".bak")}; td={k:v for k,v in td.items() if not k.lower().endswith(".bak")}
        if strunc or ttrunc or serr or terr:
            self.status.config(text=self.strings.get("scan_incomplete", "Folder scan was incomplete - Merge/Sync refused. Some files may be missing or unreadable.")); return
        keys=sorted(set(sd)|set(td)); actions=[]; self._sync_actions=[]
        for k in keys:
            if k in sd and k not in td: actions.append(self.strings.get("sync_copy", "COPY Source → Target: {k}").format(k=k)); self._sync_actions.append((src,dst,k))
            elif k in sd and k in td:
                # No size cap: a large file with the same size but different
                # content used to be reported SAME and never copied.
                # A failed hash ("") proves nothing either: treat
                # unverifiable files as different, like folder compare's
                # HASH FAILED, instead of silently skipping them.
                # Different size already proves different content - hashing
                # both files first only wastes disk reads (60MB files).
                if sd[k][0]!=td[k][0]:
                    actions.append(self.strings.get("sync_overwrite", "OVERWRITE Target: {k}").format(k=k)); self._sync_actions.append((src,dst,k))
                else:
                    sh=file_hash_lazy(os.path.join(src,k)); th=file_hash_lazy(os.path.join(dst,k))
                    if not sh or not th or sh!=th: actions.append(self.strings.get("sync_overwrite", "OVERWRITE Target: {k}").format(k=k)); self._sync_actions.append((src,dst,k))
                    else: actions.append(self.strings.get("merge_same", "SAME: {k}").format(k=k))
            else: actions.append(self.strings.get("sync_only_target", "ONLY in Target (left alone): {k}").format(k=k))
        self.left_lines=actions; self.right_lines=[""]*len(actions); self._panes_are_file_content=False; self.render_diff()
        if not self._sync_actions:
            self.status.config(text=self.strings.get("sync_nothing", "Folder Sync: nothing to copy - target is already up to date."))
            return
        self.status.config(text=self.strings.get("sync_status", "Folder Sync: {n} files would be copied to Target.").format(n=len(self._sync_actions)))
        _dry = self.sync_dry_run_summary([{"action": a} for a in actions]) if hasattr(self, "sync_dry_run_summary") else {}
        _dry_line = f"\nDry-run: copy={_dry.get('copy', 0)}, overwrite={_dry.get('overwrite', 0)}, skip={_dry.get('skip', 0)}" if _dry else ""
        if self.ask_yes_no(self.strings.get("sync_ask_title", "Folder Sync"), self.strings.get("sync_ask", "Sync {n} files from Source to Target?\nTarget files WILL be overwritten.").format(n=len(self._sync_actions)) + _dry_line):
            import shutil; done=0; errors=[]
            for s,d,k in self._sync_actions:
                try:
                    dst_p=os.path.join(d,k)
                    # Never copy through a symlink at the destination: copy2
                    # would follow it and overwrite a file outside both folders.
                    if _path_below_has_symlink(d, k):
                        errors.append(f"{k}: destination is a symlink - skipped"); continue
                    os.makedirs(os.path.dirname(dst_p), exist_ok=True)
                    if os.path.exists(dst_p) and not backup_file(dst_p):
                        errors.append(f"{k}: backup failed - skipped"); continue
                    shutil.copy2(os.path.join(s,k), dst_p); done+=1
                except Exception as e:
                    errors.append(f"{k}: {e}"); logger.exception("folder sync failed: %s", k)
            msg=self.strings.get("sync_done", "Folder Sync done: {n} files copied").format(n=done)
            if errors: msg += self.strings.get("sync_errors", " | FAILED ({n}): {e}").format(n=len(errors), e="; ".join(errors[:3]))
            self.status.config(text=msg)
    def show_text_edit(self):
        try: self.panes.pack_forget()
        except Exception: pass
        if not hasattr(self, "edit_frame"):
            ef=tk.Frame(self.compare_frame); self.edit_frame=ef
            tk.Label(ef, text=self.strings.get("edit_label", "Text Edit - open one file, edit, save"), font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=12)
            btns=tk.Frame(ef); btns.pack(fill="x", padx=12, pady=4)
            tk.Button(btns, text=self.strings.get("edit_open_btn", "Open File..."), command=self.edit_open).pack(side="left", padx=2)
            tk.Button(btns, text=self.strings.get("edit_save_btn", "Save"), command=self.edit_save).pack(side="left", padx=2)
            tk.Button(btns, text=self.strings.get("edit_saveas_btn", "Save As..."), command=self.edit_save_as).pack(side="left", padx=2)
            self.edit_text=tk.Text(ef, wrap="none", font=("Consolas", 10), undo=True); self.edit_text.pack(fill="both", expand=True, padx=12, pady=4); self.edit_text.bind("<<Modified>>", self._on_edit_modified)
            self.edit_path=""
        self.edit_frame.pack(fill="both", expand=True); self.status.config(text=self.strings.get("hint_textedit", "Text Edit: Open File, edit, Save"))
    def _on_edit_modified(self, event=None):
        try:
            if self.edit_text.edit_modified(): self.edit_dirty=True; self.edit_text.edit_modified(False)
        except Exception: pass
    def edit_open(self):
        # Opening another file used to silently drop unsaved edits.
        if getattr(self, "edit_dirty", False):
            ans=self.ask_yes_no_cancel(self.strings.get("close_ask_title", "Unsaved changes"), self.strings.get("edit_open_dirty_ask", "Save changes before opening another file?"))
            if ans=="cancel": return
            if ans=="save":
                try: self.edit_save()
                except Exception: logger.exception("save on open failed")
                if getattr(self, "edit_dirty", False): return
        p=filedialog.askopenfilename(title=self.strings.get("dlg_edit_open", "Open File to Edit"), filetypes=FILETYPES)
        if not p: return
        if not hasattr(self, "edit_text"): self.show_text_edit()
        ext=os.path.splitext(p)[1].lower()
        if ext in _NON_TEXT_EXTS or _looks_binary(p):
            self.status.config(text=self.strings.get("edit_blocked", "Cannot edit this file type here - saving would destroy its formatting. Open it with its own app.")); logger.info("edit blocked (binary/format): %s", p); return
        lines,total,truncated=load_text_lazy(p, lang=self.lang)
        if truncated:
            self.status.config(text=self.strings.get("edit_truncated", "File is truncated in preview - editing is blocked to avoid silently cutting it.")); logger.info("edit blocked (truncated): %s", p); return
        self.edit_path=p; self.edit_encoding=detect_encoding(p); self.edit_newline=detect_newline(p); self.edit_endings=_line_endings_for(p, self.edit_encoding)
        self.edit_ends_with_newline=_file_ends_with_newline(p, self.edit_encoding)
        self.edit_text.delete("1.0","end"); self.edit_text.insert("1.0","\n".join(lines))
        try: self.edit_text.edit_modified(False)
        except Exception: pass
        self.edit_dirty=False
        self.status.config(text=self.strings.get("editing_status", "Editing: {name}").format(name=os.path.basename(p)))
    def edit_save(self):
        if not self.edit_path: self.edit_save_as(); return
        try:
            text=self.edit_text.get("1.0","end-1c")
            # Same U+FFFD guard as save_side: never write replacements to disk.
            if '\ufffd' in text:
                self.status.config(text=self.strings.get("save_blocked_replacement", "This text contains replacement characters (\ufffd) - the file was loaded with the wrong encoding. Saving would write the damaged characters to disk. Reload with the correct encoding, or delete the \ufffd characters first.")); return
            enc=getattr(self, "edit_encoding", "utf-8") or "utf-8"; nl=getattr(self, "edit_newline", "\n") or "\n"
            endings=getattr(self, "edit_endings", None)
            wlines=text.split("\n")
            if endings is not None and len(wlines)==len(endings):
                text="".join(l+e for l, e in zip(wlines, endings))
            else:
                if getattr(self, "edit_ends_with_newline", False): text=text+"\n"
                if nl != "\n": text=text.replace("\n", nl)
            if not (endings is not None and len(wlines)==len(endings)) and _has_mixed_newlines(self.edit_path, enc):
                if not self.ask_yes_no(self.strings.get("save_mixed_title", "Mixed line endings"), self.strings.get("save_mixed_nl", "Warning: this file mixes line-ending styles. Saving will unify every line to one style.")):
                    self.status.config(text=self.strings.get("save_cancelled", "Save cancelled - the file was not changed")); return
            try:
                data=_encode_text(text, enc, self.edit_path)
            except UnicodeEncodeError:
                if not self.ask_yes_no(self.strings.get("save_utf8_ask_title", "Save as UTF-8?"), self.strings.get("save_utf8_ask", "This file is in {enc}, which cannot hold some characters (for example Hebrew).\nSave it as UTF-8 instead? The file itself stays untouched.").format(enc=enc)):
                    self.status.config(text=self.strings.get("save_kept_original", "Not saved - the file is unchanged.")); return
                enc="utf-8"; self.edit_encoding="utf-8"; data=text.encode(enc)
            if os.path.exists(self.edit_path) and not backup_file(self.edit_path):
                self.status.config(text=self.strings.get("backup_failed", "Backup failed - the file was not changed")); return
            _atomic_write(self.edit_path, data)
            try: self.edit_text.edit_modified(False)
            except Exception: pass
            self.edit_dirty=False; self.status.config(text=self.strings.get("saved_status", "Saved: {path}").format(path=self.edit_path))
        except Exception as e:
            logger.exception("edit_save failed: %s", self.edit_path)
            self.status.config(text=self.strings.get("save_failed", "Save failed: {e}").format(e=e))
    def edit_save_as(self):
        p=filedialog.asksaveasfilename(defaultextension=".txt")
        if p: self.edit_path=p; self.edit_encoding="utf-8"; self.edit_newline="\n"; self.edit_ends_with_newline=False; self.edit_endings=None; self.edit_save()
    def registry_compare(self):
        try: import winreg
        except Exception:
            self.left_lines=[self.strings.get("reg_win_only", "[Registry Compare is Windows-only]")]; self.right_lines=[""]; self._panes_are_file_content=False; self.render_diff(); self.status.config(text=self.strings.get("hint_registry_win", "Registry Compare: Windows only")); return
        win=tk.Toplevel(self.root); win.title(self.strings.get("reg_title", "Registry Compare")); win.geometry("560x180")
        tk.Label(win, text=self.strings.get("reg_left_label", "Left key:")).pack(anchor="w", padx=10, pady=2)
        e1=tk.Entry(win, width=70); e1.insert(0, "HKEY_CURRENT_USER\\Software"); e1.pack(padx=10, fill="x")
        tk.Label(win, text=self.strings.get("reg_right_label", "Right key:")).pack(anchor="w", padx=10, pady=2)
        e2=tk.Entry(win, width=70); e2.insert(0, "HKEY_CURRENT_USER\\Software"); e2.pack(padx=10, fill="x")
        def do_it():
            self.left_lines=self._read_reg_key(e1.get()); self.right_lines=self._read_reg_key(e2.get()); self._panes_are_file_content=False; self.render_diff(); win.destroy(); self.status.config(text=self.strings.get("reg_status", "Registry: {l} left lines vs {r} right lines").format(l=len(self.left_lines), r=len(self.right_lines)))
        tk.Button(win, text=self.strings.get("reg_compare_btn", "Compare"), command=do_it).pack(pady=10)
        self.apply_theme(win)
    def _read_reg_key(self, path):
        try: import winreg
        except Exception: return [self.strings.get("reg_no_winreg", "[winreg not available]")]
        hives={"HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER, "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE, "HKEY_CLASSES_ROOT": winreg.HKEY_CLASSES_ROOT, "HKEY_USERS": winreg.HKEY_USERS, "HKEY_CURRENT_CONFIG": winreg.HKEY_CURRENT_CONFIG}
        parts=path.split("\\",1)
        if len(parts)<2 or parts[0] not in hives: return [self.strings.get("reg_bad_key", "[Bad key: {path}] - use HKEY_...\\Sub\\Key").format(path=path)]
        try: key=winreg.OpenKey(hives[parts[0]], parts[1])
        except Exception as e: return [self.strings.get("reg_cannot", "[Cannot open {path}: {e}]").format(path=path, e=e)]
        lines=[self.strings.get("reg_key", "Key: {path}").format(path=path)]
        try:
            try:
                i=0
                while True:
                    name,val,typ=winreg.EnumValue(key,i); lines.append(self.strings.get("reg_value", "Value: {name} = {val} (type {typ})").format(name=name, val=val, typ=typ)); i+=1
            except OSError as e:
                # ERROR_NO_MORE_ITEMS (259) is the normal end of enumeration -
                # any other OSError (e.g. access denied mid-list) used to be
                # swallowed and the key looked complete.
                if getattr(e, "winerror", 259) != 259:
                    lines.append(self.strings.get("reg_enum_error", "[Could not list values of {path}: {e}]").format(path=path, e=e))
            try:
                i=0
                while True: lines.append(self.strings.get("reg_subkey", "Subkey: {name}").format(name=winreg.EnumKey(key,i))); i+=1
            except OSError as e:
                if getattr(e, "winerror", 259) != 259:
                    lines.append(self.strings.get("reg_enum_error", "[Could not list values of {path}: {e}]").format(path=path, e=e))
        finally:
            # The key handle was never closed.
            try: winreg.CloseKey(key)
            except Exception: pass
        return lines
    def version_compare(self):
        l=filedialog.askopenfilename(title=self.strings.get("dlg_version_left", "Left File (Version)"))
        if not l: return
        r=filedialog.askopenfilename(title=self.strings.get("dlg_version_right", "Right File (Version)"))
        if not r: return
        self.left_lines=self._version_lines(l); self.right_lines=self._version_lines(r); self._panes_are_file_content=False; self.render_diff(); self.status.config(text=self.strings.get("hint_version", "Version Compare: size / date / hash / type"))
    def _version_lines(self, path):
        try:
            st=os.stat(path)
            lines=[self.strings.get("ver_file", "File: {name}").format(name=os.path.basename(path)), self.strings.get("ver_path", "Path: {path}").format(path=path), self.strings.get("ver_size", "Size: {n} bytes").format(n=st.st_size), self.strings.get("ver_modified", "Modified: {dt}").format(dt=datetime.fromtimestamp(st.st_mtime)), self.strings.get("ver_created", "Created: {dt}").format(dt=datetime.fromtimestamp(st.st_ctime)), self.strings.get("ver_ext", "Extension: {ext}").format(ext=os.path.splitext(path)[1]), self.strings.get("ver_md5", "MD5: {h}").format(h=file_hash_lazy(path))]
            if os.path.splitext(path)[1].lower() in (".exe",".dll"):
                try:
                    data=open(path,'rb').read(4096); lines.append(self.strings.get("ver_pe", "PE: {v}").format(v=self.strings.get("ver_pe_yes", "MZ executable") if data[:2]==b'MZ' else self.strings.get("ver_pe_no", "not a PE file")))
                except Exception: pass
                vi=_file_version_info(path)
                if vi.get("FileVersion"): lines.append(self.strings.get("ver_filever", "File Version: {v}").format(v=vi["FileVersion"]))
                if vi.get("ProductVersion"): lines.append(self.strings.get("ver_prodver", "Product Version: {v}").format(v=vi["ProductVersion"]))
                if vi.get("CompanyName"): lines.append(self.strings.get("ver_company", "Company: {v}").format(v=vi["CompanyName"]))
                if vi.get("FileDescription"): lines.append(self.strings.get("ver_desc", "Description: {v}").format(v=vi["FileDescription"]))
            return lines
        except Exception as e: return [self.strings.get("ver_error", "[Error: {e}]").format(e=e)]
    def open_base(self):
        p=filedialog.askopenfilename(title=self.strings.get("dlg_base", "Open Base File"), filetypes=FILETYPES)
        if p: self.base_path=p; self.base_lines,_,self.base_truncated=load_text_lazy(p, lang=self.lang); self.status.config(text=self.strings.get("base_status", "Base: {name}").format(name=os.path.basename(p)))
    def _show_merged_pane(self):
        """Third pane for the merge result. Left/Right keep the originals - the
        merged text is editable here so conflicts can be resolved in place."""
        if not getattr(self, "merged_frame", None):
            mf=tk.Frame(self.panes)
            tk.Label(mf, text=self.strings.get("merged_pane_title", "Merged result (editable - resolve <<<<<<< blocks, then Save Merged)")).pack(anchor="w", padx=6, pady=2)
            conflict_bar = tk.Frame(mf)
            conflict_bar.pack(fill="x", padx=6, pady=(0, 2))
            tk.Button(
                conflict_bar,
                text=self.strings.get("next_conflict_btn", "Next Conflict"),
                command=self.next_conflict,
            ).pack(side="left", padx=2)
            tk.Button(
                conflict_bar,
                text=self.strings.get("accept_left_btn", "Accept Left"),
                command=lambda: self.resolve_current_conflict("left"),
            ).pack(side="left", padx=2)
            tk.Button(
                conflict_bar,
                text=self.strings.get("accept_right_btn", "Accept Right"),
                command=lambda: self.resolve_current_conflict("right"),
            ).pack(side="left", padx=2)
            txt=tk.Text(mf, wrap="none", font=("Consolas", 10), undo=True)
            sb=tk.Scrollbar(mf, orient="vertical", command=txt.yview); txt.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y"); txt.pack(side="left", fill="both", expand=True)
            self.merged_frame=mf; self.merged_text=txt; txt.bind("<<Modified>>", lambda e: self._mark_pane_dirty("merged"))
        try: self.panes.pack(fill="both", expand=True, padx=12, pady=4)
        except Exception: pass
        try: self.panes.add(self.merged_frame, minsize=300)
        except Exception: pass
    def _hide_merged_pane(self):
        try: self.panes.forget(self.merged_frame)
        except Exception: pass
    def _find_conflict_block(self, lines, start_idx=0):
        n = len(lines)
        for i in range(max(0, start_idx), n):
            if lines[i].startswith("<<<<<<<"):
                mid = None
                end = None
                for j in range(i + 1, n):
                    if lines[j].startswith("=======") and mid is None:
                        mid = j
                    elif lines[j].startswith(">>>>>>>"):
                        end = j
                        break
                if mid is not None and end is not None:
                    return (i, mid, end)
        for i in range(0, min(start_idx, n)):
            if lines[i].startswith("<<<<<<<"):
                mid = None
                end = None
                for j in range(i + 1, n):
                    if lines[j].startswith("=======") and mid is None:
                        mid = j
                    elif lines[j].startswith(">>>>>>>"):
                        end = j
                        break
                if mid is not None and end is not None:
                    return (i, mid, end)
        return None

    def next_conflict(self):
        if not getattr(self, "merged_text", None):
            return
        content = self.merged_text.get("1.0", "end-1c")
        lines = content.split("\n")
        try:
            cur_line = int(self.merged_text.index("insert").split(".")[0])
        except Exception:
            cur_line = 1
        blk = self._find_conflict_block(lines, start_idx=cur_line)
        if not blk:
            self.status.config(text=self.strings.get("no_conflicts_left", "No unresolved conflict blocks remaining."))
            return
        start, _, _ = blk
        target = f"{start + 1}.0"
        self.merged_text.mark_set("insert", target)
        self.merged_text.see(target)
        self.merged_text.focus_set()

    def resolve_current_conflict(self, side="left"):
        if not getattr(self, "merged_text", None):
            return
        content = self.merged_text.get("1.0", "end-1c")
        lines = content.split("\n")
        try:
            cur_line = max(0, int(self.merged_text.index("insert").split(".")[0]) - 1)
        except Exception:
            cur_line = 0
        blk = self._find_conflict_block(lines, start_idx=0)
        # Prefer the block containing or closest after the cursor
        all_blocks = []
        idx = 0
        while idx < len(lines):
            b = self._find_conflict_block(lines, start_idx=idx)
            if not b:
                break
            all_blocks.append(b)
            idx = b[2] + 1
        if not all_blocks:
            self.status.config(text=self.strings.get("no_conflicts_left", "No unresolved conflict blocks remaining."))
            return
        chosen = None
        for b in all_blocks:
            if b[0] <= cur_line <= b[2]:
                chosen = b
                break
        if chosen is None:
            chosen = next((b for b in all_blocks if b[0] > cur_line), all_blocks[0])
        start, mid, end = chosen
        replacement = lines[start + 1:mid] if side == "left" else lines[mid + 1:end]
        new_lines = lines[:start] + replacement + lines[end + 1:]
        new_text = "\n".join(new_lines)
        self.merged_text.delete("1.0", "end")
        self.merged_text.insert("1.0", new_text)
        self.merged_lines = new_lines
        self.merged_dirty = True
        remaining = merge_resolution_summary(new_text).get("unresolved", 0)
        self.merge_conflicts = remaining
        self.update_status_pill(conflicts=remaining)
        target = f"{min(start + 1, max(1, len(new_lines)))}.0"
        self.merged_text.mark_set("insert", target)
        self.merged_text.see(target)
        self.status.config(
            text=self.strings.get("conflict_resolved_status", "Conflict resolved ({side}) - {c} conflict(s) remaining.").format(side=side, c=remaining)
        )

    def auto_merge(self):
        # Re-running the merge overwrites the merged pane - offer to save
        # an edited merge result first.
        if not self._confirm_discard_pane("merged", self.strings.get("merge_rerun_dirty_ask", "The merged result has unsaved edits. Save it before merging again?")): return
        if not self.base_path or not self.left_path or not self.right_path:
            self.status.config(text=self.strings.get("merge_need", "Merge: open Base, Left and Right first")); return
        # A truncated file would merge only its first 20,000 lines - the old
        # code ignored the flag and silently produced a partial merge.
        if getattr(self, "base_truncated", False) or getattr(self, "left_truncated", False) or getattr(self, "right_truncated", False):
            self.status.config(text=self.strings.get("merge_blocked_truncated", "Merge blocked: one of the files was truncated in preview (over 20,000 lines). Open the full files first.")); return
        out, conflicts = _three_way_merge(self.base_lines, self.left_lines, self.right_lines)
        self.merged_lines=out
        self._show_merged_pane()
        self.merged_text.delete("1.0", "end"); self.merged_text.insert("1.0", "\n".join(out)); self.merged_text.edit_modified(False); self.merged_dirty=False
        self.status.config(text=self.strings.get("merged_status", "Merged: {n} lines, {c} conflict(s) - resolve <<<<<<< blocks in the Merged pane, then Save Merged").format(n=len(out), c=conflicts)); self.merge_conflicts = conflicts; self.update_status_pill(conflicts=conflicts)
    def save_merged(self):
        lines=None
        if getattr(self, "merged_text", None) is not None and getattr(self, "merged_lines", []):
            # split("\n") only: splitlines() would also split INSIDE a line on
            # \x0b, \x0c, U+2028, NEL - and "".split("\n") is [""], so a cleared
            # pane stays empty instead of falling back to the original merge.
            try: lines=self.merged_text.get("1.0", "end-1c").split("\n")
            except Exception: lines=None
        if not lines: lines=self.merged_lines
        if not lines: self.status.config(text=self.strings.get("merge_nothing", "Nothing merged yet - click Auto Merge first")); return
        # The merge inherits U+FFFD replacements from the loaded files - block.
        _merge_summary = merge_resolution_summary("\n".join(lines))
        if _merge_summary.get("unresolved", 0) > 0:
            _warn = self.strings.get(
                "merge_unresolved_ask",
                "There are {c} unresolved conflict block(s) (<<<<<<<). Save merged output anyway?"
            ).format(c=_merge_summary["unresolved"])
            if not self.ask_yes_no(self.strings.get("merge_unresolved_title", "Unresolved Conflicts"), _warn):
                self.status.config(text=self.strings.get("merge_save_cancelled", "Save cancelled - unresolved conflicts remain."))
                return
        if any('\ufffd' in ln for ln in lines):
            self.status.config(text=self.strings.get("save_blocked_replacement", "This text contains replacement characters (\ufffd) - the file was loaded with the wrong encoding. Saving would write the damaged characters to disk. Reload with the correct encoding, or delete the \ufffd characters first.")); return
        p=filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text","*.txt"),("All","*.*")])
        if p:
            try:
                if os.path.exists(p) and not backup_file(p):
                    self.status.config(text=self.strings.get("backup_failed", "Backup failed - the file was not changed")); return
                if os.path.exists(p):
                    # Overwriting an existing file keeps ITS encoding, newline
                    # style and trailing newline - like every other save
                    # (see _encode_lines_keep_endings). A new file stays
                    # UTF-8 / LF / no trailing newline, as before.
                    enc = detect_encoding(p)
                    nl = detect_newline(p)
                    endnl = _file_ends_with_newline(p, enc)
                    endings = _line_endings_for(p, enc)
                    try:
                        # Compute bytes BEFORE the replace: the BOM is read
                        # from the current file inside _encode_lines_keep_endings,
                        # and reading it after the replace would see the new
                        # file and fall back to LE.
                        data = _encode_lines_keep_endings(lines, enc, nl, endnl, endings, p)
                    except UnicodeEncodeError:
                        if not self.ask_yes_no(self.strings.get("save_enc_title", "Encoding"), self.strings.get("save_enc_ask", "Some characters cannot be stored in {enc}.\nSave this file as UTF-8 instead?").format(enc=enc)):
                            self.status.config(text=self.strings.get("save_cancelled", "Save cancelled - the file was not changed")); return
                        data = _encode_lines_keep_endings(lines, 'utf-8', nl, endnl, endings, p)
                    _atomic_write(p, data)
                else:
                    _atomic_write(p, "\n".join(lines).encode("utf-8"))
                self.status.config(text=self.strings.get("merged_saved", "Merged saved to {p}").format(p=p)); self.merged_dirty=False; return True
            except Exception as e:
                logger.exception("save_merged failed: %s", p); self.status.config(text=self.strings.get("save_failed", "Save failed: {e}").format(e=e))
    def _sync_peer_scroll(self, src_txt, dst_txt, src_map, dst_map, first, last, dst_scroll):
        synced = False
        try:
            top_row = int(src_txt.index("@0,0").split(".")[0]) - 1
            if 0 <= top_row < len(src_map) and src_map[top_row] is not None:
                target_idx = src_map[top_row]
                dst_row = next((i for i, v in enumerate(dst_map) if v == target_idx), None)
                if dst_row is not None:
                    dst_txt.yview(f"{dst_row + 1}.0")
                    dst_scroll.set(*dst_txt.yview())
                    synced = True
        except Exception:
            synced = False
        if not synced:
            dst_txt.yview_moveto(first)
            dst_scroll.set(first, last)
    def _left_yscroll(self, first, last):
        self.left_scroll.set(first,last)
        for g in [getattr(self, "left_gutter", None), getattr(self, "right_gutter", None)]:
            try:
                if g is not None: g.yview_moveto(first)
            except Exception: pass
        if not self._syncing_scroll:
            self._syncing_scroll=True
            try:
                self._sync_peer_scroll(
                    self.left_text, self.right_text,
                    getattr(self, "_left_display_map", []), getattr(self, "_right_display_map", []),
                    first, last, self.right_scroll
                )
            finally: self._syncing_scroll=False
    def _right_yscroll(self, first, last):
        self.right_scroll.set(first,last)
        for g in [getattr(self, "left_gutter", None), getattr(self, "right_gutter", None)]:
            try:
                if g is not None: g.yview_moveto(first)
            except Exception: pass
        if not self._syncing_scroll:
            self._syncing_scroll=True
            try:
                self._sync_peer_scroll(
                    self.right_text, self.left_text,
                    getattr(self, "_right_display_map", []), getattr(self, "_left_display_map", []),
                    first, last, self.left_scroll
                )
            finally: self._syncing_scroll=False
    def _on_left_scroll(self, *args):
        self.left_text.yview(*args)
        try:
            if getattr(self, "left_gutter", None) is not None: self.left_gutter.yview(*args)
        except Exception: pass
        if not self._syncing_scroll:
            self._syncing_scroll=True
            try: self.right_text.yview(*args)
            finally: self._syncing_scroll=False
    def _on_right_scroll(self, *args):
        self.right_text.yview(*args)
        try:
            if getattr(self, "right_gutter", None) is not None: self.right_gutter.yview(*args)
        except Exception: pass
        if not self._syncing_scroll:
            self._syncing_scroll=True
            try: self.left_text.yview(*args)
            finally: self._syncing_scroll=False
    def apply_theme(self, target=None):
        t = self.theme
        root_w = target if target is not None else self.root
        try: root_w.configure(bg=t["bg"])
        except Exception: pass
        card_ids = {id(c) for c, *_ in getattr(self, "cards", [])}
        open_ids = {id(ob) for *_, ob, _icon in getattr(self, "cards", [])} if getattr(self, "cards", []) else set()
        nav_ids = {id(b) for b in getattr(self, "home_nav_btns", {}).values()}
        lang_ids = {id(b) for b in getattr(self, "lang_btns", {}).values()}
        gutter_ids = {id(g) for g in (getattr(self, "left_gutter", None), getattr(self, "right_gutter", None)) if g is not None}
        def walk(w):
            try:
                cls = w.winfo_class()
                kids = w.winfo_children()
            except Exception:
                return
            try:
                if cls in ("Frame", "Toplevel"):
                    if id(w) in card_ids:
                        w.configure(bg=t["panel"], highlightbackground=t["border"])
                    else:
                        w.configure(bg=t["bg"])
                elif cls == "Label":
                    # Labels inside a card sit on the card; every other label sits on the window bg.
                    try: parent = w.nametowidget(w.winfo_parent())
                    except Exception: parent = None
                    w.configure(bg=t["panel"] if (parent is not None and id(parent) in card_ids) else t["bg"], fg=t["text"])
                elif cls == "Checkbutton":
                    w.configure(bg=t["bg"], fg=t["text"], activebackground=t["bg"], activeforeground=t["text"], selectcolor=t["panel"])
                elif cls == "Button":
                    if id(w) in open_ids:
                        w.configure(bg="#D9732B", fg="white", activebackground="#C25E1F")
                    elif id(w) in nav_ids or id(w) in lang_ids:
                        w.configure(bg=t["panel"], fg=t["text"], activebackground=t["border"])
                    else:
                        w.configure(bg=t["button"], fg=t["button_text"], activebackground=t["accent2"])
                elif cls == "Entry":
                    w.configure(
                        bg=t["panel"], fg=t["text"],
                        readonlybackground=t["gutter_bg"],
                        disabledbackground=t["gutter_bg"], disabledforeground=t["gutter_fg"],
                        insertbackground=t["text"],
                        selectbackground=t["accent"], selectforeground="white",
                    )
                elif cls == "Menubutton":
                    w.configure(bg=t["panel"], fg=t["text"], activebackground=t["border"], activeforeground=t["text"], highlightbackground=t["border"])
                elif cls == "Canvas":
                    w.configure(bg=t["bg"], highlightbackground=t["bg"])
                elif cls == "Text":
                    if id(w) in gutter_ids:
                        w.configure(bg=t["gutter_bg"], fg=t["gutter_fg"], insertbackground=t["gutter_fg"], selectbackground=t["accent"], selectforeground="white")
                    else:
                        w.configure(bg=t["panel"], fg=t["text"], insertbackground=t["text"], selectbackground=t["accent"], selectforeground="white")
                elif cls == "Listbox":
                    w.configure(bg=t["panel"], fg=t["text"], selectbackground=t["accent"], selectforeground="white")
                elif cls == "Scrollbar":
                    w.configure(bg=t["panel"], troughcolor=t["bg"], activebackground=t["accent"])
                elif cls == "Panedwindow":
                    w.configure(bg=t["border"])
            except Exception:
                pass
            for ch in kids: walk(ch)
        walk(root_w)
        if target is None:
            try:
                style = ttk.Style(self.root)
                style.configure("Treeview", background=t["panel"], fieldbackground=t["panel"], foreground=t["text"])
                style.configure("Treeview.Heading", background=t["bg"], foreground=t["text"])
                style.map("Treeview", background=[("selected", t["accent"])], foreground=[("selected", "white")])
            except Exception:
                pass
            try:
                if getattr(self, "_folder_cmp_win", None) is not None and self._folder_cmp_win.winfo_exists():
                    self._fill_folder_tree()
            except Exception:
                pass
            self._refresh_logos()
            self._update_lang_buttons()
            self._update_nav_buttons()
    def toggle_theme(self):
        self.dark_mode = not self.dark_mode; self.theme = DARK if self.dark_mode else LIGHT
        try: self.home_theme_btn.config(text=self.strings["light"] if self.dark_mode else self.strings["dark"])
        except Exception: pass
        self.apply_theme()
        try: self.render_diff()
        except Exception: pass
    def apply_language(self):
        s=self.strings; self.tagline_label.config(text=s["tagline"])
        self.btn_left.config(text=s["open_left"]); self.btn_right.config(text=s["open_right"])
        self.btn_swap.config(text=s["swap"]); self.btn_export.config(text=s["export"])
        try: self.btn_home.config(text=s.get("home", "⌂ Home")); self.tool_label.config(text=f"  •  {self._tool_title()}")
        except Exception: pass
        try:
            self.lang_menu.entryconfig(self._langmenu_translate_idx, label=s.get("translate_menu", "✏️ Translate... (new language)"))
            self.lang_menu.entryconfig(self._langmenu_rtl_auto_idx, label=s.get("rtl_auto", "Auto RTL - flip layout for Hebrew / Arabic"))
            self.lang_menu.entryconfig(self._langmenu_rtl_manual_idx, label=s.get("rtl_manual", "RTL layout - force right-to-left (manual)"))
        except Exception: pass
        try: self.cb_ignore_ws.config(text=s.get("ignore_ws", "Ignore whitespace")); self.cb_ignore_case.config(text=s.get("ignore_case", "Ignore case")); self.btn_find.config(text=s.get("find", "Find")); self.btn_wrap.config(text=s.get("wrap_on", "Wrap: On") if getattr(self, "_wrap_on", False) else s.get("wrap_off", "Wrap: Off"))
        except Exception: pass
        try: self.btn_reset.config(text=s.get("reset_view", "↺ Reset"))
        except Exception: pass
        self.btn_copy_left.config(text=s["copy_left"]); self.btn_copy_right.config(text=s["copy_right"])
        try: self.btn_next_diff.config(text=s.get("next_diff", "▼ Next Diff")); self.btn_prev_diff.config(text=s.get("prev_diff", "▲ Prev Diff")); self.btn_copy_block.config(text=s.get("copy_block", "Copy Block →")); self.btn_copy_block_rev.config(text=s.get("copy_block_rev", "← Copy Block")); self.btn_undo.config(text=s.get("undo", "↩ Undo")); self.btn_save_left.config(text=s.get("save_left", "Save Left")); self.btn_save_right.config(text=s.get("save_right", "Save Right"))
        except Exception: pass
        try: self.merge_label.config(text=s.get("merge_frame_label", "3-way Merge: Base / Left / Right"))
        except Exception: pass
        try: self.btn_open_base.config(text=s.get("merge_open_base", "Open Base..."))
        except Exception: pass
        try: self.btn_auto_merge.config(text=s.get("merge_auto", "Auto Merge →"))
        except Exception: pass
        try: self.btn_save_merged.config(text=s.get("merge_save", "Save Merged..."))
        except Exception: pass
        self.left_label.config(text=s["left"]); self.right_label.config(text=s["right"]); self.footer_label.config(text=s["footer"])
        try: self.home_theme_btn.config(text=s["light"] if self.dark_mode else s["dark"])
        except Exception: pass
        is_rtl=self._effective_rtl()
        try: self.status.config(anchor="e" if is_rtl else "w")
        except Exception: pass
        self.status.config(text=s["ready"])
        # --- Home (this is what the user actually sees) ---
        # Caption under the logo stays fixed English, never translated.
        try: self.home_tagline_label.config(text="See Every Line\n100% Free\n100% Offline")
        except Exception: pass
        for key, btn in getattr(self, "home_nav_btns", {}).items():
            try: btn.config(text=s[key])
            except Exception: pass
        try: self.home_lang_menu_btn.config(text=f"🌐 {s.get('language', 'Language')}: {self.lang.upper()}")
        except Exception: pass
        try: self.home_lang_label.config(text=s.get("language", "Language"))
        except Exception: pass
        try: self.home_recent_label.config(text=s.get("home_recent", ""))
        except Exception: pass
        try: self.home_reset_btn.config(text=s.get("reset_list", "↺ Reset List"))
        except Exception: pass
        try: self.home_title_label.config(text=s.get("home_title", ""))
        except Exception: pass
        try:
            cur = self.home_search_var.get()
            if cur.strip().lower() in ("", "search kavline...") or cur == getattr(self, "_search_placeholder", ""):
                self.home_search_entry.delete(0, "end"); self.home_search_entry.insert(0, s.get("home_search", ""))
            self._search_placeholder = s.get("home_search", "")
        except Exception: pass
        try: self.home_subtitle_label.config(text=s.get("home_subtitle", ""))
        except Exception: pass
        try:
            self.stat_sessions.config(text=f"{s['stat_sessions']}\n{len(self.recent)}")
            self.stat_files.config(text=f"{s['stat_files']}\n{len(self.recent)}")
        except Exception: pass
        try: self.home_what_label.config(text=s.get("home_what", ""))
        except Exception: pass
        for lbl, key in zip(getattr(self, "section_labels", []), ["sec_compare","sec_merge","sec_inspect"]):
            try: lbl.config(text=s[key])
            except Exception: pass
        titles = s.get("card_titles", []); descs = s.get("card_descs", [])
        for i, (card, _t, _d, tl, dl, ob, icon) in enumerate(getattr(self, "cards", [])):
            try:
                if i < len(titles): tl.config(text=f"{icon}  {titles[i]}")
                if i < len(descs): dl.config(text=descs[i])
                ob.config(text=s.get("open", "Open →"))
            except Exception: pass
        # Refresh stored titles/descs used by search filter
        try:
            for i, item in enumerate(self.cards):
                if i < len(titles) and i < len(descs):
                    self.cards[i] = (item[0], titles[i], descs[i], item[3], item[4], item[5], item[6])
        except Exception: pass
        try: self.refresh_home()
        except Exception: pass
        try: self.update_status_pill()
        except Exception: pass
        try: self._build_menu()
        except Exception: pass
    def _load_strings_for(self, code):
        raw = load_locale(code)
        if self._effective_rtl_for(code):
            return {k: (_bidi_wrap(v) if isinstance(v, str) else [_bidi_wrap(x) for x in v] if isinstance(v, list) else v) for k, v in raw.items()}
        return raw
    def set_language(self, code):
        """Single place that changes the language. Called by the sidebar buttons."""
        if code not in ("en", "he", "de", "fr", "ar", "es", "pt", "it", "ru"):
            code = "en"
        self.lang = code
        try: self.home_lang_var.set(code)
        except Exception: pass
        try: self.lang_var.set(code)
        except Exception: pass
        self.strings = self._load_strings_for(code)
        try:
            self.apply_language()
        except Exception as e:
            # Never fail silently: show the error ON THE HOME SCREEN, where the user looks.
            try: self.home_lang_status.config(text=f"Language error: {e}")
            except Exception: pass
            try: self.status.config(text=f"Language error: {e}")
            except Exception: pass
        else:
            try: self.home_lang_status.config(text="\u2713 " + {"en": "English", "he": "\u05e2\u05d1\u05e8\u05d9\u05ea", "de": "Deutsch", "fr": "Fran\u00e7ais", "ar": "\u0627\u0644\u0639\u0631\u0628\u064a\u0629", "es": "Espa\u00f1ol", "pt": "Portugu\u00eas", "it": "Italiano", "ru": "\u0420\u0443\u0441\u0441\u043a\u0438\u0439"}[code])
            except Exception: pass
        try: self.refresh_home()
        except Exception: pass
        try: self.apply_theme()  # re-theme: translated text must keep theme colours
        except Exception: pass
        try: self._apply_direction()
        except Exception: pass
    def _effective_rtl_for(self, code):
        """RTL on = auto (Hebrew/Arabic) unless the user turned auto off in the menu."""
        try:
            if getattr(self, "rtl_auto_var", None) is not None and not self.rtl_auto_var.get():
                return bool(self.rtl_manual_var.get())
        except Exception: pass
        return code in ("he", "ar")
    def _effective_rtl(self):
        return self._effective_rtl_for(getattr(self, "lang", "en"))
    def _open_translate_window(self):
        """Create a NEW translation: the source language on the left
        (English by default, changeable), empty lines on the right for
        the translator. Save exports a JSON file the developer can add
        to the app. Built-in languages are never edited here."""
        try:
            win = tk.Toplevel(self.root)
            win.title(f"{self.strings.get('translate_title', 'Translate Kavline')} - {self.strings.get('translate_new', 'New language')}")
            win.geometry("800x600")
            top = tk.Frame(win); top.pack(fill="x", padx=10, pady=8)
            is_rtl = self._effective_rtl()
            # RTL: rows flow right-to-left - the first widget of a row
            # sits at the RIGHT edge, the next one to its left. LTR keeps
            # the old order (first widget at the left edge).
            side = "right" if is_rtl else "left"
            gap = (0, 6) if is_rtl else (6, 0)        # label -> its control
            pair_gap = (14, 6) if is_rtl else (6, 14)  # code pair -> name pair
            tk.Label(top, text=self.strings.get("translate_help", "Type your translation in the right column. Save creates a file the developer can add to the app."), font=("Segoe UI", 9), wraplength=760, justify="right" if is_rtl else "left").pack(anchor="e" if is_rtl else "w")
            # --- source language selector (English by default) ---
            self._translate_source_names = {"en": "English", "he": "עברית", "de": "Deutsch", "fr": "Français", "ar": "العربية", "es": "Español", "pt": "Português", "it": "Italiano", "ru": "Русский"}
            src_row = tk.Frame(top); src_row.pack(fill="x", pady=(6, 2))
            tk.Label(src_row, text=self.strings.get("translate_source", "Source language:"), font=("Segoe UI", 9, "bold")).pack(side=side)
            self._translate_source_var = tk.StringVar(win); self._translate_source_var.set("English")
            tk.OptionMenu(src_row, self._translate_source_var, *self._translate_source_names.values(), command=self._on_translate_source_change).pack(side=side, padx=gap)
            # --- target language: code + name (the file is saved for it) ---
            tgt_row = tk.Frame(top); tgt_row.pack(fill="x", pady=2)
            tk.Label(tgt_row, text=self.strings.get("translate_target_code", "New language code (e.g. ja):"), font=("Segoe UI", 9)).pack(side=side)
            self._translate_code_entry = tk.Entry(tgt_row, width=8); self._translate_code_entry.pack(side=side, padx=pair_gap)
            self._translate_code_entry.bind("<KeyRelease>", lambda e: self._update_translate_target_direction())
            tk.Label(tgt_row, text=self.strings.get("translate_target_name", "New language name (e.g. 日本語):"), font=("Segoe UI", 9)).pack(side=side)
            self._translate_name_entry = tk.Entry(tgt_row, width=26); self._translate_name_entry.pack(side=side, padx=gap)
            en_row = tk.Frame(top); en_row.pack(fill="x", pady=2)
            tk.Label(en_row, text=self.strings.get("translate_target_name_en", "Name in English (optional):"), font=("Segoe UI", 9)).pack(side=side)
            self._translate_name_en_entry = tk.Entry(en_row, width=40); self._translate_name_en_entry.pack(side=side, padx=gap)
            # --- scrollable two-column grid ---
            cv = tk.Canvas(win); sb = tk.Scrollbar(win, orient="vertical", command=cv.yview); cv.configure(yscrollcommand=sb.set)
            # packed at the end, after the bottom area - the expanding
            # canvas must not be packed first, or it squeezes the
            # buttons into the leftover corner (top right).
            inner = tk.Frame(cv); cv.create_window((0, 0), window=inner, anchor="nw")
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
            tk.Label(inner, text="", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=4, pady=2)
            self._translate_source_header = tk.Label(inner, text="English", font=("Segoe UI", 9, "bold")); self._translate_source_header.grid(row=0, column=1, sticky="w", padx=4, pady=2)
            tk.Label(inner, text=self.strings.get("translate_target_col", "Your translation"), font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", padx=4, pady=2)
            self._translate_source_code = "en"
            self._translate_source_entries = {}
            self._translate_target_entries = {}
            self._build_translate_rows(inner)
            inner.grid_columnconfigure(1, weight=1); inner.grid_columnconfigure(2, weight=1)
            # --- buttons + how-to + status ---
            # The secondary buttons get a real button look (warm gray,
            # raised) - flat + default background made them look like
            # plain text next to the orange Save button.
            btns = tk.Frame(win)
            tk.Button(btns, text=self.strings.get("translate_save", "Save translation"), bg="#D9732B", fg="white", activebackground="#C25E1F", relief="flat", padx=12, pady=6, command=lambda: self._save_translate_export(win)).pack(side=side)
            for _txt, _cmd in ((self.strings.get("translate_export_txt", "Export as text file"), lambda: self._export_translate_text()),
                               (self.strings.get("translate_load_txt", "Load text file"), lambda: self._load_translate_text()),
                               (self.strings.get("translate_close", "Close"), win.destroy)):
                tk.Button(btns, text=_txt, bg="#EDE6DE", fg="#3A322B", activebackground="#E2D8CC", relief="raised", bd=1, padx=12, pady=6, command=_cmd).pack(side=side, padx=8)
            howto = tk.Label(win, text=self.strings.get("translate_howto", "In the app: type your translation in the right column and press Save.\nOutside the app: press Export as text file, translate it in any text editor, then press Load text file and Save."), font=("Segoe UI", 9), fg="#5A524A", wraplength=760, justify="right" if is_rtl else "left", anchor="e" if is_rtl else "w")
            self._translate_status = tk.Label(win, text="", font=("Segoe UI", 9), wraplength=760, justify="right" if is_rtl else "left", anchor="e" if is_rtl else "w")
            # Pack bottom-up: status at the very bottom, how-to above it,
            # buttons above the how-to. Only then the scrollbar + canvas,
            # which fill whatever is left - otherwise the canvas eats the
            # whole window and the buttons end up in a corner.
            self._translate_status.pack(side="bottom", fill="x", padx=10, pady=(0, 8))
            howto.pack(side="bottom", fill="x", padx=10, pady=(0, 4))
            btns.pack(side="bottom", fill="x", padx=10, pady=(8, 0))
            sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
            self.apply_theme(win)
        except Exception as e:
            try: self.home_lang_status.config(text=f"Translate error: {e}")
            except Exception: pass
    def _translate_display_text(self, raw, code):
        txt = _strip_bidi(str(raw))
        # RTL source: an RLM first makes the paragraph RTL, so a trailing
        # '?' stays at the LEFT end - same trick the old editor used.
        if code in ("he", "ar") and _HEB_AR.search(txt):
            txt = "\u200f" + txt
        return txt
    def _build_translate_rows(self, inner):
        # One row per key: key label | read-only source | EMPTY target entry.
        # Lists expand to one row per item (key[idx]) so indices stay aligned.
        src = load_locale(self._translate_source_code)
        rtl = self._translate_source_code in ("he", "ar")
        row = 1
        for key in sorted(src.keys()):
            if key in ("home_tagline", "stat_offline", "translate_reset"): continue  # not shown / no longer used
            val = src[key]
            if isinstance(val, list):
                for idx, item in enumerate(val):
                    tk.Label(inner, text=f"{key}[{idx}]", font=("Segoe UI", 8)).grid(row=row, column=0, sticky="w", padx=4, pady=1)
                    se = tk.Entry(inner, width=40, font=("Segoe UI", 9), justify="right" if rtl else "left")
                    se.insert(0, self._translate_display_text(item, self._translate_source_code)); se.config(state="readonly")
                    se.grid(row=row, column=1, sticky="ew", padx=4, pady=1)
                    te = tk.Entry(inner, width=40, font=("Segoe UI", 9), justify="left"); te.grid(row=row, column=2, sticky="ew", padx=4, pady=1)
                    self._translate_source_entries[(key, idx)] = se
                    self._translate_target_entries[(key, idx)] = te
                    row += 1
            elif isinstance(val, str):
                tk.Label(inner, text=key, font=("Segoe UI", 8)).grid(row=row, column=0, sticky="w", padx=4, pady=1)
                se = tk.Entry(inner, width=40, font=("Segoe UI", 9), justify="right" if rtl else "left")
                se.insert(0, self._translate_display_text(val, self._translate_source_code)); se.config(state="readonly")
                se.grid(row=row, column=1, sticky="ew", padx=4, pady=1)
                te = tk.Entry(inner, width=40, font=("Segoe UI", 9), justify="left"); te.grid(row=row, column=2, sticky="ew", padx=4, pady=1)
                self._translate_source_entries[(key, None)] = se
                self._translate_target_entries[(key, None)] = te
                row += 1
    def _on_translate_source_change(self, name):
        # OptionMenu callback: the source language changed - refresh the
        # read-only source column. Target entries keep what the translator typed.
        code = None
        for c, n in getattr(self, "_translate_source_names", {}).items():
            if n == name: code = c; break
        if code is None: return
        self._translate_source_code = code
        try: self._translate_source_header.config(text=name)
        except Exception: pass
        src = load_locale(code)
        rtl = code in ("he", "ar")
        for (key, idx), e in self._translate_source_entries.items():
            val = src.get(key, "")
            if isinstance(val, list): val = val[idx] if idx is not None and idx < len(val) else ""
            try:
                e.config(state="normal"); e.delete(0, "end"); e.insert(0, self._translate_display_text(val, code)); e.config(state="readonly", justify="right" if rtl else "left")
            except Exception: continue
    def _update_translate_target_direction(self):
        # The translator typed a target language code - if it is an RTL
        # language, right-align the empty target entries so typing flows RTL.
        try: code = self._translate_code_entry.get().strip().lower()
        except Exception: return
        rtl = code in ("he", "ar", "fa", "ur", "ps", "sd", "yi", "ckb", "arc", "dv", "ks", "ug")
        for e in self._translate_target_entries.values():
            try: e.config(justify="right" if rtl else "left")
            except Exception: continue
    def _save_translate_export(self, win):
        code = self._translate_code_entry.get().strip().lower()
        name = self._translate_name_entry.get().strip()
        name_en = self._translate_name_en_entry.get().strip()
        if not code or not name:
            self._translate_status.config(text=self.strings.get("translate_code_missing", "Enter a language code and a language name first."))
            return
        # Collect: scalars only if translated; lists keep their FULL length
        # ("" for untranslated items) so indices still match the source.
        grouped = {}
        for (key, idx), e in self._translate_target_entries.items():
            grouped.setdefault(key, []).append((idx, _strip_bidi(e.get()).strip()))
        out = {}; total = 0; done = 0
        for key, items in grouped.items():
            items.sort(key=lambda t: t[0] if t[0] is not None else -1)
            if items[0][0] is None:  # scalar
                total += 1
                if items[0][1]: out[key] = items[0][1]; done += 1
            else:  # list
                vals = [v for _, v in items]
                total += len(vals); done += sum(1 for v in vals if v)
                if any(vals): out[key] = vals
        data = {"code": code, "name": name, "strings": out}
        if name_en: data["name_en"] = name_en
        data["_note"] = (f"For the developer: add this language to kavline.py - LOCALES['{code}'] = strings, "
                         f"and add '{code}' to the language menu with name '{name}'. "
                         "Missing keys fall back to English.")
        path = filedialog.asksaveasfilename(title=self.strings.get("translate_save_title", "Save translation file"), defaultextension=".json", initialfile=f"kavline_{code}.json", filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not path: return
        try:
            _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))
        except Exception as e:
            self._translate_status.config(text=self.strings.get("translate_save_failed", "Save failed: {e}").format(e=e))
            return
        self._translate_status.config(text=self.strings.get("translate_saved", "Saved {n} of {total} keys to {file}. Empty keys were skipped - they will show English until translated.").format(n=done, total=total, file=os.path.basename(path)))
    def _escape_translate_text(self, s):
        # One line per key in the text file: real newlines become a
        # literal \n so a value never spills onto the next line.
        return _strip_bidi(str(s)).replace("\\", "\\\\").replace("\n", "\\n")
    def _unescape_translate_text(self, s):
        # Reverse of the above: \\ -> \, \n -> newline. A trailing
        # backslash with nothing after it stays a backslash.
        out = []; i = 0
        while i < len(s):
            if s[i] == "\\" and i + 1 < len(s):
                nxt = s[i + 1]
                if nxt == "n": out.append("\n"); i += 2; continue
                if nxt == "\\": out.append("\\"); i += 2; continue
            out.append(s[i]); i += 1
        return "".join(out)
    def _export_translate_text(self):
        # Export the source column as a plain text file - one
        # "key = text" line per key - so the translation can be done
        # in any text editor, outside the app. Load it back with
        # _load_translate_text and save as JSON as usual.
        code = self._translate_code_entry.get().strip().lower() or "new"
        name = self._translate_name_entry.get().strip()
        src = load_locale(self._translate_source_code)
        src_name = self._translate_source_names.get(self._translate_source_code, self._translate_source_code)
        lines = ["# Kavline translation file",
                 f"# Source language: {src_name}",
                 f"# Target language: {name} ({code})" if name else f"# Target language: {code}",
                 "#",
                 "# How to translate:",
                 '# - Translate the text AFTER the " = " on each line.',
                 '# - Do NOT change the key BEFORE the " = ".',
                 '# - To leave a key untranslated, delete everything after " = ".',
                 '# - "\\n" means a line break - keep it where it is.',
                 "# - Lines starting with # are comments and are ignored.",
                 "#"]
        n = 0
        for key in sorted(src.keys()):
            if key in ("home_tagline", "stat_offline", "translate_reset"): continue  # not shown / no longer used
            val = src[key]
            if isinstance(val, list):
                for idx, item in enumerate(val):
                    lines.append(f"{key}[{idx}] = {self._escape_translate_text(item)}"); n += 1
            elif isinstance(val, str):
                lines.append(f"{key} = {self._escape_translate_text(val)}"); n += 1
        path = filedialog.asksaveasfilename(title=self.strings.get("translate_export_title", "Export translation as text file"), defaultextension=".txt", initialfile=f"kavline_{code}.txt", filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path: return
        try:
            _atomic_write(path, "\n".join(lines) + "\n")
        except Exception as e:
            self._translate_status.config(text=self.strings.get("translate_save_failed", "Save failed: {e}").format(e=e))
            return
        self._translate_status.config(text=self.strings.get("translate_exported", "Exported {n} keys to {file}. Translate the text after ' = ' in any text editor, then load the file back here.").format(n=n, file=os.path.basename(path)))
    def _load_translate_text(self):
        # Load a translated text file back into the target column:
        # each "key = value" line fills its entry, an empty value
        # clears it (untranslated). Then Save produces the JSON.
        path = filedialog.askopenfilename(title=self.strings.get("translate_load_title", "Load translation text file"), filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path: return
        try:
            with open(path, encoding="utf-8") as f:
                raw_lines = f.read().splitlines()
        except Exception as e:
            self._translate_status.config(text=self.strings.get("translate_load_failed", "Could not load text file: {e}").format(e=e))
            return
        loaded = 0; ignored = 0
        for line in raw_lines:
            s = line.strip()
            if not s or s.startswith("#"): continue
            if "=" not in line: ignored += 1; continue
            key_part, value = line.split("=", 1)
            key_part = key_part.strip(); value = value.strip()
            idx = None
            if key_part.endswith("]") and "[" in key_part:
                base, idx_str = key_part[:-1].rsplit("[", 1)
                if idx_str.isdigit(): key_part, idx = base, int(idx_str)
                else: ignored += 1; continue
            entry = self._translate_target_entries.get((key_part, idx))
            if entry is None: ignored += 1; continue
            try:
                entry.delete(0, "end")
                if value: entry.insert(0, self._unescape_translate_text(value)); loaded += 1
            except Exception: ignored += 1
        msg = self.strings.get("translate_loaded", "Loaded {n} translations from {file}.").format(n=loaded, file=os.path.basename(path))
        if ignored: msg += " " + self.strings.get("translate_load_ignored", "{m} lines were ignored.").format(m=ignored)
        self._translate_status.config(text=msg)
    def _on_rtl_option(self):
        # RTL settings changed in the language menu - re-apply current language.
        try: self.set_language(getattr(self, "lang", "en"))
        except Exception: pass
    def _show_lang_menu(self):
        try:
            b = self.home_lang_menu_btn
            self.lang_menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        except Exception: pass
    def _apply_direction(self):
        """Align the UI for RTL/LTR: label anchors, card flow, search justification."""
        rtl = self._effective_rtl()
        anchor = "e" if rtl else "w"
        side = "right" if rtl else "left"
        for lbl in [getattr(self, "home_title_label", None), getattr(self, "home_subtitle_label", None),
                    getattr(self, "home_what_label", None), getattr(self, "home_recent_label", None),
                    getattr(self, "tagline_label", None), getattr(self, "tool_label", None),
                    getattr(self, "left_label", None), getattr(self, "right_label", None),
                    getattr(self, "footer_label", None)] + list(getattr(self, "section_labels", [])):
            try:
                if lbl is None: continue
                lbl.configure(anchor=anchor)
                lbl.pack_configure(anchor=anchor)
            except Exception: pass
        for card, _t, _d, tl, dl, _ob, _icon in getattr(self, "cards", []):
            try:
                tl.configure(anchor=anchor); tl.pack_configure(anchor=anchor)
                dl.configure(anchor=anchor, justify="right" if rtl else "left"); dl.pack_configure(anchor=anchor)
            except Exception: pass
        for btn in getattr(self, "home_nav_btns", {}).values():
            try: btn.configure(anchor=anchor)
            except Exception: pass
        # The language caption at the bottom stays at the LEFT edge in every
        # language - it is a status line, not part of the RTL-flipped content.
        try:
            _ls = getattr(self, "home_lang_status", None)
            if _ls is not None:
                _ls.configure(anchor="w")
                _ls.pack_configure(anchor="w")
        except Exception: pass
        try: self.home_search_entry.configure(justify="right" if rtl else "left")
        except Exception: pass
        try: self.status.configure(anchor="e" if rtl else "w")
        except Exception: pass
    def _update_lang_buttons(self):
        # The language button shows the current language; the menu holds the list.
        try:
            self.home_lang_menu_btn.config(text=f"🌐 {self.strings.get('language', 'Language')}: {self.lang.upper()}")
        except Exception: pass
    def change_lang_home(self):
        try: self.set_language(self.home_lang_var.get())
        except Exception: pass
    def change_lang(self):
        # Kept for backwards-compat: syncs from the Home selector.
        try: self.set_language(self.lang_var.get())
        except Exception: pass
    def _filetypes_for_tool(self):
        m={"Text": FILETYPES, "Folders": FILETYPES, "Merge": FILETYPES, "Images": [("Images","*.png *.jpg *.jpeg *.gif *.bmp *.webp"),("All files","*.*")], "Hex": [("Binary","*.exe *.dll *.bin *.dat *.obj"),("All files","*.*")], "Tables": [("Tables","*.xlsx *.csv *.tsv"),("All files","*.*")], "Media": [("MP3","*.mp3"),("All files","*.*")], "Registry": FILETYPES, "Version": FILETYPES, "Folder Merge": FILETYPES, "Folder Sync": FILETYPES, "Text Edit": FILETYPES}
        return m.get(getattr(self,"current_tool","Text"), FILETYPES)
    def open_left(self):
        if not self._confirm_discard_pane("left", self.strings.get("edit_open_dirty_ask", "Save changes before opening another file?")): return
        p=filedialog.askopenfilename(title=self.strings.get("dlg_left", "Open Left File"), filetypes=self._filetypes_for_tool())
        if p: self.left_path=p; self.load_and_compare()
    def open_right(self):
        if not self._confirm_discard_pane("right", self.strings.get("edit_open_dirty_ask", "Save changes before opening another file?")): return
        p=filedialog.askopenfilename(title=self.strings.get("dlg_right", "Open Right File"), filetypes=self._filetypes_for_tool())
        if p: self.right_path=p; self.load_and_compare()
    def load_and_compare(self):
        lt=rt=0; trunc_l=trunc_r=False
        if self.left_path: self.left_lines,lt,trunc_l=load_text_lazy(self.left_path, lang=self.lang)
        if self.right_path: self.right_lines,rt,trunc_r=load_text_lazy(self.right_path, lang=self.lang)
        if self.left_path:
            self.left_encoding=detect_encoding(self.left_path); self.left_newline=detect_newline(self.left_path); self.left_ends_with_newline=_file_ends_with_newline(self.left_path, self.left_encoding)
        if self.right_path:
            self.right_encoding=detect_encoding(self.right_path); self.right_newline=detect_newline(self.right_path); self.right_ends_with_newline=_file_ends_with_newline(self.right_path, self.right_encoding)
        self.left_truncated=trunc_l; self.right_truncated=trunc_r; self._panes_are_file_content=True
        self.left_endings=_line_endings_for(self.left_path, getattr(self, "left_encoding", "utf-8")) if self.left_path else None
        self.right_endings=_line_endings_for(self.right_path, getattr(self, "right_encoding", "utf-8")) if self.right_path else None
        if self.left_path and self.right_path:
            lv=detect_viewer(self.left_path, lang=self.lang); rv=detect_viewer(self.right_path, lang=self.lang)
            msg=self.strings.get("cmp_status", "Left: {l} [{lv}] ({lt} lines) | Right: {r} [{rv}] ({rt} lines)").format(l=os.path.basename(self.left_path), lv=lv, lt=lt, r=os.path.basename(self.right_path), rv=rv, rt=rt)
            if lv!=rv: msg+=self.strings.get("cmp_diff_types", "  |  ⚠ Different types: {lv} vs {rv} - comparison is by extracted text/metadata").format(lv=lv, rv=rv)
            if trunc_l or trunc_r: msg+=self.strings.get("cmp_large", " | Large file: showing first 20,000 lines")
            self.status.config(text=msg); self.add_recent()
        self.image_compare_summary = None
        if self.left_path and self.right_path and os.path.splitext(self.left_path)[1].lower() in IMAGE_EXTS and os.path.splitext(self.right_path)[1].lower() in IMAGE_EXTS:
            # A skipped/failed pixel compare used to be silent: surface it in
            # status/metadata without polluting left_lines or right_lines.
            if PILImage is None:
                _line=self.strings.get("cmp_no_pillow", "[Pixel compare skipped: Pillow is not installed - pip install Pillow]")
            else:
                try:
                    from PIL import ImageChops
                    _a=PILImage.open(self.left_path).convert("RGB"); _b=PILImage.open(self.right_path).convert("RGB")
                    _w, _h=min(_a.size[0], _b.size[0]), min(_a.size[1], _b.size[1])
                    _diff_img=ImageChops.difference(_a.resize((_w, _h)), _b.resize((_w, _h))).convert("L")
                    _hist=_diff_img.histogram()
                    _tol=10
                    _diff=sum(_hist[_tol+1:])
                    _pct=100.0*_diff/max(1, _w*_h)
                    _line=f"[Pixel compare on {_w}x{_h}: {_diff} of {_w*_h} pixels differ by more than {_tol} ({_pct:.1f}%)]"
                except Exception as e:
                    logger.exception("pixel compare failed")
                    _line=self.strings.get("cmp_pixel_failed", "[Pixel compare failed: {e}]").format(e=e)
            self.image_compare_summary = _line
            cur_msg = self.status.cget("text") if hasattr(self, "status") else ""
            self.status.config(text=(f"{cur_msg} | {_line}" if cur_msg else _line))
        self.render_diff()
        # Fresh from disk - the panes match the files again.
        self.left_dirty=False; self.right_dirty=False
    def toggle_ignore_whitespace_eol(self, value=None):
        if value is None:
            self.ignore_whitespace_eol = not getattr(self, "ignore_whitespace_eol", False)
        else:
            self.ignore_whitespace_eol = bool(value)
        state_lbl = self.strings.get("ignore_ws_on", "ON") if self.ignore_whitespace_eol else self.strings.get("ignore_ws_off", "OFF")
        try:
            self.status.config(
                text=self.strings.get("ignore_ws_status", "Ignore whitespace/EOL: {state}").format(state=state_lbl)
            )
        except Exception:
            pass
        if getattr(self, "left_lines", None) is not None and getattr(self, "right_lines", None) is not None:
            try:
                self.render_diff()
            except Exception:
                pass

    def _normalize_lines_for_diff(self, lines):
        if not getattr(self, "ignore_whitespace_eol", False) or not lines:
            return lines
        return [" ".join(ln.replace("\r", "").split()) for ln in lines]

    def render_diff(self):
        for txt in [self.left_text,self.right_text]:
            try: txt.config(state="normal")
            except Exception: pass
            txt.delete("1.0","end")
        if not self.left_lines and not self.right_lines:
            for txt in [self.left_text,self.right_text]:
                try: txt.config(state="disabled")
                except Exception: pass
            return
        t=self.theme
        for txt in [self.left_text,self.right_text]:
            txt.tag_config("add", background=t["add"], foreground=t["add_text"]); txt.tag_config("del", background=t["del"], foreground=t["del_text"]); txt.tag_config("mod", background=t["mod"], foreground=t["mod_text"])
        left_cmp=self.left_lines; right_cmp=self.right_lines
        if getattr(self, "ignore_ws_var", None) is not None and self.ignore_ws_var.get():
            left_cmp=[re.sub(r"\s+", " ", l).strip() for l in left_cmp]; right_cmp=[re.sub(r"\s+", " ", l).strip() for l in right_cmp]
        if getattr(self, "ignore_case_var", None) is not None and self.ignore_case_var.get():
            left_cmp=[l.lower() for l in left_cmp]; right_cmp=[l.lower() for l in right_cmp]
        left_parts=[]; right_parts=[]; left_tags=[]; right_tags=[]; l_pos=0; r_pos=0
        left_map=[]; right_map=[]; diff_blocks=[]; disp=0
        for tag,i1,i2,j1,j2 in _diff_opcodes(left_cmp, right_cmp):
            if tag=="equal":
                for k in range(i2-i1):
                    ll=self.left_lines[i1+k]+"\n"; rr=self.right_lines[j1+k]+"\n"; left_parts.append(ll); right_parts.append(rr); l_pos+=len(ll); r_pos+=len(rr); left_map.append(i1+k); right_map.append(j1+k); disp+=1
            elif tag=="delete":
                start=disp
                for k in range(i1,i2):
                    ll=self.left_lines[k]+"\n"; s=l_pos; left_parts.append(ll); l_pos+=len(ll); left_tags.append((s,l_pos,"del")); right_parts.append("\n"); r_pos+=1; left_map.append(k); right_map.append(None); disp+=1
                diff_blocks.append((start, disp-1))
            elif tag=="insert":
                start=disp
                for k in range(j1,j2):
                    rr=self.right_lines[k]+"\n"; left_parts.append("\n"); l_pos+=1; s=r_pos; right_parts.append(rr); r_pos+=len(rr); right_tags.append((s,r_pos,"add")); left_map.append(None); right_map.append(k); disp+=1
                diff_blocks.append((start, disp-1))
            elif tag=="replace":
                start=disp
                max_n=max(i2-i1,j2-j1)
                for k in range(max_n):
                    # An existing EMPTY line is a real line: the old code used
                    # `if l:` here, so an empty line was rendered as a blank
                    # filler and Copy Block silently dropped it.
                    l_exists=i1+k<i2; r_exists=j1+k<j2
                    l=self.left_lines[i1+k] if l_exists else ""; r=self.right_lines[j1+k] if r_exists else ""; ll=l+"\n"; rr=r+"\n"
                    if l_exists: s=l_pos; left_parts.append(ll); l_pos+=len(ll); left_tags.append((s,l_pos,"mod")); left_map.append(i1+k)
                    else: left_parts.append("\n"); l_pos+=1; left_map.append(None)
                    if r_exists: s=r_pos; right_parts.append(rr); r_pos+=len(rr); right_tags.append((s,r_pos,"mod")); right_map.append(j1+k)
                    else: right_parts.append("\n"); r_pos+=1; right_map.append(None)
                    disp+=1
                diff_blocks.append((start, disp-1))
        self._left_display_map=left_map; self._right_display_map=right_map; self._diff_blocks=diff_blocks
        self.left_text.insert("1.0","".join(left_parts)); self.right_text.insert("1.0","".join(right_parts))
        for s,e,tag in left_tags: self.left_text.tag_add(tag, f"1.0+{s}c", f"1.0+{e}c")
        for s,e,tag in right_tags: self.right_text.tag_add(tag, f"1.0+{s}c", f"1.0+{e}c")
        for txt in [self.left_text,self.right_text]:
            try: txt.config(state="disabled")
            except Exception: pass
        self._update_gutters()
    def _update_gutters(self):
        for gutter, mp, txt in [(getattr(self, "left_gutter", None), getattr(self, "_left_display_map", []), getattr(self, "left_text", None)), (getattr(self, "right_gutter", None), getattr(self, "_right_display_map", []), getattr(self, "right_text", None))]:
            if gutter is None or txt is None: continue
            try:
                labels = [str(idx + 1) if idx is not None else "" for idx in mp]
                gutter.config(state="normal"); gutter.delete("1.0", "end")
                gutter.insert("1.0", "\n".join(labels)); gutter.config(state="disabled")
                gutter.yview_moveto(txt.yview()[0])
            except Exception: pass
    def _goto_diff(self, direction):
        blocks=getattr(self, "_diff_blocks", [])
        if not blocks: self.status.config(text=self.strings.get("no_diffs", "No differences")); return
        try: cur=int(self.left_text.index("insert").split(".")[0])
        except Exception: cur=1
        target=None
        if direction>0:
            for s, e in blocks:
                if s+1>cur: target=s+1; break
            if target is None: target=blocks[0][0]+1
        else:
            for s, e in reversed(blocks):
                if e+1<cur: target=s+1; break
            if target is None: target=blocks[-1][0]+1
        self.left_text.see(f"{target}.0"); self.right_text.see(f"{target}.0")
        try:
            self.left_text.mark_set("insert", f"{target}.0")
            self.right_text.mark_set("insert", f"{target}.0")
        except Exception: pass
    def goto_next_diff(self): self._goto_diff(1)
    def goto_prev_diff(self): self._goto_diff(-1)
    def copy_block(self, direction="lr"):
        """Copy the diff block at the cursor (or the nearest one) from one side
        to the other. Silent fallback to the first block was wrong: with the
        cursor on line 5 it copied the block of line 2 without saying so."""
        blocks=getattr(self, "_diff_blocks", [])
        if not blocks: self.status.config(text=self.strings.get("no_diffs", "No differences")); return
        # The cursor belongs to the pane the user copies FROM - the old code
        # always read the left pane, even for a Right -> Left copy.
        src_text=self.left_text if direction=="lr" else self.right_text
        try: cur=int(src_text.index("insert").split(".")[0])-1
        except Exception: cur=0
        if not getattr(self, "_panes_are_file_content", False):
            self.status.config(text=self.strings.get("copy_block_not_file", "This pane does not show files - nothing to copy here.")); return
        blk=None; nearest_note=""
        for s, e in blocks:
            if s<=cur<=e: blk=(s, e); break
        if blk is None:
            blk=min(blocks, key=lambda b: min(abs(cur-b[0]), abs(cur-b[1])))
            nearest_note=self.strings.get("copy_block_nearest", "Cursor was not on a diff - copied nearest block (lines {a}-{b})").format(a=blk[0]+1, b=blk[1]+1)
        s, e=blk
        if direction=="lr":
            smap=getattr(self, "_left_display_map", []); dmap=getattr(self, "_right_display_map", []); src_lines=self.left_lines
        else:
            smap=getattr(self, "_right_display_map", []); dmap=getattr(self, "_left_display_map", []); src_lines=self.right_lines
        s_idx=[smap[i] for i in range(s, e+1) if i < len(smap) and smap[i] is not None]
        d_idx=[dmap[i] for i in range(s, e+1) if i < len(dmap) and dmap[i] is not None]
        if not s_idx:
            key="copy_block_right_only" if direction=="lr" else "copy_block_left_only"
            default="This block exists only on the Right - nothing to copy from the Left" if direction=="lr" else "This block exists only on the Left - nothing to copy from the Right"
            self.status.config(text=self.strings.get(key, default)); return
        self._push_undo()
        dst_lines=self.right_lines if direction=="lr" else self.left_lines
        if d_idx: dst_lines[min(d_idx):max(d_idx)+1]=[src_lines[i] for i in s_idx]
        else:
            pos=0
            for i in range(s-1, -1, -1):
                if i < len(dmap) and dmap[i] is not None: pos=dmap[i]+1; break
            dst_lines[pos:pos]=[src_lines[i] for i in s_idx]
        self.render_diff()
        # Copy Block changes the in-memory lines, not the file - the close /
        # open prompt must offer to save it.
        if direction == "lr": self.right_dirty = True
        else: self.left_dirty = True
        done_key="copy_block_done" if direction=="lr" else "copy_block_done_rl"
        done_default="Block copied Left → Right (Undo available)" if direction=="lr" else "Block copied Right → Left (Undo available)"
        msg=self.strings.get(done_key, done_default)
        if nearest_note: msg=nearest_note+" - "+msg
        self.status.config(text=msg)
    def _save_lines(self, path, lines, encoding, newline, ends_with_newline, backup=True, endings=None):
        """Write in-memory lines back to disk. save_side inlines the same encode
        step so the undo entry is only pushed after encoding succeeds."""
        data=_encode_lines_keep_endings(lines, encoding, newline, ends_with_newline, endings)
        if backup and os.path.exists(path): backup_file(path)
        with open(path,'wb') as f: f.write(data)
    def _mark_pane_dirty(self, side):
        """<<Modified>> handler for the merged pane (the only editable pane -
        the compare panes are disabled after render). Re-arms the flag and
        records that the pane holds an unsaved edit."""
        txt = getattr(self, f"{side}_text", None)
        if txt is None: return
        try:
            if not txt.edit_modified(): return
        except Exception: return
        try: txt.edit_modified(False)
        except Exception: pass
        setattr(self, f"{side}_dirty", True)

    def _confirm_discard_pane(self, side, ask_msg):
        """Ask about unsaved edits in one pane. True = OK to discard the pane
        (saved, or the user chose Discard). False = Cancel, or the save was
        cancelled / failed - the caller must abort."""
        if not getattr(self, f"{side}_dirty", False): return True
        ans = self.ask_yes_no_cancel(self.strings.get("close_ask_title", "Unsaved changes"), ask_msg)
        if ans == "cancel": return False
        if ans == "save":
            ok = self.save_merged() if side == "merged" else self.save_side(side)
            if not ok: return False
        setattr(self, f"{side}_dirty", False)
        return True

    def save_side(self, side):
        path=getattr(self, f"{side}_path", "")
        if not path:
            self.status.config(text=self.strings.get(f"save_{side}_no_path", f"No {side} file to save")); return
        if not getattr(self, "_panes_are_file_content", False):
            self.status.config(text=self.strings.get("save_blocked_not_file", "This pane does not show a file - nothing to save here.")); return
        if getattr(self, f"{side}_truncated", False):
            self.status.config(text=self.strings.get("save_blocked_truncated", "File is truncated in preview - saving is blocked to avoid silently cutting it.")); return
        if os.path.splitext(path)[1].lower() in _NON_TEXT_EXTS:
            self.status.config(text=self.strings.get("save_blocked_not_text", "Cannot save this file type here - saving would destroy its formatting. Open it with its own app.")); return
        if _looks_binary(path):
            self.status.config(text=self.strings.get("save_blocked_binary", "This file looks binary (by its content) - saving here would corrupt it. Open it with its own app.")); return
        enc=getattr(self, f"{side}_encoding", "utf-8") or "utf-8"
        nl=getattr(self, f"{side}_newline", "\n") or "\n"
        endnl=getattr(self, f"{side}_ends_with_newline", False)
        lines=getattr(self, f"{side}_lines")
        # A misdetected encoding loads the file with U+FFFD replacements -
        # saving would write them to disk as permanent corruption. Block.
        if any('\ufffd' in ln for ln in lines or []):
            self.status.config(text=self.strings.get("save_blocked_replacement", "This text contains replacement characters (\ufffd) - the file was loaded with the wrong encoding. Saving would write the damaged characters to disk. Reload with the correct encoding, or delete the \ufffd characters first.")); return
        endings=getattr(self, f"{side}_endings", None)
        ask_msg=self.strings.get(f"save_{side}_ask", "Save the {side} side to {path}?\nA backup is created first.").format(side=side, path=path)
        if not (endings is not None and len(endings)==len(lines)) and _has_mixed_newlines(path, enc):
            ask_msg += "\n\n" + self.strings.get("save_mixed_nl", "Warning: this file mixes line-ending styles. Saving will unify every line to one style.")
        if not self.ask_yes_no(self.strings.get(f"save_{side}_ask_title", f"Save {side.capitalize()}?"), ask_msg): return
        try:
            try: data=_encode_lines_keep_endings(lines, enc, nl, endnl, endings, path)
            except UnicodeEncodeError:
                if not self.ask_yes_no(self.strings.get("save_enc_title", "Encoding"), self.strings.get("save_enc_ask", "Some characters cannot be stored in {enc}.\nSave this file as UTF-8 instead?").format(enc=enc)):
                    self.status.config(text=self.strings.get("save_cancelled", "Save cancelled - the file was not changed")); return
                enc="utf-8"; data=_encode_lines_keep_endings(lines, enc, nl, endnl, endings, path)
            bak=self._push_file_undo(path)
            # The old code ignored the backup result and still overwrote the
            # file - and reported "(backup created)". No backup, no overwrite.
            if not bak or not os.path.exists(bak):
                self.status.config(text=self.strings.get("backup_failed", "Backup failed - the file was not changed")); return
            _atomic_write(path, data)
            setattr(self, f"{side}_encoding", enc)
            self.status.config(text=self.strings.get(f"save_{side}_done", "Saved {side} to {path} (backup created)").format(side=side.capitalize(), path=path)); setattr(self, f"{side}_dirty", False); return True
        except Exception as e:
            logger.exception("save_side failed: %s", path)
            self.status.config(text=self.strings.get("save_failed", "Save failed: {e}").format(e=e))
    def save_left(self): self.save_side("left")
    def save_right(self): self.save_side("right")
    def toggle_wrap(self):
        self._wrap_on=not getattr(self, "_wrap_on", False)
        for txt in [self.left_text, self.right_text]:
            try: txt.config(wrap="char" if self._wrap_on else "none")
            except Exception: pass
        try: self.btn_wrap.config(text=self.strings.get("wrap_on", "Wrap: On") if self._wrap_on else self.strings.get("wrap_off", "Wrap: Off"))
        except Exception: pass
    def find_in_panes(self):
        q=getattr(self, "search_var", None).get() if getattr(self, "search_var", None) is not None else ""
        if not q: return
        found=False
        for txt in [self.left_text, self.right_text]:
            try: txt.tag_remove("found", "1.0", "end")
            except Exception: pass
            try: txt.tag_config("found", background="#FDE68A", foreground="#111827")
            except Exception: pass
            start="1.0"
            while True:
                pos=txt.search(q, start, stopindex="end", nocase=True)
                if not pos: break
                end=f"{pos}+{len(q)}c"
                txt.tag_add("found", pos, end); start=end
                if not found:
                    txt.see(pos)
                    try: txt.mark_set("insert", pos)
                    except Exception: pass
                    found=True
        if not found: self.status.config(text=self.strings.get("find_none", "Not found: {q}").format(q=q))
    def swap(self):
        # "lines" undo entries store paths+lines but NOT the side attributes
        # (encoding, newline, endings) - after a swap they would restore one
        # file's lines with the other file's encoding. Drop them. "file"
        # entries restore a file from its backup and stay valid.
        self._undo_stack=[it for it in getattr(self, "_undo_stack", []) if it and it[0]=="file"]
        self.left_path,self.right_path=self.right_path,self.left_path; self.left_lines,self.right_lines=self.right_lines,self.left_lines
        self.left_encoding,self.right_encoding=getattr(self,"right_encoding","utf-8"),getattr(self,"left_encoding","utf-8")
        self.left_newline,self.right_newline=getattr(self,"right_newline","\n"),getattr(self,"left_newline","\n")
        self.left_ends_with_newline,self.right_ends_with_newline=getattr(self,"right_ends_with_newline",False),getattr(self,"left_ends_with_newline",False)
        self.left_truncated,self.right_truncated=getattr(self,"right_truncated",False),getattr(self,"left_truncated",False)
        self.left_endings,self.right_endings=getattr(self,"right_endings",None),getattr(self,"left_endings",None)
        # The unsaved change moves to the other side with its lines.
        self.left_dirty, self.right_dirty = self.right_dirty, self.left_dirty
        self.render_diff(); self.status.config(text=self.strings.get("swapped","Swapped"))
    def _push_undo(self):
        try:
            self._undo_stack.append(("lines", self.left_path, self.right_path, list(self.left_lines), list(self.right_lines))); del self._undo_stack[:-50]
        except Exception: pass
    def _push_file_undo(self, path):
        bak=_backup_for_undo(path)
        try: self._undo_stack.append(("file", path, bak)); del self._undo_stack[:-50]
        except Exception: pass
        return bak
    def undo(self):
        if not getattr(self, "_undo_stack", []):
            self.status.config(text=self.strings.get("undo_nothing", "Nothing to undo")); return
        item=self._undo_stack.pop()
        if item[0]=="file":
            _, path, bak=item
            try:
                if bak and os.path.exists(bak):
                    shutil.copy2(bak, path)
                    try: os.remove(bak)
                    except Exception: pass
                else: raise FileNotFoundError(bak or "")
            except Exception as e:
                logger.exception("undo restore failed: %s", path); self.status.config(text=self.strings.get("undo_failed", "Undo failed: {e}").format(e=e)); return
            self.load_and_compare(); self.status.config(text=self.strings.get("undone_file", "Undone - file restored from backup")); return
        _, lp, rp, ll, rl=item
        self.left_path, self.right_path, self.left_lines, self.right_lines = lp, rp, ll, rl
        self._panes_are_file_content=True
        self.render_diff(); self.status.config(text=self.strings.get("undone", "Undone"))
    def _copy_file_safe(self, src, dst, confirm_title, confirm_msg, done_msg):
        """Shared safe single-file copy: refuses same-file and symlink targets,
        creates & verifies .bak and undo backups, then copies atomically."""
        if not getattr(self, "_panes_are_file_content", False):
            self.status.config(text=self.strings.get("copy_block_not_file", "This pane does not show files - nothing to copy here.")); return False
        if not src or not dst:
            return False
        if _same_file_path(src, dst):
            self.status.config(text=self.strings.get("same_file", "Both sides are the same file - nothing to copy")); return False
        if os.path.islink(dst):
            self.status.config(text=self.strings.get("copy_failed", "Copy failed") + ": destination is a symlink"); return False
        if not self.ask_yes_no(confirm_title, confirm_msg):
            return False
        bak_main = backup_file(dst)
        if not bak_main or not os.path.exists(bak_main):
            self.status.config(text=self.strings.get("backup_failed", "Backup failed - the file was not changed")); return False
        bak_undo = self._push_file_undo(dst)
        if not bak_undo or not os.path.exists(bak_undo):
            self.status.config(text=self.strings.get("backup_failed", "Backup failed - the file was not changed")); return False
        try:
            _atomic_copy_file(src, dst)
        except Exception as e:
            logger.exception("atomic copy failed: %s -> %s", src, dst)
            self.status.config(text=f"{self.strings.get('copy_failed', 'Copy failed')}: {e}"); return False
        self.load_and_compare(); self.status.config(text=done_msg); return True
    def copy_left(self):
        return self._copy_file_safe(
            self.right_path, self.left_path,
            self.strings.get("copy_ask_title", "Overwrite file?"),
            self.strings.get("copy_ask_rl", "Copy RIGHT over LEFT?\nThe LEFT file will be replaced. A .bak backup is created first."),
            self.strings.get("copied_rl", "Copied Right → Left"),
        )
    def copy_right(self):
        return self._copy_file_safe(
            self.left_path, self.right_path,
            self.strings.get("copy_ask_title", "Overwrite file?"),
            self.strings.get("copy_ask_lr", "Copy LEFT over RIGHT?\nThe RIGHT file will be replaced. A .bak backup is created first."),
            self.strings.get("copied_lr", "Copied Left → Right"),
        )
    def compare_folders(self):
        left=filedialog.askdirectory(title=self.strings.get("dlg_left_folder2", "Left Folder"))
        if not left: return
        right=filedialog.askdirectory(title=self.strings.get("dlg_right_folder2", "Right Folder"))
        if not right: return
        self._folder_cmp_left=left; self._folder_cmp_right=right
        self._run_folder_compare()
    def _run_folder_compare(self, exts=None):
        """Folder compare as a real table (Treeview), not two text lists pushed
        through the line-diff engine - blank filler lines used to misalign rows."""
        left=self._folder_cmp_left; right=self._folder_cmp_right
        import threading
        if getattr(self, "_folder_cmp_running", False): return
        self._folder_cmp_running = True
        self.status.config(text=self.strings.get("cmp_scanning", "Scanning folders... (metadata only, fast)"))
        def _worker():
            self._folder_cmp_last_error = None
            try:
                ldict,lcount,ltrunc,lerr=scan_folder_fast(left, exts=exts)
                rdict,rcount,rtrunc,rerr=scan_folder_fast(right, exts=exts)
                rows=[]
                for k in sorted(set(ldict)|set(rdict)):
                    in_l=k in ldict; in_r=k in rdict
                    if in_l and not in_r: rows.append((k, "broken_symlink_left" if ldict[k][0] < 0 else "only_left", ldict[k][0], ""))
                    elif in_r and not in_l: rows.append((k, "broken_symlink_right" if rdict[k][0] < 0 else "only_right", "", rdict[k][0]))
                    else:
                        if ldict[k][0]!=rdict[k][0]: rows.append((k, "diff_size", ldict[k][0], rdict[k][0]))
                        else:
                            lp=os.path.join(left,k); rp=os.path.join(right,k)
                            if ldict[k][0]>MAX_HASH_SIZE: rows.append((k, "same_size_no_hash", ldict[k][0], rdict[k][0]))
                            else:
                                try: lh=file_hash_lazy(lp)
                                except Exception: lh=None
                                try: rh=file_hash_lazy(rp)
                                except Exception: rh=None
                                if lh and rh and lh==rh: rows.append((k, "same", ldict[k][0], rdict[k][0]))
                                elif not lh or not rh: rows.append((k, "hash_failed", ldict[k][0], rdict[k][0]))
                                else: rows.append((k, "diff_content", ldict[k][0], rdict[k][0]))
                trunc_msg=self.strings.get("cmp_folders_trunc", " | Truncated to 100K files") if (ltrunc or rtrunc) else ""
                if lerr or rerr: trunc_msg += self.strings.get("cmp_scan_errors", " | Some entries could not be read")
                status_txt=self.strings.get("cmp_folders_status", "Folders: {l} files left, {r} files right{trunc} - {n} compared").format(l=lcount, r=rcount, trunc=trunc_msg, n=len(rows))
                self._folder_cmp_pending = (rows, status_txt)
                def _done():
                    pending = getattr(self, "_folder_cmp_pending", None)
                    self._folder_cmp_running = False
                    if pending is not None:
                        r_rows, r_status = pending
                        self._folder_cmp_rows = r_rows
                        self.status.config(text=r_status)
                    self._show_folder_compare_window()
                def _post_ui(cb):
                    try:
                        if self.root.winfo_exists():
                            self.root.after(0, cb)
                            return
                    except Exception:
                        pass
                    self._folder_cmp_running = False
                _post_ui(_done)
            except BaseException as exc:
                import traceback
                self._folder_cmp_last_error = traceback.format_exc()
                msg=self.strings.get("x_err", "Error: {e}").format(e=exc)
                def _fail():
                    self._folder_cmp_running = False
                    self.status.config(text=msg)
                def _post_ui(cb):
                    try:
                        if self.root.winfo_exists():
                            self.root.after(0, cb)
                            return
                    except Exception:
                        pass
                    self._folder_cmp_running = False
                _post_ui(_fail)
            finally:
                if getattr(self, "_folder_cmp_pending", None) is None and getattr(self, "_folder_cmp_last_error", None) is None:
                    self._folder_cmp_running = False
        t = threading.Thread(target=_worker, daemon=True)
        self._folder_cmp_thread = t
        t.start()

    def export_csv(self, out_path, rows=None):
        import csv
        from pathlib import Path as _Path
        data = rows if rows is not None else getattr(self, "_folder_cmp_rows", None) or []
        p = _Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["path", "status", "left_size", "right_size"])
            for row in data:
                writer.writerow(list(row))
        return p


    def update_status_pill(self, left_enc=None, right_enc=None, eol=None, compare_mode=None, conflicts=None):
        mode = compare_mode if compare_mode is not None else getattr(self, "compare_mode", "fast")
        pill_text = format_status_pill(
            left_enc=left_enc if left_enc is not None else getattr(self, "left_encoding", None),
            right_enc=right_enc if right_enc is not None else getattr(self, "right_encoding", None),
            eol=eol if eol is not None else getattr(self, "line_ending", None),
            compare_mode=mode,
            conflicts=conflicts if conflicts is not None else getattr(self, "merge_conflicts", 0),
            lang=getattr(self, "lang", "en"),
        )
        lbl = getattr(self, "status_pill", None)
        if lbl is not None:
            try:
                lbl.config(text=pill_text)
            except Exception:
                pass
        return pill_text

    def sync_dry_run_summary(self, rows=None):
        data = rows if rows is not None else getattr(self, "_folder_cmp_rows", None) or []
        create_count = 0
        overwrite_count = 0
        skip_count = 0
        broken_symlinks = []
        for row in data:
            rel = row[0] if len(row) > 0 else ""
            status = row[1] if len(row) > 1 else ""
            if status in ("only_left", "only_right"):
                create_count += 1
            elif status in ("diff_content", "diff_size"):
                overwrite_count += 1
            elif status in ("broken_symlink_left", "broken_symlink_right"):
                broken_symlinks.append((rel, status))
                skip_count += 1
            else:
                skip_count += 1
        return {
            "create": create_count,
            "overwrite": overwrite_count,
            "skip": skip_count,
            "broken_symlinks": broken_symlinks,
            "has_warnings": bool(broken_symlinks or overwrite_count),
        }

    def filter_folder_compare_rows(self, filter_key="all", rows=None):
        data = rows if rows is not None else getattr(self, "_folder_cmp_rows", None) or []
        key = (filter_key or "all").lower()
        if key == "all":
            return list(data)
        if key == "diffs":
            return [r for r in data if (len(r) > 1 and r[1] != "same")]
        if key == "newer_size":
            return [r for r in data if (len(r) > 1 and r[1] == "diff_size")]
        if key == "orphans":
            return [r for r in data if (len(r) > 1 and r[1] in ("only_left", "only_right"))]
        if key == "conflicts":
            return [r for r in data if (len(r) > 1 and r[1] in ("diff_content", "diff_size"))]
        if key == "broken_symlinks":
            return [r for r in data if (len(r) > 1 and r[1] in ("broken_symlink_left", "broken_symlink_right"))]
        return [r for r in data if (len(r) > 1 and r[1] == key)]

    def folder_compare_summary(self, rows=None):
        data = rows if rows is not None else getattr(self, "_folder_cmp_rows", None) or []
        counts = {
            "total": len(data),
            "same": 0,
            "only_left": 0,
            "only_right": 0,
            "diff_size": 0,
            "diff_content": 0,
            "broken_symlink_left": 0,
            "broken_symlink_right": 0,
        }
        for row in data:
            status = row[1] if len(row) > 1 else ""
            if status in counts:
                counts[status] += 1
        counts["needs_action"] = (
            counts["only_left"]
            + counts["only_right"]
            + counts["diff_size"]
            + counts["diff_content"]
        )
        counts["broken_symlinks"] = (
            counts["broken_symlink_left"] + counts["broken_symlink_right"]
        )
        return counts

    def _show_folder_compare_window(self):
        win=getattr(self, "_folder_cmp_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift(); self.apply_theme(win); self._fill_folder_tree(); return
            except Exception: pass
        win=tk.Toplevel(self.root); win.title(self.strings.get("folder_cmp_title", "Folder Compare")); win.geometry("920x520")
        self._folder_cmp_win=win
        top=tk.Frame(win); top.pack(fill="x", padx=8, pady=6)
        tk.Label(top, text=self.strings.get("folder_cmp_filter", "Extensions (e.g. .py,.txt - empty = all):")).pack(side="left")
        self._folder_cmp_ext_entry=tk.Entry(top, width=22); self._folder_cmp_ext_entry.pack(side="left", padx=4)
        def _apply_filter():
            raw=self._folder_cmp_ext_entry.get().strip()
            exts=None
            if raw:
                exts=set()
                for part in raw.split(","):
                    part=part.strip().lower()
                    if part: exts.add(part if part.startswith(".") else "." + part)
            self._run_folder_compare(exts=exts)
        tk.Button(top, text=self.strings.get("folder_cmp_apply", "Apply"), command=_apply_filter).pack(side="left", padx=4)
        self._folder_cmp_only_var=tk.BooleanVar(value=False)
        tk.Checkbutton(top, text=self.strings.get("folder_cmp_only_diff", "Only differences"), variable=self._folder_cmp_only_var, command=self._fill_folder_tree).pack(side="left", padx=8)
        tk.Label(win, text=self.strings.get("folder_cmp_hint", "Double-click a file present on both sides to compare it.")).pack(anchor="w", padx=8)
        tree=ttk.Treeview(win, columns=("file", "status", "left", "right"), show="headings")
        for col, w in [("file", 430), ("status", 220), ("left", 120), ("right", 120)]:
            tree.heading(col, text=self.strings.get("cmp_col_"+col, col.capitalize())); tree.column(col, width=w)
        tree.pack(fill="both", expand=True, padx=8, pady=6)
        tree.bind("<Double-1>", self._on_folder_cmp_double)
        self._folder_cmp_tree=tree
        def _on_close():
            self._folder_cmp_win=None
            try: win.destroy()
            except Exception: pass
        win.protocol("WM_DELETE_WINDOW", _on_close)
        self.apply_theme(win)
        self._fill_folder_tree()
    def _fill_folder_tree(self):
        tree=getattr(self, "_folder_cmp_tree", None)
        if tree is None: return
        try: tree.delete(*tree.get_children())
        except Exception: return
        only_diff=False
        try: only_diff=self._folder_cmp_only_var.get()
        except Exception: pass
        _status_text={"only_left": "ONLY LEFT", "only_right": "ONLY RIGHT", "diff_size": "DIFFERENT SIZE", "same_size_no_hash": "SAME SIZE - NOT HASHED (>50MB)", "same": "SAME", "hash_failed": "HASH FAILED", "diff_content": "DIFFERENT CONTENT"}
        self._folder_cmp_iid = {}
        for _idx, (k, key, ls, rs) in enumerate(getattr(self, "_folder_cmp_rows", [])):
            if only_diff and key=="same": continue
            tag="same" if key=="same" else ("only" if key.startswith("only") else "diff")
            # iid is a row number, never the filename: values[0] round-trips
            # through Tcl, and a numeric-looking name ("2024", "007") can
            # come back as a number, breaking os.path.join.
            _iid = str(_idx)
            self._folder_cmp_iid[_iid] = k
            tree.insert("", "end", iid=_iid, values=(k, self.strings.get("cmp_status_"+key, _status_text.get(key, key)), ls, rs), tags=(tag,))
        t=self.theme
        tree.tag_configure("same", foreground=t["add_text"]); tree.tag_configure("diff", foreground=t["del_text"]); tree.tag_configure("only", foreground=t["mod_text"])
    def _on_folder_cmp_double(self, event):
        tree=getattr(self, "_folder_cmp_tree", None)
        if tree is None: return
        sel=tree.selection()
        if not sel: return
        k=getattr(self, "_folder_cmp_iid", {}).get(sel[0])
        if k is None: k=str(tree.item(sel[0])["values"][0])
        lp=os.path.join(self._folder_cmp_left, k); rp=os.path.join(self._folder_cmp_right, k)
        if os.path.isfile(lp) and os.path.isfile(rp):
            self.left_path=lp; self.right_path=rp
            self.open_tool("Text")
            self.load_and_compare()
        else:
            self.status.config(text=self.strings.get("folder_cmp_one_side", "File exists on one side only - nothing to compare."))
    def _build_menu(self):
        # Top menu bar: File / Help. Rebuilt on every language change -
        # Tk menus don't re-translate themselves. The menus are an addition:
        # every window / tool stays where it was.
        try:
            s = self.strings
            menubar = tk.Menu(self.root)
            file_menu = tk.Menu(menubar, tearoff=0)
            # No Open Left / Open Right / Folder Compare here on purpose:
            # the main window already has those buttons - the File menu
            # only holds what the main window does NOT have.
            recent_menu = tk.Menu(file_menu, tearoff=0)
            if getattr(self, "recent", None):
                for entry in self.recent:
                    if isinstance(entry, (list, tuple)) and len(entry) >= 3:
                        recent_menu.add_command(label=entry[2],
                                                command=lambda l=entry[0], r=entry[1]: self._open_recent(l, r))
                    elif isinstance(entry, str):
                        # Old settings format: label only, no paths to reopen.
                        recent_menu.add_command(label=entry, state="disabled")
            else:
                recent_menu.add_command(label=s.get("recent_empty", "No recent comparisons"), state="disabled")
            file_menu.add_cascade(label=s.get("menu_recent", "Recent Items"), menu=recent_menu)
            file_menu.add_separator()
            file_menu.add_command(label=s.get("menu_exit", "Exit"), command=self._on_close)
            menubar.add_cascade(label=s.get("menu_file", "File"), menu=file_menu)
            more_tools_menu = tk.Menu(menubar, tearoff=0)
            for _label, _tool in (
                (s.get("menu_images", "Images"), "Images"),
                (s.get("menu_hex", "Hex"), "Hex"),
                (s.get("menu_media", "Media"), "Media"),
                (s.get("menu_registry", "Registry"), "Registry"),
            ):
                more_tools_menu.add_command(label=_label, command=lambda t=_tool: self.open_tool(t))
            more_tools_menu.add_separator()
            def _toggle_secondary_cards():
                self.home_hide_secondary = not getattr(self, "home_hide_secondary", True)
                self.filter_cards()
            more_tools_menu.add_command(
                label=s.get("menu_toggle_secondary", "Toggle Secondary Cards"),
                command=_toggle_secondary_cards,
            )
            more_tools_menu.add_separator()
            more_tools_menu.add_command(
                label=s.get("menu_ignore_ws_eol", "Toggle Ignore Whitespace/EOL"),
                command=self.toggle_ignore_whitespace_eol,
            )
            menubar.add_cascade(label=s.get("menu_more_tools", "More Tools"), menu=more_tools_menu)

            help_menu = tk.Menu(menubar, tearoff=0)
            help_menu.add_command(label=s.get("menu_how_to", "How to Use"), command=self._show_how_to)
            help_menu.add_command(label=s.get("menu_about", "About..."), command=self._show_about)
            menubar.add_cascade(label=s.get("menu_help", "Help"), menu=help_menu)
            self.root.config(menu=menubar)
            self.menubar = menubar
            if not getattr(self, "_diff_shortcuts_bound", False):
                def _on_f7(_e=None):
                    fn = getattr(self, "next_diff", None) or getattr(self, "goto_next_diff", None)
                    if callable(fn):
                        fn()
                    return "break"
                def _on_shift_f7(_e=None):
                    fn = getattr(self, "prev_diff", None) or getattr(self, "goto_prev_diff", None)
                    if callable(fn):
                        fn()
                    return "break"
                try:
                    self.root.bind_all("<F7>", _on_f7)
                    self.root.bind_all("<Shift-F7>", _on_shift_f7)
                    self._diff_shortcuts_bound = True
                except Exception:
                    pass

        except Exception:
            pass

    def _open_recent(self, left, right):
        if not (os.path.isfile(left) and os.path.isfile(right)):
            msg = self.strings.get("recent_missing", "One of the files no longer exists.")
            self._show_info(self.strings.get("menu_recent", "Recent Items"), msg,
                            self.strings.get("ok", "OK"))
            try: self.status.config(text=msg)
            except Exception: pass
            return
        self.left_path = left
        self.right_path = right
        self.load_and_compare()

    def _show_about(self):
        text = self.strings.get("about_text", "Kavline {version} - See Every Line\n\nCompare two text files or two folders, side by side.\n100% offline. Your files never leave your computer.\nWebsite: https://github.com/peterg070/kavline")
        try: text = text.format(version=VERSION)
        except Exception: pass
        self._show_info(self.strings.get("about_title", "About Kavline"), text,
                        self.strings.get("ok", "OK"))

    def _show_how_to(self):
        self._show_info(self.strings.get("how_to_title", "How to Use"),
                        self.strings.get("how_to_text", "1. Use File > Open Left / Open Right to load two files, or pick a card on the Workspace.\n2. Differences are highlighted: red = removed, green = added, yellow = changed.\n3. Copy Left / Copy Right overwrite one side - a .bak backup is saved first.\n4. Folder Compare lists files that exist only on one side or that differ.\n5. Export HTML saves the current view as a report."),
                        self.strings.get("close", "Close"))

    def _show_info(self, title, message, button_label):
        # One-button info dialog, same style as ask_yes_no (translated
        # button, RTL-aware, centered, modal). tkinter's messagebox uses
        # the Windows system buttons, which are always in English.
        try:
            dlg = tk.Toplevel(self.root); dlg.title(title); dlg.resizable(False, False)
            try: dlg.transient(self.root)
            except Exception: pass
            tk.Label(dlg, text=message, font=("Segoe UI", 10), wraplength=420, justify="right" if self._effective_rtl() else "left").pack(padx=20, pady=(16, 12))
            btns = tk.Frame(dlg); btns.pack(padx=20, pady=(0, 16), fill="x")
            def _done(): dlg.destroy()
            tk.Button(btns, text=button_label, width=12, padx=12, pady=4, command=_done).pack(side="left", padx=4)
            dlg.bind("<Return>", lambda e: _done()); dlg.bind("<Escape>", lambda e: _done())
            self.apply_theme(dlg)
            try:
                dlg.update_idletasks()
                x = self.root.winfo_x() + (self.root.winfo_width() - dlg.winfo_width()) // 2
                y = self.root.winfo_y() + (self.root.winfo_height() - dlg.winfo_height()) // 2
                dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
            except Exception: pass
            dlg.grab_set(); dlg.focus_set(); dlg.wait_window()
        except Exception:
            messagebox.showinfo(title, message)

    def add_recent(self):
        # Store [left, right, label]: the Recent menu needs the paths to
        # reopen the pair. Old settings files hold plain label strings -
        # refresh_home() and _build_menu() handle both formats.
        if not self.left_path or not self.right_path:
            return
        label = f"{os.path.basename(self.left_path)} ↔ {os.path.basename(self.right_path)} - {datetime.now().strftime('%d/%m %H:%M')}"
        self.recent = [e for e in self.recent if not (isinstance(e, (list, tuple)) and len(e) >= 2 and e[0] == self.left_path and e[1] == self.right_path)]
        self.recent.insert(0, [self.left_path, self.right_path, label])
        self.recent = self.recent[:10]
        try: self._save_settings()
        except Exception: pass
        # The File > Recent Items menu reads self.recent when it is built -
        # rebuild it now, or the new pair only appears after a language change.
        try: self._build_menu()
        except Exception: pass
    def ask_yes_no(self, title, msg):
        """Yes/No dialog with TRANSLATED buttons. tkinter's messagebox uses
        the Windows system buttons, which are always in English - so every
        confirmation in the app goes through here instead."""
        try:
            dlg = tk.Toplevel(self.root); dlg.title(title); dlg.resizable(False, False)
            try: dlg.transient(self.root)
            except Exception: pass
            tk.Label(dlg, text=msg, font=("Segoe UI", 10), wraplength=360, justify="right" if self._effective_rtl() else "left").pack(padx=20, pady=(16, 12))
            btns = tk.Frame(dlg); btns.pack(padx=20, pady=(0, 16), fill="x")
            result = {"v": False}
            def _yes(): result["v"] = True; dlg.destroy()
            def _no(): result["v"] = False; dlg.destroy()
            # In RTL layouts the confirming button goes on the right.
            order = [(_yes, self.strings.get("yes", "Yes")), (_no, self.strings.get("no", "No"))]
            if self._effective_rtl(): order.reverse()
            for _cmd, _txt in order:
                tk.Button(btns, text=_txt, width=12, padx=12, pady=4, command=_cmd).pack(side="left", padx=4)
            dlg.bind("<Return>", lambda e: _yes()); dlg.bind("<Escape>", lambda e: _no())
            self.apply_theme(dlg)
            try:
                dlg.update_idletasks()
                x = self.root.winfo_x() + (self.root.winfo_width() - dlg.winfo_width()) // 2
                y = self.root.winfo_y() + (self.root.winfo_height() - dlg.winfo_height()) // 2
                dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
            except Exception: pass
            dlg.grab_set(); dlg.focus_set(); dlg.wait_window()
            return result["v"]
        except Exception:
            return messagebox.askyesno(title, msg)
    def ask_yes_no_cancel(self, title, msg):
        """Save/Discard/Cancel dialog with TRANSLATED buttons - same pattern
        as ask_yes_no. Returns "save", "discard" or "cancel"."""
        try:
            dlg = tk.Toplevel(self.root); dlg.title(title); dlg.resizable(False, False)
            try: dlg.transient(self.root)
            except Exception: pass
            tk.Label(dlg, text=msg, font=("Segoe UI", 10), wraplength=360, justify="right" if self._effective_rtl() else "left").pack(padx=20, pady=(16, 12))
            btns = tk.Frame(dlg); btns.pack(padx=20, pady=(0, 16), fill="x")
            result = {"v": "cancel"}
            def _save(): result["v"] = "save"; dlg.destroy()
            def _discard(): result["v"] = "discard"; dlg.destroy()
            def _cancel(): result["v"] = "cancel"; dlg.destroy()
            order = [(_save, self.strings.get("dlg_save", "Save")), (_discard, self.strings.get("dlg_discard", "Discard")), (_cancel, self.strings.get("dlg_cancel", "Cancel"))]
            if self._effective_rtl(): order.reverse()
            for _cmd, _txt in order:
                tk.Button(btns, text=_txt, width=12, padx=12, pady=4, command=_cmd).pack(side="left", padx=4)
            dlg.bind("<Return>", lambda e: _save()); dlg.bind("<Escape>", lambda e: _cancel())
            self.apply_theme(dlg)
            try:
                dlg.update_idletasks()
                x = self.root.winfo_x() + (self.root.winfo_width() - dlg.winfo_width()) // 2
                y = self.root.winfo_y() + (self.root.winfo_height() - dlg.winfo_height()) // 2
                dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
            except Exception: pass
            dlg.grab_set(); dlg.focus_set(); dlg.wait_window()
            return result["v"]
        except Exception:
            r = messagebox.askyesnocancel(title, msg)
            return "save" if r is True else ("discard" if r is False else "cancel")
    def reset_history(self):
        """Home reset: clear the recent list AND both counters (they both count self.recent)."""
        if not self.ask_yes_no("Kavline", self.strings.get("reset_confirm", "Delete the list and reset the counters?")): return
        self.recent = []
        try: self._save_settings()
        except Exception: pass
        try: self._build_menu()
        except Exception: pass
        self.refresh_home()
        try: self.status.config(text=self.strings.get("reset_done", "List deleted - counters reset"))
        except Exception: pass
    def reset_view(self):
        """Tool-window reset: clear the current comparison (both panes + Merge base + status).
        Does NOT touch the recent list or the counters."""
        if not self.ask_yes_no("Kavline", self.strings.get("reset_view_confirm", "Clear the current comparison?")): return
        for _side in ("left", "right", "merged"):
            if not self._confirm_discard_pane(_side, self.strings.get("close_ask", "Save changes before closing?")): return
        self.left_path=""; self.right_path=""; self.left_lines=[]; self.right_lines=[]
        self._panes_are_file_content=False; self.left_endings=None; self.right_endings=None
        self.left_encoding="utf-8"; self.right_encoding="utf-8"
        self.left_newline="\n"; self.right_newline="\n"
        self.left_ends_with_newline=False; self.right_ends_with_newline=False
        self.left_truncated=False; self.right_truncated=False
        self.left_dirty=False; self.right_dirty=False; self.merged_dirty=False
        self.base_path=""; self.base_lines=[]; self.base_truncated=False; self.merged_lines=[]
        self._undo_stack=[]; self._diff_blocks=[]; self._left_display_map=[]; self._right_display_map=[]
        for _txt in (getattr(self, "left_text", None), getattr(self, "right_text", None), getattr(self, "merged_text", None)):
            if _txt is None: continue
            try:
                _txt.config(state="normal"); _txt.delete("1.0", "end"); _txt.edit_modified(False)
            except Exception: pass
        try: self.left_label.config(text=self.strings.get("left","LEFT")); self.right_label.config(text=self.strings.get("right","RIGHT"))
        except Exception: pass
        try: self.status.config(text=self.strings.get("ready","Ready - Open two files or two folders"))
        except Exception: pass
        try: self.render_diff(); self._update_gutters()
        except Exception: pass
    def export_html(self, path=None):
        p = path if path is not None else filedialog.asksaveasfilename(defaultextension=".html", filetypes=[("HTML","*.html"),("All","*.*")])
        if not p: return None
        left_cmp=self.left_lines; right_cmp=self.right_lines
        if getattr(self, "ignore_ws_var", None) is not None and self.ignore_ws_var.get():
            left_cmp=[re.sub(r"\s+", " ", l).strip() for l in left_cmp]; right_cmp=[re.sub(r"\s+", " ", l).strip() for l in right_cmp]
        if getattr(self, "ignore_case_var", None) is not None and self.ignore_case_var.get():
            left_cmp=[l.lower() for l in left_cmp]; right_cmp=[l.lower() for l in right_cmp]
        rows=[]
        for tag,i1,i2,j1,j2 in _diff_opcodes(left_cmp, right_cmp):
            if tag=="equal":
                for k in range(i2-i1): rows.append(("equal", self.left_lines[i1+k], self.right_lines[j1+k]))
            elif tag=="delete":
                for k in range(i1,i2): rows.append(("del", self.left_lines[k], ""))
            elif tag=="insert":
                for k in range(j1,j2): rows.append(("add", "", self.right_lines[k]))
            else:
                for k in range(max(i2-i1, j2-j1)):
                    l=self.left_lines[i1+k] if i1+k<i2 else ""; r=self.right_lines[j1+k] if j1+k<j2 else ""
                    rows.append(("mod", l, r))
        total_rows=len(rows)
        truncated=total_rows>5000
        rows=rows[:5000]
        body="".join(f'<tr class="{c}"><td>{html.escape(l)}</td><td>{html.escape(r)}</td></tr>' for c, l, r in rows)
        dir_attr="rtl" if self._effective_rtl() else "ltr"
        trunc_banner=""
        if truncated:
            note=self.strings.get("html_truncated_note", "Showing the first 5000 of {n} lines").format(n=total_rows)
            trunc_banner=f'<p style="color:#9A3412;font-weight:bold">{html.escape(note)}</p>'
        safe_title = html.escape(self.strings.get("html_title", "Kavline Report"))
        safe_offline = html.escape(self.strings.get("html_offline", "100% Offline"))
        safe_ver = html.escape(str(VERSION))
        safe_ts = html.escape(str(datetime.now()))
        html_doc=f"""<!DOCTYPE html><html lang="{dir_attr}" dir="{dir_attr}"><head><meta charset="utf-8"><title>{safe_title}</title><style>body{{font-family:Segoe UI;background:#F8FAFC}} table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #E5E7EB;padding:4px 8px;vertical-align:top;white-space:pre-wrap;word-break:break-word}} .add td{{background:#DCFCE7}} .del td{{background:#FFE4E6}} .mod td{{background:#FBEAD9}} .equal td{{background:white}}</style></head><body><h2>◆ {safe_title} - {safe_ver}</h2><p>{safe_offline} | {safe_ts}</p>{trunc_banner}<table><tr><th>LEFT: {html.escape(self.left_path or "")}</th><th>RIGHT: {html.escape(self.right_path or "")}</th></tr>{body}</table></body></html>"""
        _atomic_write(p, html_doc)
        msg=self.strings.get("exported", "Exported to {p}").format(p=p)
        if truncated:
            msg+=" | "+self.strings.get("export_truncated", "Export truncated to 5000 lines - full comparison has {n} lines.").format(n=total_rows)
        self.status.config(text=msg)
        return p
if __name__=="__main__":
    # CLI: kavline.py left.txt right.txt
    _dnd=False
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
        root=TkinterDnD.Tk(); _dnd=True
    except Exception:
        root=tk.Tk()
    app=KavlineApp(root)
    if _dnd:
        def _on_drop(event):
            try:
                files=root.tk.splitlist(event.data)
                if len(files)>=1: app.left_path=files[0]
                if len(files)>=2: app.right_path=files[1]
                if files: app.load_and_compare()
            except Exception: logger.exception("drop failed")
        try:
            root.drop_target_register(DND_FILES); root.dnd_bind('<<Drop>>', _on_drop)
        except Exception: pass
    _cli = parse_cli_args(sys.argv[1:])
    _cli_paths = list(_cli.get("paths") or [])
    _cli_merge = _cli.get("mode") == "merge"
    _cli_out = _cli.get("output")
    if _cli_paths or _cli_merge:
        def _open_cli():
            if len(_cli_paths) >= 1: app.left_path = _cli_paths[0]
            if len(_cli_paths) >= 2: app.right_path = _cli_paths[1]
            if len(_cli_paths) >= 3: app.base_path = _cli_paths[2]
            if _cli_merge:
                app.open_tool("Merge")
            if app.left_path and app.right_path:
                app.load_and_compare()
                if _cli_merge and hasattr(app, "auto_merge"):
                    try: app.auto_merge()
                    except Exception: pass
                if _cli_out and getattr(app, "merged_lines", None):
                    try:
                        _atomic_write(_cli_out, "\n".join(app.merged_lines).encode("utf-8"))
                    except Exception:
                        logger.exception("CLI --out write failed: %s", _cli_out)
        root.after(100, _open_cli)
    root.mainloop()
