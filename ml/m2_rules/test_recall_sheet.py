"""python -m unittest ml/m2_rules/test_recall_sheet.py"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import recall_sheet as rs  # noqa: E402
from engine import Service, judge  # noqa: E402
from test_engine import JOBSEEKER, row  # noqa: E402


class RecallSheetTest(unittest.TestCase):
    def setUp(self):
        self.decisions = {
            "후보": judge(row(), JOBSEEKER),
            "보류": judge(row("JA1102"), JOBSEEKER, Service(personal=True)),
            "하나": judge(row("JA1102", age=(60, 120)), JOBSEEKER, Service(personal=True)),
            "둘": judge(row(age=(60, 120), JA0101=None), JOBSEEKER),
            "제외": judge(row("JA1102"), JOBSEEKER),
        }

    def test_populations(self):
        self.assertEqual(list(rs.populations(self.decisions).values()), [{"보류"}, {"하나"}])

    def test_why_lists_failures_then_unknowns_only(self):
        lines = rs.why(self.decisions["하나"]).splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("탈락 · 나이: 60세 이상 대상, 26세", lines[0])
        self.assertIn("보류 · 사업자", lines[1])

    def test_item_has_every_field_and_blank_label(self):
        info = {"서비스명": "경로 지원", "서비스ID": "S1", "상세조회URL": "https://example.test", "소관기관명": "경기도",
                "신청기한": "상시신청", "지원대상": "60세 이상"}
        text = rs.item("B1", info, self.decisions["하나"])
        for s in ("### B1. 경로 지원", "경기도", "상시신청", "> 60세 이상", "판정: 불가", "|  |  |"):
            self.assertIn(s, text)

    def test_existing_sheet_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sheet.md"
            p.write_text("내 라벨", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rs.main(["--out", str(p)]), 1)
            self.assertEqual(p.read_text(encoding="utf-8"), "내 라벨")


if __name__ == "__main__":
    unittest.main()
