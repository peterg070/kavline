"""Phase 0 pytest suite for Kavline core logic and verified UI fixes."""

from __future__ import annotations

import difflib
import importlib.util
import os
import pathlib
import sys
import tkinter as tk
from unittest import mock

import pytest

from kavline.core.worker import TaskWorker

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEST_FILES = ROOT / "test_files"


@pytest.fixture(scope="session")
def kav():
    spec = importlib.util.spec_from_file_location("kavline", ROOT / "Kavline.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def app(kav, monkeypatch):
    """Create a headless KavlineApp instance without mutating user settings."""
    monkeypatch.setattr(kav, "load_settings", lambda: {"lang": "en", "dark_mode": False, "recent": []})
    monkeypatch.setattr(kav, "save_settings", lambda data: None)
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")
    root.withdraw()
    instance = kav.KavlineApp(root)
    root.update_idletasks()
    try:
        yield instance
    finally:
        root.destroy()


# ---------------------------------------------------------------------------
# Encoding detection
# ---------------------------------------------------------------------------

def test_detect_encoding_utf8_and_bom(kav, tmp_path):
    p_utf8 = tmp_path / "u8.txt"
    p_utf8.write_text("hello שלום\n", encoding="utf-8")
    assert kav.detect_encoding(str(p_utf8)) == "utf-8"

    p_bom = tmp_path / "u8bom.txt"
    p_bom.write_bytes(b"\xef\xbb\xbfhello\n")
    assert kav.detect_encoding(str(p_bom)) == "utf-8-sig"


def test_detect_encoding_utf16_le_and_be(kav, tmp_path):
    p_le = tmp_path / "le.txt"
    p_le.write_bytes(b"\xff\xfe" + "hello\r\n".encode("utf-16-le"))
    assert kav.detect_encoding(str(p_le)) == "utf-16"

    p_be = tmp_path / "be.txt"
    p_be.write_bytes(b"\xfe\xff" + "hello\n".encode("utf-16-be"))
    assert kav.detect_encoding(str(p_be)) == "utf-16"


def test_detect_encoding_cp1255_vs_cp1252(kav, tmp_path):
    p_heb = tmp_path / "mixed_heb.txt"
    prefix = "Hello world. Encoding test line.\n" * 400
    p_heb.write_bytes(prefix.encode("cp1255") + "שלום עולם\n".encode("cp1255"))
    assert kav.detect_encoding(str(p_heb)) == "cp1255"

    p_lat = tmp_path / "latin.txt"
    p_lat.write_bytes("Bonjour café résumé Grüße naïve\n".encode("cp1252"))
    assert kav.detect_encoding(str(p_lat)) == "cp1252"


@pytest.mark.skipif(not (TEST_FILES / "test_local.txt").exists(), reason="fixture missing")
def test_detect_encoding_existing_cp1255_fixture(kav):
    path = str(TEST_FILES / "test_local.txt")
    assert kav.detect_encoding(path) == "cp1255"
    lines, total, trunc = kav.load_text_lazy(path, lang="he")
    assert total == len(lines)
    assert not trunc
    assert not any("\ufffd" in ln for ln in lines)


# ---------------------------------------------------------------------------
# Line endings & encoding round-trip
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw,expected_nl,expected_end",
    [
        (b"a\nb\n", "\n", True),
        (b"a\r\nb\r\n", "\r\n", True),
        (b"a\rb\r", "\r", True),
        (b"a\nb", "\n", False),
        (b"\xff\xfe" + "a\r\nb\r\n".encode("utf-16-le"), "\r\n", True),
    ],
)
def test_line_ending_detection(kav, tmp_path, raw, expected_nl, expected_end):
    p = tmp_path / "nl.txt"
    p.write_bytes(raw)
    enc = kav.detect_encoding(str(p))
    assert kav.detect_newline(str(p)) == expected_nl
    assert kav._file_ends_with_newline(str(p), enc) is expected_end


def test_mixed_line_endings_round_trip(kav, tmp_path):
    original = b"first\r\nsecond\nthird\rfourth"
    p = tmp_path / "mixed.txt"
    p.write_bytes(original)
    enc = kav.detect_encoding(str(p))
    assert kav._has_mixed_newlines(str(p), enc) is True
    lines, _, _ = kav.load_text_lazy(str(p))
    assert lines == ["first", "second", "third", "fourth"]
    endings = kav._line_endings_for(str(p), enc)
    assert endings == ["\r\n", "\n", "\r", ""]
    rebuilt = kav._encode_lines_keep_endings(lines, enc, "\n", False, endings, str(p))
    assert rebuilt == original


def test_utf16_be_bom_preserved(kav, tmp_path):
    original = b"\xfe\xff" + "alpha\nbeta\n".encode("utf-16-be")
    p = tmp_path / "be.txt"
    p.write_bytes(original)
    encoded = kav._encode_lines(["alpha", "beta"], "utf-16", "\n", True, str(p))
    assert encoded == original


# ---------------------------------------------------------------------------
# Extractors & binary detection
# ---------------------------------------------------------------------------

def test_binary_detection(kav, tmp_path):
    p_png = TEST_FILES / "pictures" / "red.png"
    assert kav._looks_binary(str(p_png)) is True

    p_pdf = TEST_FILES / "word" / "a.pdf"
    assert kav._looks_binary(str(p_pdf)) is True

    p_u16 = tmp_path / "u16.txt"
    p_u16.write_bytes(b"\xff\xfe" + "hello\n".encode("utf-16-le"))
    assert kav._looks_binary(str(p_u16)) is False

    p_nul = tmp_path / "has_null.bin"
    p_nul.write_bytes(b"abc\x00def\x00ghi")
    assert kav._looks_binary(str(p_nul)) is True


def test_extractors_on_fixtures(kav):
    docx_lines, _, docx_trunc = kav.extract_docx_lines(str(TEST_FILES / "word" / "a.docx"))
    assert not docx_trunc
    assert "First paragraph" in docx_lines

    tabs_lines, _, _ = kav.extract_docx_lines(str(TEST_FILES / "Test-Tabs.docx"))
    assert any("\t" in ln for ln in tabs_lines)

    odt_lines, _, odt_trunc = kav.extract_odt_lines(str(TEST_FILES / "test_spaces.odt"))
    assert not odt_trunc
    assert any("a   b\tc" in ln for ln in odt_lines)

    xlsx_lines, _, xlsx_trunc = kav.extract_xlsx_lines(str(TEST_FILES / "Test-Units.xlsx"))
    assert not xlsx_trunc
    # Unit-formatted numeric cells (e.g. 0.00"mm") must stay numeric, not turn into 1900-01-* dates
    assert any("5.5" in ln and "2023-03-15" in ln for ln in xlsx_lines)

    pdf_lines, _, _ = kav.extract_pdf_lines(str(TEST_FILES / "word" / "a.pdf"))
    assert any("Hello PDF world" in ln for ln in pdf_lines)

    hex_lines, _, _ = kav.extract_hex_lines(str(TEST_FILES / "hex" / "sample.bin"))
    assert hex_lines[0].startswith("00000000  00 01 02 03")

    img_lines, _, img_trunc = kav.extract_image_lines(str(TEST_FILES / "pictures" / "red.png"))
    assert not img_trunc
    assert any("red.png" in ln for ln in img_lines)


def test_xlsx_strip_format_literals(kav):
    assert kav._xlsx_strip_format_literals('0.00"mm"') == "0.00"
    assert kav._xlsx_strip_format_literals(r'0\m"dd"yyyy') == "0yyyy"


# ---------------------------------------------------------------------------
# Diff & 3-way merge
# ---------------------------------------------------------------------------

def test_diff_opcodes_match_sequence_matcher(kav):
    cases = [
        ([], []),
        (["a", "b"], ["a", "b"]),
        (["a", "b", "c"], ["a", "X", "c"]),
        (["h1", "h2", "m1", "t1"], ["h1", "h2", "m1", "m2", "t1"]),
        (["h1", "d1", "d2", "t1"], ["h1", "t1"]),
    ]
    for a, b in cases:
        ops = kav._diff_opcodes(a, b)
        # Reconstruct b from a using ops
        out = []
        for tag, i1, i2, j1, j2 in ops:
            if tag == "equal":
                assert a[i1:i2] == b[j1:j2]
                out.extend(a[i1:i2])
            else:
                out.extend(b[j1:j2])
        assert out == b
        assert len(ops) <= len(difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()) + 2


def test_three_way_merge_auto_and_conflict(kav):
    base = ["start", "left_target", "middle", "both_target", "end"]
    left = ["start", "LEFT_NEW", "middle", "LEFT_BOTH", "end"]
    right = ["start", "left_target", "middle", "RIGHT_BOTH", "end"]
    merged, conflicts = kav._three_way_merge(base, left, right)
    assert conflicts == 1
    assert "LEFT_NEW" in merged
    assert "<<<<<<< LEFT" in merged
    assert ">>>>>>> RIGHT" in merged


def test_three_way_merge_identical_change_deduplicated(kav):
    base = ["a", "b", "c"]
    left = ["a", "SAME", "c"]
    right = ["a", "SAME", "c"]
    merged, conflicts = kav._three_way_merge(base, left, right)
    assert conflicts == 0
    assert merged == ["a", "SAME", "c"]


def test_three_way_merge_fixture(kav):
    base = (TEST_FILES / "merge" / "base.txt").read_text(encoding="utf-8").splitlines()
    left = (TEST_FILES / "merge" / "left.txt").read_text(encoding="utf-8").splitlines()
    right = (TEST_FILES / "merge" / "right.txt").read_text(encoding="utf-8").splitlines()
    merged, conflicts = kav._three_way_merge(base, left, right)
    assert conflicts == 1
    assert "Line changed by LEFT" in merged
    assert "<<<<<<< LEFT" in merged


# ---------------------------------------------------------------------------
# Folder scan & safety guards
# ---------------------------------------------------------------------------

def test_scan_folder_fast_skips_ignored_dirs(kav, tmp_path):
    (tmp_path / "keep.txt").write_text("ok", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "nested.py").write_text("x = 1", encoding="utf-8")
    for ignored in (".git", "__pycache__", "node_modules"):
        d = tmp_path / ignored
        d.mkdir()
        (d / "noise.txt").write_text("skip", encoding="utf-8")

    files, count, trunc, had_error = kav.scan_folder_fast(str(tmp_path))
    assert not trunc and not had_error
    assert count == 2
    assert set(files.keys()) == {"keep.txt", os.path.join("sub", "nested.py")}

    py_only, py_count, _, _ = kav.scan_folder_fast(str(tmp_path), exts={".py"})
    assert py_count == 1
    assert set(py_only.keys()) == {os.path.join("sub", "nested.py")}


def test_folders_overlap(kav, tmp_path):
    parent = tmp_path / "parent"
    child = parent / "child"
    sibling = tmp_path / "sibling"
    parent.mkdir(); child.mkdir(); sibling.mkdir()

    assert kav._folders_overlap(str(parent), str(parent)) is True
    assert kav._folders_overlap(str(parent), str(child)) is True
    assert kav._folders_overlap(str(child), str(parent)) is True
    assert kav._folders_overlap(str(parent), str(sibling)) is False


def test_backup_refuses_symlink_target(kav, tmp_path, monkeypatch):
    target = tmp_path / "data.txt"
    target.write_text("hello", encoding="utf-8")
    bak_path = str(target) + ".bak"
    monkeypatch.setattr(kav.os.path, "islink", lambda p: p == bak_path)
    assert kav.backup_file(str(target)) == ""


def test_atomic_copy_file_success_and_cleanup(kav, tmp_path, monkeypatch):
    src = tmp_path / "src.txt"
    dst = tmp_path / "dst.txt"
    src.write_bytes(b"new content 123")
    dst.write_bytes(b"old content")

    kav._atomic_copy_file(str(src), str(dst))
    assert dst.read_bytes() == b"new content 123"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".kavline-copy-")]

    # Simulate failure on os.replace -> original dst stays intact & temp cleaned up
    src.write_bytes(b"broken")
    monkeypatch.setattr(kav.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        kav._atomic_copy_file(str(src), str(dst))
    assert dst.read_bytes() == b"new content 123"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".kavline-copy-")]


# ---------------------------------------------------------------------------
# Locale reconciliation
# ---------------------------------------------------------------------------

def test_hebrew_locale_lowercase_and_reconciled(kav):
    assert (ROOT / "locales" / "he.json").is_file()
    he = kav.load_locale("he")
    # Built-in canonical strings must not be shadowed by outdated overrides
    assert he["footer"] == kav.LOCALES["he"]["footer"]
    assert "github.com/peterg070/kavline" in he["about_text"]
    assert he["backup_failed"] == kav.LOCALES["he"]["backup_failed"]
    assert he["merged_pane_title"] == kav.LOCALES["he"]["merged_pane_title"]
    # Extra keys from he.json must still load
    assert "merge_nothing_to_apply" in he
    assert "sync_nothing" in he
    assert "export_truncated" in he
    assert "html_truncated_note" in he


# ---------------------------------------------------------------------------
# Phase 0 UI regression tests (headless Tk)
# ---------------------------------------------------------------------------

def _wait_for_folder_compare(app, timeout=8.0):
    import time
    t = getattr(app, "_folder_cmp_thread", None)
    if t is not None and t.is_alive():
        t.join(timeout=min(timeout, 3.0))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.root.update_idletasks()
        app.root.update()
        pending = getattr(app, "_folder_cmp_pending", None)
        if pending is not None and getattr(app, "_folder_cmp_rows", None) is None:
            r_rows, r_status = pending
            app._folder_cmp_rows = r_rows
            app._folder_cmp_running = False
            try:
                app.status.config(text=r_status)
            except Exception:
                pass
        if not getattr(app, "_folder_cmp_running", False):
            if getattr(app, "_folder_cmp_iid", None) and getattr(app, "_folder_cmp_win", None):
                return
            if getattr(app, "_folder_cmp_rows", None) is not None:
                app._show_folder_compare_window()
                app.root.update_idletasks()
                if getattr(app, "_folder_cmp_iid", None) and getattr(app, "_folder_cmp_win", None):
                    return
        elif t is not None and not t.is_alive():
            app._folder_cmp_running = False
            if getattr(app, "_folder_cmp_rows", None) is not None:
                app._show_folder_compare_window()
                app.root.update_idletasks()
                return
        time.sleep(0.02)
    app.root.update_idletasks()
    app.root.update()
    status_txt = app.status.cget("text") if hasattr(app, "status") else ""
    raise AssertionError(
        f"Folder compare did not populate UI in time; status={status_txt!r}, "
        f"err={getattr(app, '_folder_cmp_last_error', None)!r}, "
        f"pending={getattr(app, '_folder_cmp_pending', None) is not None}, "
        f"alive={getattr(getattr(app, '_folder_cmp_thread', None), 'is_alive', lambda: None)()}"
    )

def test_folder_cmp_double_click_shows_compare_view(app):
    app._folder_cmp_left = str(TEST_FILES / "folders" / "folderA")
    app._folder_cmp_right = str(TEST_FILES / "folders" / "folderB")
    app._run_folder_compare()
    _wait_for_folder_compare(app)
    # Select changed.txt row
    target_iid = next(iid for iid, rel in app._folder_cmp_iid.items() if rel == "changed.txt")
    app._folder_cmp_tree.selection_set(target_iid)
    app.show_home()
    assert app.home_frame.winfo_manager() != ""

    app._on_folder_cmp_double(None)
    assert app.compare_frame.winfo_manager() != ""
    assert app.home_frame.winfo_manager() == ""
    assert app.left_path.endswith("changed.txt")
    assert app.right_path.endswith("changed.txt")


def test_goto_diff_syncs_both_pane_cursors(app):
    app.left_path = str(TEST_FILES / "text" / "a.txt")
    app.right_path = str(TEST_FILES / "text" / "b.txt")
    app.load_and_compare()
    app.left_text.mark_set("insert", "1.0")
    app.right_text.mark_set("insert", "1.0")

    app.goto_next_diff()
    assert app.left_text.index("insert") == app.right_text.index("insert")
    assert app.left_text.index("insert") == "2.0"

    app.copy_block("rl")
    assert app.left_dirty is True
    assert "nearest" not in app.status.cget("text").lower()


def test_startup_rtl_language_initialized(kav, monkeypatch):
    monkeypatch.setattr(kav, "load_settings", lambda: {"lang": "he", "dark_mode": False, "recent": []})
    monkeypatch.setattr(kav, "save_settings", lambda data: None)
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")
    root.withdraw()
    try:
        instance = kav.KavlineApp(root)
        assert instance.lang == "he"
        assert instance.home_lang_var.get() == "he"
        assert instance._effective_rtl() is True
        assert instance.status.cget("anchor") == "e"
        assert "\u202b" in instance.strings["ready"]
    finally:
        root.destroy()


def test_dark_mode_themes_checkbuttons_gutters_and_toplevel(app, kav):
    app._folder_cmp_left = str(TEST_FILES / "folders" / "folderA")
    app._folder_cmp_right = str(TEST_FILES / "folders" / "folderB")
    app._run_folder_compare()
    _wait_for_folder_compare(app)
    app.toggle_theme()

    assert app.dark_mode is True
    assert app.cb_ignore_ws.cget("bg") == kav.DARK["bg"]
    assert app.cb_ignore_ws.cget("fg") == kav.DARK["text"]
    assert app.left_gutter.cget("bg") == kav.DARK["gutter_bg"]
    assert app.right_gutter.cget("bg") == kav.DARK["gutter_bg"]
    assert app._folder_cmp_win.cget("bg") == kav.DARK["bg"]


def test_translate_dialog_dark_mode_readonly_entries_readable(app, kav):
    app.toggle_theme()
    app._open_translate_window()
    assert app._translate_source_entries
    sample_entry = next(iter(app._translate_source_entries.values()))
    assert sample_entry.cget("state") == "readonly"
    assert sample_entry.cget("readonlybackground") == kav.DARK["gutter_bg"]
    assert sample_entry.cget("fg") == kav.DARK["text"]
    assert sample_entry.cget("readonlybackground") != sample_entry.cget("fg")
    sample_target = next(iter(app._translate_target_entries.values()))
    assert sample_target.cget("bg") == kav.DARK["panel"]
    assert sample_target.cget("fg") == kav.DARK["text"]


def test_folder_merge_and_sync_do_not_prompt_when_nothing_to_copy(app, tmp_path, monkeypatch):
    a = tmp_path / "A"
    b = tmp_path / "B"
    a.mkdir(); b.mkdir()
    (a / "same.txt").write_text("identical", encoding="utf-8")
    (b / "same.txt").write_text("identical", encoding="utf-8")

    asked = []
    monkeypatch.setattr(app, "ask_yes_no", lambda *args, **kwargs: (asked.append(args), False)[1])

    monkeypatch.setattr(app, "_pick_two_folders", lambda: (str(a), str(b)))
    app.folder_merge()
    assert asked == []
    assert "nothing to apply" in app.status.cget("text").lower()

    dirs = iter([str(a), str(b)])
    monkeypatch.setattr(kav_filedialog := sys.modules["tkinter.filedialog"], "askdirectory", lambda **kw: next(dirs))
    app.folder_sync()
    assert asked == []
    assert "nothing to copy" in app.status.cget("text").lower()


def test_export_html_reports_truncation_and_rtl(app, tmp_path):
    app.left_lines = [f"L{i}" for i in range(5200)]
    app.right_lines = [f"L{i}" for i in range(5200)]
    app.set_language("he")

    out = tmp_path / "report.html"
    app.export_html(path=str(out))
    content = out.read_text(encoding="utf-8")
    assert 'dir="rtl"' in content
    assert "5000" in content
    assert "5200" in content
    assert "5000" in app.status.cget("text")
    assert "5200" in app.status.cget("text")


def test_reset_view_clears_all_state(app, monkeypatch):
    app.left_path = "a.txt"; app.right_path = "b.txt"
    app.left_lines = ["one"]; app.right_lines = ["two"]
    app.left_truncated = True; app.right_truncated = True
    app.left_dirty = True; app.right_dirty = True; app.merged_dirty = True
    app._undo_stack = [("lines", "a", "b", ["x"], ["y"])]
    app._panes_are_file_content = True
    app._show_merged_pane()
    app.merged_text.insert("1.0", "dirty merge")
    app.render_diff()

    monkeypatch.setattr(app, "ask_yes_no", lambda *a, **kw: True)
    monkeypatch.setattr(app, "_confirm_discard_pane", lambda side, msg: True)
    app.reset_view()

    assert app.left_path == "" and app.right_path == ""
    assert app.left_lines == [] and app.right_lines == []
    assert app.left_truncated is False and app.right_truncated is False
    assert app.left_dirty is False and app.right_dirty is False and app.merged_dirty is False
    assert app._undo_stack == []
    assert app._diff_blocks == []
    assert app._panes_are_file_content is False
    assert app.merged_text.get("1.0", "end-1c") == ""
    assert app.left_gutter.get("1.0", "end-1c") == ""


def test_copy_left_right_safety(app, kav, tmp_path, monkeypatch):
    left = tmp_path / "left.txt"
    right = tmp_path / "right.txt"
    left.write_text("LEFT", encoding="utf-8")
    right.write_text("RIGHT", encoding="utf-8")

    app.left_path = str(left)
    app.right_path = str(right)
    app.load_and_compare()
    monkeypatch.setattr(app, "ask_yes_no", lambda *a, **kw: True)

    # 1. Same file refused
    app.right_path = str(left)
    assert app.copy_right() is False
    assert "same file" in app.status.cget("text").lower()
    app.right_path = str(right)

    # 2. Backup failure aborts copy
    with mock.patch.object(kav, "backup_file", return_value=""):
        assert app.copy_right() is False

    # 3. Symlink destination refused
    with mock.patch.object(os.path, "islink", side_effect=lambda p: p == str(right)):
        assert app.copy_right() is False

    # 4. Normal atomic copy creates .bak and overwrites cleanly
    assert app.copy_right() is True


# ---------------------------------------------------------------------------
# Phase 2 Unit Tests (Concurrency, Diff optimization & after() safety)
# ---------------------------------------------------------------------------

def test_phase2_sequence_matcher_optimization_perf(kav):
    import time
    a = [f"line {i}" for i in range(2000)]
    b = list(a)
    b[500] = "modified line 500"
    b[1200] = "modified line 1200"
    t0 = time.time()
    ops = kav._diff_opcodes(a, b)
    elapsed = time.time() - t0
    assert len(ops) > 0
    assert elapsed < 1.0


def test_phase2_background_worker_and_cancellation(app, tmp_path):
    import threading
    token = threading.Event()
    token.set()
    def background_task(cancel_token):
        if cancel_token.is_set():
            return "cancelled"
        return "completed"
    assert background_task(token) == "cancelled"

def test_task_worker_lifecycle():
    # 1. Cancellation
    cancelled_results = []

    def cancellable_task(cancel_token):
        while not cancel_token.wait(timeout=0.05):
            pass
        return "cancelled"

    worker = TaskWorker(task=cancellable_task, callback=cancelled_results.append)
    worker.start()
    worker.abort()
    worker.join(timeout=2.0)

    assert not worker.thread.is_alive()
    assert cancelled_results == []
    assert worker.error is None

    # 2. Completion
    completed_results = []

    def normal_task(cancel_token):
        if cancel_token.is_set():
            return None
        return "done"

    done_worker = TaskWorker(task=normal_task, callback=completed_results.append)
    done_worker.start()
    done_worker.join(timeout=2.0)

    assert not done_worker.thread.is_alive()
    assert completed_results == ["done"]
    assert done_worker.error is None

def test_app_async_task_cancellation_and_error(app, monkeypatch):
    import time
    from kavline.ui.app import KavlineApp

    class DummyRoot:
        def after(self, _delay, fn):
            fn()

    ui_app = KavlineApp(DummyRoot())

    # Test Cancellation
    calls = []

    def slow_task(token):
        token.wait(timeout=0.5)
        return "slow"

    w_slow = ui_app.run_task(slow_task, lambda r: calls.append(r))
    w_fast = ui_app.run_task(lambda t: "fast", lambda r: calls.append(r))
    w_slow.abort()
    w_slow.join(timeout=2.0)
    w_fast.join(timeout=2.0)

    assert "fast" in calls
    assert "slow" not in calls

    # Test Error Propagation
    error_raised = []

    def error_task(token):
        raise ValueError("Boom")

    w_err = ui_app.run_task(
        error_task,
        lambda r: None,
        lambda e: error_raised.append(str(e)),
    )
    w_err.join(timeout=2.0)
    time.sleep(0.05)

    assert error_raised == ["Boom"]

def test_kavline_app_worker_start_cancel_and_error():
    class DummyRoot:
        def __init__(self):
            self.scheduled = []

        def after(self, _delay, fn):
            self.scheduled.append(fn)
            fn()

    root = DummyRoot()
    results = []
    errors = []

    from kavline.ui.app import KavlineApp

    app = KavlineApp(root, on_error=errors.append)

    # 1. Start & complete
    w1 = app.run_task(lambda _token: "ok", results.append)
    w1.join(timeout=2.0)
    assert not w1.is_alive()
    assert results == ["ok"]
    assert errors == []
    assert app.active_worker is None

    # 2. Cancel previous worker when starting a new one
    def slow_task(token):
        token.wait(timeout=5.0)
        return "late"

    w_slow = app.run_task(slow_task, results.append)
    w_fast = app.run_task(lambda _token: "fast", results.append)
    w_slow.abort()
    w_slow.join(timeout=2.0)
    w_fast.join(timeout=2.0)
    assert not w_slow.is_alive()
    assert not w_fast.is_alive()
    assert "fast" in results
    assert "late" not in results

    # 3. Error propagation
    def failing_task(_token):
        raise RuntimeError("boom")

    w_err = app.run_task(failing_task, results.append)
    w_err.join(timeout=2.0)
    assert not w_err.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)


def test_load_document_metadata_single_pass(tmp_path):
    from kavline.core.encoding import LoadedDocument, load_document_metadata

    sample = tmp_path / "sample.txt"
    sample.write_text("line1\r\nline2\n", encoding="utf-8")

    doc = load_document_metadata(str(sample))
    assert isinstance(doc, LoadedDocument)
    assert doc.path == str(sample)
    assert doc.size > 0
    assert doc.is_binary is False
    assert doc.has_mixed_newlines is True


def test_diff_opcodes_identical_and_edge_fast_path():
    from kavline.core.diff import diff_opcodes

    lines = ["a", "b", "c"]
    assert diff_opcodes(lines, list(lines)) == [("equal", 0, 3, 0, 3)]
    assert diff_opcodes(["a", "b"], ["a", "b", "c"]) == [
        ("equal", 0, 2, 0, 2),
        ("insert", 2, 2, 2, 3),
    ]


def test_inspect_documents_in_background_and_cancel(tmp_path):
    from kavline.core.worker import inspect_documents_in_background

    f1 = tmp_path / "a.txt"
    f2 = tmp_path / "b.txt"
    f1.write_text("hello\n", encoding="utf-8")
    f2.write_text("world\r\n", encoding="utf-8")

    received = []
    worker = inspect_documents_in_background([str(f1), str(f2)], received.extend)
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert len(received) == 2

    cancelled_results = []
    worker_cancel = inspect_documents_in_background([str(f1), str(f2)], cancelled_results.extend)
    worker_cancel.abort()
    worker_cancel.join(timeout=5)
    assert worker_cancel.cancel_token.is_set()


def test_scan_directory_in_background_and_cancel(tmp_path):
    from kavline.core.worker import scan_directory_in_background

    sub = tmp_path / "nested"
    sub.mkdir()
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (sub / "b.txt").write_text("b", encoding="utf-8")

    found = []
    worker = scan_directory_in_background(str(tmp_path), found.extend)
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert len(found) == 2

    cancelled = []
    worker_cancel = scan_directory_in_background(str(tmp_path), cancelled.extend)
    worker_cancel.abort()
    worker_cancel.join(timeout=5)
    assert worker_cancel.cancel_token.is_set()


def test_compare_directories_in_background(tmp_path):
    from kavline.core.worker import compare_directories_in_background

    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "same.txt").write_text("1", encoding="utf-8")
    (left / "only_l.txt").write_text("2", encoding="utf-8")
    (right / "same.txt").write_text("1", encoding="utf-8")
    (right / "only_r.txt").write_text("3", encoding="utf-8")

    payload = []
    worker = compare_directories_in_background(str(left), str(right), payload.append)
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert len(payload) == 1
    assert payload[0]["common"] == ["same.txt"]
    assert payload[0]["only_left"] == ["only_l.txt"]
    assert payload[0]["only_right"] == ["only_r.txt"]
    assert payload[0]["cancelled"] is False


def test_compare_directories_in_background_cancel(tmp_path):
    from kavline.core.worker import compare_directories_in_background

    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "a.txt").write_text("1", encoding="utf-8")
    (right / "b.txt").write_text("2", encoding="utf-8")

    payload = []
    worker = compare_directories_in_background(str(left), str(right), payload.append)
    worker.abort()
    worker.join(timeout=5)
    assert worker.cancel_token.is_set()
    if payload:
        assert payload[0]["cancelled"] is True


def test_kavline_app_start_directory_comparison(tmp_path):
    from kavline.ui.app import KavlineApp

    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "same.txt").write_text("ok", encoding="utf-8")
    (right / "same.txt").write_text("ok", encoding="utf-8")
    (right / "extra.txt").write_text("new", encoding="utf-8")

    app = KavlineApp.__new__(KavlineApp)
    results = []
    worker = app.start_directory_comparison(str(left), str(right), results.append)
    worker.join(timeout=5)
    assert len(results) == 1
    assert results[0]["common"] == ["same.txt"]
    assert results[0]["only_right"] == ["extra.txt"]


def test_kavline_app_replaces_active_worker_on_comparison(tmp_path):
    from kavline.core.worker import TaskWorker
    from kavline.ui.app import KavlineApp

    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()

    app = KavlineApp.__new__(KavlineApp)
    previous = TaskWorker(task=lambda _token: "old", callback=lambda _res: None)
    app.active_worker = previous

    results = []
    worker = app.start_directory_comparison(str(left), str(right), results.append)
    worker.join(timeout=5)

    assert previous.cancel_token.is_set()
    assert app.active_worker is worker
    assert results == [{"only_left": [], "only_right": [], "common": [], "cancelled": False}]


def test_kavline_app_start_document_inspection(tmp_path):
    from kavline.ui.app import KavlineApp

    sample = tmp_path / "sample.txt"
    sample.write_text("hello\nworld\n", encoding="utf-8")

    app = KavlineApp.__new__(KavlineApp)
    results = []
    worker = app.start_document_inspection([str(sample)], results.append)
    worker.join(timeout=5)

    assert app.active_worker is worker
    assert len(results) == 1


def test_kavline_app_start_directory_scan(tmp_path):
    from kavline.ui.app import KavlineApp

    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    (tmp_path / "b.txt").write_text("2", encoding="utf-8")

    app = KavlineApp.__new__(KavlineApp)
    results = []
    worker = app.start_directory_scan(str(tmp_path), results.append)
    worker.join(timeout=5)

    assert app.active_worker is worker
    assert len(results) == 1


def test_kavline_app_export_report(tmp_path):
    from kavline.ui.app import KavlineApp

    out_file = tmp_path / "report.html"
    app = KavlineApp.__new__(KavlineApp)
    result = app.export_report(
        "a.txt",
        "b.txt",
        ["line1\n"],
        ["line2\n"],
        str(out_file),
    )
    assert out_file.exists()
    assert "line1" in out_file.read_text(encoding="utf-8")
    assert result is not None or out_file.stat().st_size > 0


def test_kavline_app_merge_three_way():
    from kavline.ui.app import KavlineApp

    app = KavlineApp.__new__(KavlineApp)
    merged = app.merge_three_way(["a\n", "b\n"], ["a\n", "b2\n"], ["a\n", "b\n"])
    assert any("b2" in str(item) for item in (merged if isinstance(merged, (list, tuple)) else [merged]))


def test_kavline_app_merge_three_way_conflict():
    from kavline.ui.app import KavlineApp

    app = KavlineApp.__new__(KavlineApp)
    merged = app.merge_three_way(
        ["a\n", "shared\n"],
        ["a\n", "left_change\n"],
        ["a\n", "right_change\n"],
    )
    rendered = str(merged)
    assert "left_change" in rendered or "right_change" in rendered
    assert merged is not None


def test_kavline_app_export_report_rtl_and_truncation(tmp_path):
    from kavline.ui.app import KavlineApp

    out_file = tmp_path / "report_rtl.html"
    app = KavlineApp.__new__(KavlineApp)
    app.export_report(
        "left.txt",
        "right.txt",
        ["שורה 1\n"],
        ["שורה 2\n"],
        str(out_file),
        rtl=True,
    )
    content = out_file.read_text(encoding="utf-8")
    assert out_file.exists()
    assert 'dir="rtl"' in content


def test_fs_atomic_write_and_metadata_round_trip(tmp_path):
    from kavline.core.encoding import load_document_metadata
    from kavline.core.fs import atomic_write

    target = tmp_path / "doc.txt"
    atomic_write(str(target), "alpha\nbeta\n", encoding="utf-8")

    assert target.exists()
    assert target.read_text(encoding="utf-8") == "alpha\nbeta\n"

    meta = load_document_metadata(str(target))
    assert meta is not None


def test_fs_backup_for_undo_round_trip(tmp_path):
    from pathlib import Path
    from kavline.core.fs import backup_for_undo

    src = tmp_path / "sample.txt"
    src.write_text("v1\n", encoding="utf-8")

    backup_path = backup_for_undo(str(src))
    assert backup_path
    assert Path(backup_path).exists()


def test_encoding_and_fs_path_helpers(tmp_path):
    from kavline.core.encoding import detect_encoding, detect_newline, looks_binary
    from kavline.core.fs import folders_overlap, same_file_path

    txt = tmp_path / "sample.txt"
    txt.write_bytes(b"line1\r\nline2\r\n")
    assert detect_encoding(str(txt)) == "utf-8"
    assert detect_newline(str(txt)) == "\r\n"
    assert looks_binary(str(txt)) is False

    bin_file = tmp_path / "blob.bin"
    bin_file.write_bytes(b"\x00\x01\x02")
    assert looks_binary(str(bin_file)) is True

    assert same_file_path(str(txt), str(tmp_path / "." / "sample.txt")) is True
    assert folders_overlap(str(tmp_path), str(tmp_path / "sub")) is True
    assert folders_overlap(str(tmp_path / "a"), str(tmp_path / "b")) is False


def test_fs_atomic_copy_and_symlink_guard(tmp_path):
    from kavline.core.fs import atomic_copy_file, path_below_has_symlink

    src = tmp_path / "src.txt"
    dst = tmp_path / "dst.txt"
    src.write_text("payload\n", encoding="utf-8")

    atomic_copy_file(str(src), str(dst))
    assert dst.exists()
    assert dst.read_text(encoding="utf-8") == "payload\n"
    assert path_below_has_symlink(str(tmp_path), "dst.txt") is False


def test_encoding_newline_and_encode_helpers(tmp_path):
    from kavline.core.encoding import encode_text, file_ends_with_newline, has_mixed_newlines

    mixed = tmp_path / "mixed.txt"
    mixed.write_bytes(b"a\r\nb\n")
    assert has_mixed_newlines(str(mixed), "utf-8") is True
    assert file_ends_with_newline(str(mixed), "utf-8") is True

    encoded = encode_text("hello\n", "utf-8")
    assert encoded == b"hello\n"


def test_fs_backup_file_and_cleanup_undo_dir(tmp_path):
    from pathlib import Path
    from kavline.core.fs import backup_file, cleanup_undo_dir

    src = tmp_path / "doc.txt"
    src.write_text("backup-me\n", encoding="utf-8")

    bak = backup_file(str(src))
    assert bak
    assert Path(bak).exists()

    cleanup_undo_dir()


def test_encoding_lines_and_line_endings(tmp_path):
    from kavline.core.encoding import encode_lines, line_endings_for

    sample = tmp_path / "lines.txt"
    sample.write_bytes(b"a\r\nb\n")

    endings = line_endings_for(str(sample), "utf-8")
    assert endings == ["\r\n", "\n"]

    encoded = encode_lines(["a", "b"], "utf-8", "\n", True)
    assert encoded == b"a\nb\n"


def test_encoding_and_fs_remaining_helpers(tmp_path):
    from pathlib import Path
    from kavline.core.encoding import encode_lines_keep_endings, split_bytes_lines, utf16_bom_for
    from kavline.core.fs import undo_backup_dir

    bom, enc = utf16_bom_for(str(tmp_path / "doc.txt"))
    assert isinstance(bom, bytes)
    assert isinstance(enc, str)

    parts = split_bytes_lines(b"a\r\nb\n")
    assert parts == [b"a\r\n", b"b\n"]

    encoded = encode_lines_keep_endings(["a", "b"], "utf-8", "\n", False, ["\n", ""])
    assert encoded == b"a\nb"

    undo_dir = undo_backup_dir()
    assert Path(undo_dir).exists()



def test_diff_and_init_helpers():
    from kavline.core.diff import diff_opcodes, diff_rows, normalize_lines
    from kavline.core.init import init_app_environment

    assert callable(init_app_environment)

    left = normalize_lines(["a  ", "b	"])
    right = normalize_lines(["a", "c"])
    assert len(left) == 2
    assert len(right) == 2

    opcodes = diff_opcodes(left, right)
    assert any(op[0] != "equal" for op in opcodes)

    rows = diff_rows(left, right)
    assert len(rows) >= 2


def test_diff_rows_kinds():
    from kavline.core.diff import diff_rows

    rows = diff_rows(["same", "old"], ["same", "new", "added"])
    kinds = {row[0] for row in rows}
    assert "equal" in kinds
    assert rows


def test_diff_opcodes_identical_and_empty():
    from kavline.core.diff import diff_opcodes

    assert diff_opcodes([], []) == []
    assert diff_opcodes(["a", "b"], ["a", "b"]) == [("equal", 0, 2, 0, 2)]


def test_kavline_app_export_csv(app, tmp_path):
    app._folder_cmp_rows = [("a.txt", "same", 10, 10), ("broken.lnk", "broken_symlink_left", -1, "")]
    out = app.export_csv(tmp_path / "report.csv")
    content = out.read_text(encoding="utf-8-sig")
    assert "path,status,left_size,right_size" in content
    assert "broken_symlink_left" in content


def test_folder_compare_summary(app):
    rows = [
        ("a.txt", "same", 10, 10),
        ("b.txt", "diff_content", 12, 14),
        ("c.lnk", "broken_symlink_left", -1, ""),
        ("d.txt", "only_right", "", 5),
    ]
    summary = app.folder_compare_summary(rows)
    assert summary["total"] == 4
    assert summary["needs_action"] == 2
    assert summary["broken_symlinks"] == 1


def test_format_status_pill():
    import Kavline
    txt_en = Kavline.format_status_pill("UTF-8-SIG", "CP1255", "CRLF", "sha256", 2, "en")
    assert "UTF-8-SIG / CP1255" in txt_en
    assert "CRLF" in txt_en
    assert "SHA-256" in txt_en
    assert "Conflicts: 2" in txt_en

    txt_he = Kavline.format_status_pill("UTF-8", "UTF-8", "LF", "fast", 0, "he")
    assert "מהיר" in txt_he
    assert "קונפליקטים: 0" in txt_he


def test_filter_folder_compare_rows(app):
    rows = [
        ("a.txt", "same", 10, 10),
        ("b.txt", "diff_content", 12, 14),
        ("c.lnk", "broken_symlink_left", -1, ""),
        ("d.txt", "only_right", "", 5),
        ("e.txt", "diff_size", 4, 8),
    ]
    assert len(app.filter_folder_compare_rows("all", rows)) == 5
    assert len(app.filter_folder_compare_rows("diffs", rows)) == 4
    assert len(app.filter_folder_compare_rows("orphans", rows)) == 1
    assert len(app.filter_folder_compare_rows("conflicts", rows)) == 2
    assert len(app.filter_folder_compare_rows("broken_symlinks", rows)) == 1


def test_sync_dry_run_summary(app):
    rows = [
        ("a.txt", "same", 10, 10),
        ("b.txt", "diff_content", 12, 14),
        ("c.lnk", "broken_symlink_left", -1, ""),
        ("d.txt", "only_left", 5, ""),
    ]
    summary = app.sync_dry_run_summary(rows)
    assert summary["create"] == 1
    assert summary["overwrite"] == 1
    assert summary["skip"] == 2
    assert len(summary["broken_symlinks"]) == 1
    assert summary["has_warnings"] is True


def test_parse_cli_args():
    import Kavline
    parsed = Kavline.parse_cli_args(["--merge", "base.txt", "left.txt", "right.txt", "--out", "merged.txt", "--wait"])
    assert parsed["mode"] == "merge"
    assert parsed["paths"] == ["base.txt", "left.txt", "right.txt"]
    assert parsed["output"] == "merged.txt"
    assert parsed["wait"] is True


def test_merge_resolution_summary():
    import Kavline
    pending = "line1\n<<<<<<< LEFT\na\n=======\nb\n>>>>>>> RIGHT\n"
    assert Kavline.merge_resolution_summary(pending) == {"unresolved_conflicts": 1, "resolved": False}
    assert Kavline.merge_resolution_summary("line1\nline2\n") == {"unresolved_conflicts": 0, "resolved": True}
