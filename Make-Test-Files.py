# make_test_files.py - creates test files for checking every Kavline option.
# Run:  python make_test_files.py
# Creates a "test_files" folder next to this script. Delete it when done.
import os, zipfile, zlib, struct, shutil

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_files")
if os.path.exists(ROOT): shutil.rmtree(ROOT)
os.makedirs(ROOT)

def _mkdir(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)

def w(path, text, enc="utf-8"):
    _mkdir(path)
    with open(path, "w", encoding=enc, newline="\n") as f: f.write(text)

def png(path, width, height, rgb):
    _mkdir(path)
    def chunk(typ, data):
        c = struct.pack(">I", len(data)) + typ + data
        return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    with open(path, "wb") as f: f.write(data)

def docx(path, lines):
    _mkdir(path)
    body = "".join(f"<w:p><w:r><w:t>{l}</w:t></w:r></w:p>" for l in lines)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '</Types>')
    with open(path, "wb") as f:
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("[Content_Types].xml", ct); z.writestr("word/document.xml", doc)

def pdf(path, text):
    _mkdir(path)
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
    stream = f"BT /F1 24 Tf 100 700 Td ({text}) Tj ET".encode("latin-1", "replace")
    objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"; offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out); n = len(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % n
    for off in offsets: out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (n, xref)
    with open(path, "wb") as f: f.write(out)

# --- 1. Compare Files: text ---
w(f"{ROOT}/text/a.txt", "Line one\nLine two\nLine three - will change\nLine four\nLine five\n")
w(f"{ROOT}/text/b.txt", "Line one\nLine two CHANGED\nLine three - will change\nLine four\nLine six - new line\n")
w(f"{ROOT}/text/empty.txt", "")
w(f"{ROOT}/text/hebrew.txt", "שלום עולם\nשורה שנייה\nשורה שלישית - תשתנה\n")

# --- 2. Compare Folders ---
for side, changed in (("folderA", "version A"), ("folderB", "version B")):
    d = f"{ROOT}/folders/{side}"
    w(f"{d}/same.txt", "identical content\n")
    w(f"{d}/changed.txt", f"this file is {changed}\n")
    w(f"{d}/sub/nested.txt", "nested file, same in both\n")
w(f"{ROOT}/folders/folderA/only_in_A.txt", "exists only in A\n")
w(f"{ROOT}/folders/folderB/only_in_B.txt", "exists only in B\n")

# --- 3. Compare Tables ---
w(f"{ROOT}/tables/a.csv", "Name,Age,City\nDana,30,Haifa\nYossi,45,Tel Aviv\n")
w(f"{ROOT}/tables/b.csv", "Name,Age,City\nDana,31,Haifa\nYossi,45,Tel Aviv\nNoa,22,Nahariya\n")

# --- 4. Compare Pictures ---
png(f"{ROOT}/pictures/red.png", 100, 100, (255, 0, 0))
png(f"{ROOT}/pictures/blue.png", 200, 100, (0, 0, 255))

# --- 5. Merge Text: base / left / right (auto-merge + conflict) ---
w(f"{ROOT}/merge/base.txt", "Common start\nLine to change by LEFT only\nLine to change by BOTH\nCommon end\n")
w(f"{ROOT}/merge/left.txt", "Common start\nLine changed by LEFT\nLine changed by LEFT side\nCommon end\n")
w(f"{ROOT}/merge/right.txt", "Common start\nLine to change by LEFT only\nLine changed by RIGHT side\nCommon end\n")

# --- 6. Merge Folders ---
for side in ("mergeA", "mergeB"):
    w(f"{ROOT}/merge_folders/{side}/shared.txt", "shared file\n")
w(f"{ROOT}/merge_folders/mergeA/only_A.txt", "only in A\n")
w(f"{ROOT}/merge_folders/mergeB/only_B.txt", "only in B\n")
w(f"{ROOT}/merge_folders/mergeA/conflict.txt", "changed in A\n")
w(f"{ROOT}/merge_folders/mergeB/conflict.txt", "changed in B - different!\n")

# --- 7. Sync Folders ---
w(f"{ROOT}/sync/source/new_file.txt", "this is new in source\n")
w(f"{ROOT}/sync/source/updated.txt", "updated version from source\n")
w(f"{ROOT}/sync/target/updated.txt", "old version in target\n")
w(f"{ROOT}/sync/target/only_in_target.txt", "target-only file - sync must NOT delete it\n")

# --- 8. Edit Text ---
w(f"{ROOT}/edit/note.txt", "Edit me, save, and reopen to check it saved.\nSecond line.\n")

# --- 9. Raw View / Hex ---
_mkdir(f"{ROOT}/hex/sample.bin")
with open(f"{ROOT}/hex/sample.bin", "wb") as f: f.write(bytes(range(256)) + b"Hello Kavline!")

# --- 10. Word / PDF ---
docx(f"{ROOT}/word/a.docx", ["First paragraph", "Second paragraph - will change", "Third paragraph"])
docx(f"{ROOT}/word/b.docx", ["First paragraph", "Second paragraph - CHANGED", "Third paragraph", "Fourth paragraph - new"])
pdf(f"{ROOT}/word/a.pdf", "Hello PDF world")
pdf(f"{ROOT}/word/b.pdf", "Hello PDF world CHANGED")

print("Created:", ROOT)
print("Subfolders: text, folders, tables, pictures, merge, merge_folders, sync, edit, hex, word")
