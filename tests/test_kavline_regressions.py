import ast
import json
import os
import unittest

import Kavline


class KavlineRegressionTests(unittest.TestCase):
    def test_locales_top_level_and_no_duplicate_undo(self):
        path = os.path.join(Kavline.SCRIPT_DIR, "Kavline.py")
        with open(path, encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src)
        node = next(
            n.value
            for n in tree.body
            if isinstance(n, ast.Assign)
            and any(getattr(t, "id", None) == "LOCALES" for t in n.targets)
        )
        langs = [getattr(k, "value", None) for k in node.keys]
        self.assertEqual(langs, ["en", "he", "de", "fr", "ar", "es", "pt", "it", "ru"])
        for k, v in zip(node.keys, node.values):
            if isinstance(v, ast.Dict):
                undo_count = sum(1 for dk in v.keys if getattr(dk, "value", None) == "undo")
                self.assertEqual(undo_count, 1, f"Duplicate undo in {getattr(k, 'value', None)}")

    def test_home_keys_consistent_across_locales(self):
        base_home = {
            k
            for k in Kavline.LOCALES["en"]
            if k.startswith(("home_", "nav_", "stat_", "sec_"))
            or k in {"language", "card_titles", "card_descs", "open"}
        }
        for lang, d in Kavline.LOCALES.items():
            missing = base_home - set(d.keys())
            self.assertFalse(missing, f"Missing home keys in {lang}: {sorted(missing)}")

    def test_load_locale_supports_export_envelope(self):
        loc_dir = os.path.join(Kavline.SCRIPT_DIR, "locales")
        os.makedirs(loc_dir, exist_ok=True)
        test_code = "_unittest_export"
        test_path = os.path.join(loc_dir, f"{test_code}.json")
        orig_undo = Kavline.LOCALES["en"]["undo"]
        try:
            with open(test_path, "w", encoding="utf-8") as f:
                json.dump({"code": "en", "strings": {"undo": "UNIT_UNDO"}}, f, ensure_ascii=False)
            loaded = Kavline.load_locale(test_code)
            self.assertEqual(loaded["undo"], "UNIT_UNDO")
            self.assertEqual(Kavline.LOCALES["en"]["undo"], orig_undo)
        finally:
            if os.path.exists(test_path):
                os.remove(test_path)

    def test_sync_peer_scroll_anchor_and_fallback(self):
        class DummyText:
            def __init__(self, top_line, yview_tuple=(0.25, 0.75)):
                self.top_line = top_line
                self.yview_tuple = yview_tuple
                self.calls = []

            def index(self, _):
                return f"{self.top_line}.0"

            def yview(self, *args):
                self.calls.append(("yview", args))
                return self.yview_tuple

            def yview_moveto(self, pos):
                self.calls.append(("yview_moveto", pos))

        class DummyScroll:
            def __init__(self):
                self.values = []

            def set(self, *args):
                self.values.append(args)

        app = Kavline.KavlineApp.__new__(Kavline.KavlineApp)
        src = DummyText(top_line=3)
        dst = DummyText(top_line=1, yview_tuple=(0.25, 0.75))
        scroll = DummyScroll()

        app._sync_peer_scroll(
            src, dst,
            [0, 1, 10],
            [0, 1, 2, 3, 4, 10],
            "0.1", "0.5", scroll,
        )
        self.assertEqual(dst.calls[0], ("yview", ("6.0",)))
        self.assertEqual(scroll.values[-1], (0.25, 0.75))

        dst2 = DummyText(top_line=1)
        scroll2 = DummyScroll()
        app._sync_peer_scroll(
            src, dst2,
            [0, 1, None],
            [0, 1, 2],
            "0.4", "0.8", scroll2,
        )
        self.assertEqual(dst2.calls[-1], ("yview_moveto", "0.4"))
        self.assertEqual(scroll2.values[-1], ("0.4", "0.8"))

    def test_image_compare_does_not_pollute_lines_source(self):
        path = os.path.join(Kavline.SCRIPT_DIR, "Kavline.py")
        with open(path, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("self.image_compare_summary", src)
        self.assertNotRegex(src, r"self\.(left_lines|right_lines)\.(append|extend)\(_line\)")



    def test_update_gutters_skips_none_and_syncs_yview(self):
        class DummyGutter:
            def __init__(self):
                self.content = ""
                self.state = "disabled"
                self.moved = None

            def config(self, **kwargs):
                if "state" in kwargs:
                    self.state = kwargs["state"]

            def delete(self, *_):
                self.content = ""

            def insert(self, _, text):
                self.content = text

            def yview_moveto(self, pos):
                self.moved = pos

        class DummyText:
            def __init__(self, top):
                self.top = top

            def yview(self):
                return (self.top, 1.0)

        app = Kavline.KavlineApp.__new__(Kavline.KavlineApp)
        app.left_gutter = DummyGutter()
        app.right_gutter = DummyGutter()
        app.left_text = DummyText(0.35)
        app.right_text = DummyText(0.6)
        app._left_display_map = [0, None, 4]
        app._right_display_map = [2, None]

        app._update_gutters()

        self.assertEqual(app.left_gutter.content, "1\n\n5")
        self.assertEqual(app.right_gutter.content, "3\n")
        self.assertEqual(app.left_gutter.state, "disabled")
        self.assertEqual(app.right_gutter.state, "disabled")
        self.assertEqual(app.left_gutter.moved, 0.35)
        self.assertEqual(app.right_gutter.moved, 0.6)
if __name__ == "__main__":
    unittest.main()
