"""python -m unittest ml/m2_rules/test_layer_sheet.py"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import layer_sheet as ls  # noqa: E402


class LayerSheetTest(unittest.TestCase):
    def test_item_has_fields_two_blank_labels_and_no_hint(self):
        text = ls.item(1, {"서비스명": "청년 지원", "서비스ID": "S1", "상세조회URL": "https://example.test", "소관기관명": "경기도",
                           "신청기한": None, "지원대상": "19~34세 청년"})
        for s in ("청년 지원", "경기도", "(비어 있음)", r"19\~34세 청년", "| 자격 (", "| 층 (", "\n|  |  |  |\n"):
            self.assertIn(s, text)
        self.assertNotIn("핵심", text)

    def test_existing_sheet_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sheet.md"
            p.write_text("내 라벨", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ls.main(["--out", str(p)]), 1)
            self.assertEqual(p.read_text(encoding="utf-8"), "내 라벨")


if __name__ == "__main__":
    unittest.main()
