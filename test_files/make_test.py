# -*- coding: utf-8 -*-
eng = "Hello world. This is a test line for encoding detection.\n"
heb = "שלום עולם, זה טקסט בעברית\nשורה שנייה בעברית\nהשורה השלישית - בדיקת קידוד\n"
data = (eng * 700).encode("cp1255") + heb.encode("cp1255")
with open(r"D:\SOFTWARE\Kavline\test_files\test_local.txt", "wb") as f:
    f.write(data)
print("created test_local.txt:", len(data), "bytes")