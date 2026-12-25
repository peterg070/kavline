"""Kavline application launcher."""

from __future__ import annotations

import sys
import tkinter as TKK
from kavline.core.init import init_app_environment
from kavline.ui.app import KavlineApp

def main() -> None:
    init_app_environment()
    _dnd = False
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
        root = TkinterDnD.Tk()
        _dnd = True
    except Exception:
        root = TKK.Tk()
    
    app = KavlineApp(root)
    if _dnd:
        def _on_drop(event):
            try:
                files = root.tk.splitlist(event.data)
                if len(files) >= 1:
                    app.left_path = files[0]
                if len(files) >= 2:
                    app.right_path = files[1]
                app.load_and_compare()
            except Exception:
                pass
        try:
            root.drop_target_register(DND_FILES)
            root.dnd_bind('<<Drop>>', _on_drop)
        except Exception:
            pass
            
    root.mainloop()

if __name__ == "__main__":
    main()
