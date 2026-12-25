Ran list workspace files and Python environment
Ran parse Kavline.py AST outline · Exited with code 1
Analyzed Make-Test-Files.py:L1-117
Analyzed He.json:L1-107
Analyzed check_fix.py:L1-16
Analyzed make_test.py:L1-7

Error: API error (attempt 1): transport error (Unavailable, HTTP 503): No capacity available for model gemini-helium-high on the server: UNAVAILABLE (code 503): No capacity available for model gemini-helium-high on the server (Error ID: 1b29a9ba-20b0-4012-9b14-4687ce57b429-12-2010)

Error: API error (attempt 2): transport error (Unavailable, HTTP 503): No capacity available for model gemini-helium-high on the server: UNAVAILABLE (code 503): No capacity available for model gemini-helium-high on the server (Error ID: 1b29a9ba-20b0-4012-9b14-4687ce57b429-13-2010)

Ran outline Kavline.py AST structure
Analyzed Kavline.py:L1-180
Analyzed Kavline.py:L1720-2500
Analyzed Kavline.py:L2501-3250
Analyzed Kavline.py:L3251-4000
Analyzed Kavline.py:L4001-4377
Analyzed Kavline.py:L2980-3250
Analyzed Kavline.py:L3905-4005
Analyzed Kavline.py:L145-270
Ran check dependencies and run smoke tests
Ran run headless UI test and benchmarks

Error: API error (attempt 1): transport error (Unavailable, HTTP 503): No capacity available for model gemini-helium-high on the server: UNAVAILABLE (code 503): No capacity available for model gemini-helium-high on the server (Error ID: 1b29a9ba-20b0-4012-9b14-4687ce57b429-34-2010)

Error: API error (attempt 2): transport error (Unavailable, HTTP 503): No capacity available for model gemini-helium-high on the server: UNAVAILABLE (code 503): No capacity available for model gemini-helium-high on the server (Error ID: 1b29a9ba-20b0-4012-9b14-4687ce57b429-35-2010)

Ran verify runtime UI behaviors and edge cases

I have completed the read-only audit of `d:\SOFTWARE\Kavline`. **No workspace files were modified.**

---

### 1. Workspace & Architecture Map

The entire application lives in a single 4,377-line (397 KB) file: [Kavline.py](file:///d:/SOFTWARE/Kavline/Kavline.py), with no `.git` repository, `pyproject.toml`, `requirements.txt`, or automated test suite.

**Workspace files**
- [Kavline.py](file:///d:/SOFTWARE/Kavline/Kavline.py) — monolithic app (i18n, extractors, diff/merge engine, filesystem ops, Tkinter GUI).
- [locales/He.json](file:///d:/SOFTWARE/Kavline/locales/He.json) — partial Hebrew override file (105 keys).
- [Make-Test-Files.py](file:///d:/SOFTWARE/Kavline/Make-Test-Files.py) — generates sample fixtures under `test_files/`.
- [test_files/check_fix.py](file:///d:/SOFTWARE/Kavline/test_files/check_fix.py) & [test_files/make_test.py](file:///d:/SOFTWARE/Kavline/test_files/make_test.py) — ad-hoc encoding check scripts (`check_fix.py` still expects 4,304 lines).
- Brand assets: `kavline.ico`, `kavline_icon.png`, `kavline_logo.png`.

**UI framework & layout**
- **Tkinter / ttk** (no external UI framework), with optional `tkinterdnd2` drag-and-drop at [Kavline.py](file:///d:/SOFTWARE/Kavline/Kavline.py#L4353-L4377).
- Single controller class `KavlineApp` (1,854 lines, [Kavline.py](file:///d:/SOFTWARE/Kavline/Kavline.py#L2499-L4352)) managing:
  - Home Workspace (sidebar filters, language popup menu, theme toggle, recent list, 12 workflow cards).
  - Shared Compare view (toolbar + dual `tk.Text` panes + gutters + optional 3rd editable Merge pane + optional single-file Text Edit frame).
  - Separate `tk.Toplevel` windows for Folder Compare (`ttk.Treeview`), Translate editor, Registry Compare, Merge Rule prompt, and custom RTL-aware dialogs.

**Internal modules inside `Kavline.py`**

| Line range | Responsibility |
| --- | --- |
| [L1–L127](file:///d:/SOFTWARE/Kavline/Kavline.py#L1-L127) | Imports, `%LOCALAPPDATA%\Kavline` setup, root `logging.basicConfig`, undo backups, `.bak` backup, atomic writes, newline detection, settings JSON. |
| [L128–L1728](file:///d:/SOFTWARE/Kavline/Kavline.py#L128-L1728) | Limits/themes (`LIGHT`/`DARK`), 9-language `LOCALES` + 6 merged string dicts (~1,600 lines, 36% of file). |
| [L1729–L1814](file:///d:/SOFTWARE/Kavline/Kavline.py#L1729-L1814) | BiDi wrapper (`_bidi_wrap`), `load_locale`, full-file `detect_encoding` (`utf-8-sig`, `utf-16`, `utf-8`, `cp1255` vs `cp1252`). |
| [L1815–L2287](file:///d:/SOFTWARE/Kavline/Kavline.py#L1815-L2287) | Format extractors (DOCX, ODT, XLSX, PDF, MP3 ID3v1/v2, Image metadata, Hex dump), binary sniffing, UTF-16 BOM & per-line ending helpers. |
| [L2288–L2498](file:///d:/SOFTWARE/Kavline/Kavline.py#L2288-L2498) | `detect_viewer`, `load_text_lazy`, `scan_folder_fast`, symlink/overlap guards, streaming MD5 (`file_hash_lazy`), `_diff_opcodes`, `_three_way_merge`, Windows PE `_file_version_info`. |
| [L2499–L4352](file:///d:/SOFTWARE/Kavline/Kavline.py#L2499-L4352) | `KavlineApp` UI + orchestration (comparison, merge/sync, text editor, registry, version, i18n/RTL, undo, HTML export). |

**Diff & merge logic**
- **2-way diff** ([_diff_opcodes](file:///d:/SOFTWARE/Kavline/Kavline.py#L2408-L2421)): strips matching prefix/suffix, then calls `difflib.SequenceMatcher(..., autojunk=False)`. Line-level only (no intra-line / character diff or syntax highlighting).
- **3-way merge** ([_three_way_merge](file:///d:/SOFTWARE/Kavline/Kavline.py#L2430-L2464)): runs `_diff_opcodes(base, left)` and `_diff_opcodes(base, right)`, groups intersecting intervals, applies non-overlapping edits, emits `<<<<<<< LEFT / ======= / >>>>>>> RIGHT` markers on conflicts.
- **Folder compare / merge / sync**: iterative `os.scandir` skipping `IGNORED_DIRS`, compares by size, then full streaming MD5 (50 MB cap in Folder Compare; uncapped in Merge/Sync).

---

### 2. Baseline Check & Dependencies

- **Python**: `3.15.2` (system environment; no `.venv`).
- **Syntax / compile**: `py_compile` passed.
- **Headless startup**: `KavlineApp` instantiated cleanly in **1,347.6 ms**; sample extractors on `test_files/` (`txt`, `cp1255`, `csv`, `xlsx`, `docx`, `odt`, `pdf`, `bin`, `png`), 3-way merge, and folder scan all passed.

| Package | Status | Impact |
| --- | --- | --- |
| `tkinter` | Installed (stdlib) | Core GUI works. |
| `python-bidi` `0.6.12` | Installed | **Unused** — [L134](file:///d:/SOFTWARE/Kavline/Kavline.py#L134) explicitly skips it. |
| `Pillow` (`PIL`) | **Missing** | Image dimensions/color & pixel diff skipped. |
| `pypdf` / `PyPDF2` | **Missing** | Falls back to raw regex PDF parser (weak on compressed/ToUnicode/Hebrew PDFs). |
| `tkinterdnd2` | **Missing** | Drag-and-drop silently disabled. |

*Note*: Importing [Kavline.py](file:///d:/SOFTWARE/Kavline/Kavline.py#L15-L34) has side effects (creates `%LOCALAPPDATA%\Kavline` and configures root logging at import time).

---

### 3. Confirmed Bugs, Bottlenecks & Coupling

#### Bugs (verified during audit/runtime checks)
1. **Folder Compare double-click jumps back to Home** ([_on_folder_cmp_double](file:///d:/SOFTWARE/Kavline/Kavline.py#L4134-L4145)): calls `self.goto_section("compare")`, which calls `show_home()`. Verified: `compare_frame` is unmapped and `home_frame` is shown right after loading the pair.
2. **Stale right-pane cursor after `Next/Prev Diff`** ([_goto_diff](file:///d:/SOFTWARE/Kavline/Kavline.py#L3806-L3822)): only moves `insert` on `left_text`. After `goto_next_diff()`, `left insert = 2.0` while `right insert = 1.0`, so `← Copy Block` copies the "nearest" block instead of treating the cursor as on the active diff.
3. **Dark mode leaves Checkbuttons bright & overwrites gutter colors** ([apply_theme](file:///d:/SOFTWARE/Kavline/Kavline.py#L3200-L3246)): `walk()` skips `Checkbutton` (verified `cb_ignore_ws` stays `SystemButtonFace` / `SystemWindowText` in dark mode), skips `Toplevel` windows (Folder Compare, Translate), and overwrites `left_gutter`/`right_gutter` bg `#F3F4F6` with `#FFFFFF`.
4. **Saved RTL language & `home_lang_var` mismatch on startup** ([__init__](file:///d:/SOFTWARE/Kavline/Kavline.py#L2500-L2515), [build_ui](file:///d:/SOFTWARE/Kavline/Kavline.py#L2612)): loads `self.lang` directly with `load_locale()` (skipping `_bidi_wrap` and `_apply_direction()`), and hardcodes `home_lang_var = "en"`.
5. **Hebrew locale case & override drift** ([load_locale](file:///d:/SOFTWARE/Kavline/Kavline.py#L1766-L1774), [locales/He.json](file:///d:/SOFTWARE/Kavline/locales/He.json)): filename is `He.json` (fails on case-sensitive OSes looking for `he.json`) and overrides 17 built-in Hebrew keys with older wording (e.g., `footer` still advertises 100MB/100K limits; `about_text` omits the GitHub URL).
6. **Zero-file confirmation prompts in Merge/Sync** ([folder_merge](file:///d:/SOFTWARE/Kavline/Kavline.py#L2833-L2872), [folder_sync](file:///d:/SOFTWARE/Kavline/Kavline.py#L2893-L2941)): still prompts to copy when `0` files have changes (even though `merge_nothing_to_apply` / `sync_nothing` strings exist).
7. **Silent HTML export truncation** ([export_html](file:///d:/SOFTWARE/Kavline/Kavline.py#L4328-L4352)): silently slices `rows[:5000]` without notifying the user or honoring RTL.
8. **`reset_view` leaves stale state** ([reset_view](file:///d:/SOFTWARE/Kavline/Kavline.py#L4313-L4327)): does not check dirty flags, clear `*_dirty` / `*_truncated` / `_undo_stack` / `merged_text`, or reset comparison flags properly.
9. **Wrapped scroll sync & line numbers** ([_left_yscroll](file:///d:/SOFTWARE/Kavline/Kavline.py#L3162-L3181), [_update_gutters](file:///d:/SOFTWARE/Kavline/Kavline.py#L3798-L3805)): gutters show display row numbers `1..N` (including filler rows) instead of real file line numbers, and fractional `yview_moveto` drifts when Wrap is enabled.
10. **Copy safety gaps** ([copy_left](file:///d:/SOFTWARE/Kavline/Kavline.py#L4020-L4034), [copy_right](file:///d:/SOFTWARE/Kavline/Kavline.py#L4035-L4044)): ignores `backup_file()` return value, uses `shutil.copy2` directly instead of atomic replace, skips symlink checks on single-file copy, and [backup_file](file:///d:/SOFTWARE/Kavline/Kavline.py#L50-L60) keeps `_BACKED_UP` permanently per run.
11. **`LOCALES` corruption workaround** ([L135–L145](file:///d:/SOFTWARE/Kavline/Kavline.py#L135-L145), [L1726–L1727](file:///d:/SOFTWARE/Kavline/Kavline.py#L1726-L1727)): 100 spilled top-level keys are deleted at runtime, and `"undo"` is duplicated inside all 9 language dicts. Also, `load_locale` cannot load exported JSON files from the Translate window (`{"code": ..., "strings": {...}}`).
12. **Data-model pollution for image compare** ([load_and_compare](file:///d:/SOFTWARE/Kavline/Kavline.py#L3726-L3738)): appends `[Pixel compare on ...]` text directly into `left_lines`/`right_lines`.

#### Performance Bottlenecks (measured)
| Operation | Measured | Root Cause |
| --- | --- | --- |
| `_diff_opcodes` (5K lines, 50% modified) | **1,864 ms** | `difflib.SequenceMatcher(..., autojunk=False)` is O(n²–n³) on large modified files and runs synchronously on the UI thread (3 scattered edits took 7.8 ms). |
| `load_text_lazy` (10.1 MB UTF-8) | **966.8 ms** | Regex `_split_bytes_lines` runs on every line across all 340K lines (even though only 20K are shown). |
| Redundant full-file reads on open | **+30–40 ms/10 MB** (scales linearly) | `load_and_compare` runs `load_text_lazy`, `detect_encoding`, `detect_newline` (re-calls `detect_encoding`), `_file_ends_with_newline`, and `_line_endings_for` — even on binary/DOCX/PDF/image files! |
| Folder Compare / Merge / Sync | Blocks UI ("Not Responding") | `scan_folder_fast` + sequential MD5 hashing run on the Tkinter main thread with no progress bar or cancel support. |
| `render_diff` tagging | Slow on big diffs | Calls `tag_add` in a Python loop per line instead of coalescing adjacent ranges. |
| `_undo_stack` memory | Potential GBs | Stores up to 50 full copies of `list(left_lines)` + `list(right_lines)` ([L3992–L3995](file:///d:/SOFTWARE/Kavline/Kavline.py#L3992-L3995)). |

#### Tight Coupling (UI ↔ Business Logic)
- **No headless service layer**: `folder_merge`, `folder_sync`, `_run_folder_compare`, `load_and_compare`, `save_side`, `edit_save`, `export_html`, and `version_compare` mix dialogs (`filedialog`, `ask_yes_no`), `self.status.config`, `self.root.update()`, and business logic.
- **Duplicated logic**: diff normalization (`ignore_ws`/`ignore_case`) is duplicated in `render_diff` and `export_html`; save/encoding/newline validation is duplicated across `save_side`, `edit_save`, and `save_merged`; MD5/compare loops are duplicated across `_run_folder_compare`, `folder_merge`, and `folder_sync`.
- **Single giant file**: ~1,600 lines of translation literals sit directly in the executable module.

---

### 4. Prioritized Refactoring & Feature Roadmap

#### Phase 0 — Safety Net & Quick Fixes (Low risk, high value)
1. Initialize **Git** and add `pyproject.toml` / `requirements-optional.txt` (`Pillow`, `pypdf`, `tkinterdnd2`; remove unused `python-bidi`).
2. Add a small `pytest` suite covering encoding detection, line endings, extractors, `_diff_opcodes`, `_three_way_merge`, and folder scan/merge safety (using `Make-Test-Files.py` scenarios).
3. Fix the high-impact bugs right away:
   - `_on_folder_cmp_double` opening Compare view instead of Home.
   - `_goto_diff` updating both `left_text` and `right_text` `insert` cursors.
   - Startup language/RTL initialization (`home_lang_var`, `_bidi_wrap`, `_apply_direction`).
   - Dark-mode theming for `Checkbutton`, `Toplevel`, and gutters.
   - Rename `locales/He.json` → `he.json` and reconcile the 17 outdated overrides.
   - Block 0-file merge/sync prompts, notify on truncated HTML export, fix `reset_view` state reset, and enforce atomic single-file copies with symlink & backup checks.

#### Phase 1 — Clean Architecture (Decouple Engine from UI)
Split [Kavline.py](file:///d:/SOFTWARE/Kavline/Kavline.py) into a focused package (`kavline/` + thin launcher `Kavline.py`):
- `kavline/core/`: `encoding.py`, `fs.py` (atomic write, backups, symlink/overlap guards), `diff.py`, `merge.py`, `folders.py` (scan/compare/plan merge & sync), `extractors/` (docx, odt, xlsx, pdf, mp3, image, hex), `export.py` (HTML report), `settings.py`.
- `kavline/i18n/`: clean JSON locale files (fixing the spilled `LOCALES` keys and duplicate `"undo"`), loader supporting Translate exports, BiDi helpers.
- `kavline/ui/`: `theme.py`, `dialogs.py`, `home_view.py`, `compare_view.py`, `merge_view.py`, `edit_view.py`, `folder_view.py`, `translate_window.py`, `app.py`.
- Remove import-time side effects (initialize logging/AppData inside `main()`).

#### Phase 2 — Performance for Large Files & Folders
1. **Single-pass file loading**: detect encoding/binary/newline once and return a `LoadedDocument` object; skip text encoding/line-ending scans for binary/container formats; replace per-line regex `_split_bytes_lines` with fast chunked scanning + stop reading after preview cap when only previewing (with on-demand full load/count).
2. **Faster diff engine**: evaluate patience/histogram diff or fast LCS / chunked diff (or optional `diff-match-patch` / C-backed library while staying 100% offline), plus coalesce adjacent Tk tags and render incrementally.
3. **Background workers**: move folder scan, MD5 hashing, diffing, and large file loading to worker threads with a queue/cancel token and progress bar in the UI.
4. **Compact undo stack**: store delta/block patches instead of 50 full-file list snapshots.
5. **Fast folder comparison**: add quick-compare mode (size + mtime) alongside content-hash mode, skip `.bak` inside `scan_folder_fast`, and use a bounded thread pool for hashing same-size files.

#### Phase 3 — Beyond Compare–Style Features
1. **Intra-line (character/word) diff highlighting** inside modified lines + real file line numbers in gutters.
2. **Interactive 3-way merge**: per-hunk Accept Left / Accept Right / Both / Edit buttons, conflict counter & Prev/Next Conflict navigation, and syntax-colored conflict markers.
3. **Enhanced Folder Compare**: tree hierarchy (expand/collapse), delete/copy/sync actions directly from the table, filters (modified/orphan/same/regex), and exportable folder report.
4. **Syntax highlighting & editor ergonomics**: optional offline lexer (e.g., Pygments or lightweight regex tokenizer), Find Next/Prev with regex/case toggles, keyboard shortcuts (`Ctrl+O`, `Ctrl+S`, `Ctrl+Z`, `Ctrl+F`, `F3`, `F7`/`F8`).
5. **True visual image compare** (side-by-side canvas + highlighted diff overlay when Pillow is installed) and structured **table grid view** for CSV/XLSX.

---

### How would you like to proceed?

Please confirm which scope you want to start with (for example: **Phase 0 only**, **Phase 0 + Phase 1 refactoring**, or **specific bug fixes / features first**), and whether you want me to initialize Git before making edits. I will wait for your approval before modifying any files.