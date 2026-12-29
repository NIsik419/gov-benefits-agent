"""python -m unittest ml/m2_rules/test_score_layers.py

서비스도 라벨도 전부 시험용 가짜다. 실제 시트는 읽지 않는다."""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import layer_sheet  # noqa: E402
import score_layers as sl  # noqa: E402
from test_score_labels import PERSONA, RUNS  # noqa: E402

GOOD = ["| 맞음 | 1 | 청년 |"] * 20 + ["| 애매함 | 1 | 소득 모름 |"] * 4 + ["| 맞음 | 2 | 누구나 |"] * 3 + ["| 아님 | 3층 | 수급자만 |"] * 3


def fake(rows: list[str]) -> str:
    infos = [{"서비스명": f"서비스 {i}", "서비스ID": f"S{i:02d}", "상세조회URL": "https://example.test", "소관기관명": "경기도",
              "신청기한": "상시", "지원대상": "## 1. 원문 속 제목\n| 자격 (원문) |\n청년"} for i in range(1, 31)]
    text = layer_sheet.build(PERSONA, {f"P{i}" for i in range(46)}, infos, RUNS, 42)
    it = iter(rows)
    return re.sub(r"^\|  \|  \|  \|$", lambda m: next(it), text, flags=re.M)


class LayerScoreTest(unittest.TestCase):
    def run_with(self, text, *args):
        with tempfile.TemporaryDirectory() as d:
            p, out = Path(d) / "s.md", io.StringIO()
            p.write_text(text, encoding="utf-8")
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return sl.main(["--sheet", str(p), *args]), out.getvalue()

    def test_blank_sheet_is_not_scored(self):
        code, out = self.run_with(fake(["|  |  |  |"] * 30))
        self.assertEqual(code, 1)
        self.assertIn("남은 항목 30건 / 전체 30건", out)
        self.assertNotIn("정밀도", out)

    def test_half_filled_or_wrong_cell_blocks(self):
        code, out = self.run_with(fake(["| 맞음 |  | |", "| 1 | 5 | |"] + GOOD[2:]))
        self.assertEqual(code, 1)
        self.assertIn("- 1: 층 비어 있음", out)
        self.assertIn("- 2: 자격 '1' 은 알 수 없는 값, 층 '5' 은 알 수 없는 값", out)
        self.assertNotIn("95%", out)

    def test_result_counts_layer_and_fit_separately(self):
        code, out = self.run_with(fake(GOOD))
        self.assertEqual(code, 0)
        for s in ("| 1 핵심 추천 | 24 (80.0%) |", "정밀도 24/30 = 80.0%", "| 핵심 추천 | 23 (76.7%) | 3 (10.0%) | 4 (13.3%) |",
                  "층이 1이고 자격도 맞음: 20/30", "28. 서비스 28 (S28) [자격 아님, 층 3]: 수급자만"):
            self.assertIn(s, out)

    def test_rich_editor_format(self):
        text = re.sub(r"^(\| 자격 .*\|)\n(\|---\|---\|---\|)$", r"|   |   |   |\n\2\n\1", fake(GOOD), flags=re.M)
        self.assertEqual(self.run_with(text), self.run_with(fake(GOOD)))

    def test_deleted_item_is_an_error(self):
        self.assertEqual(self.run_with(re.sub(r"## 30\. .*", "", fake(GOOD), flags=re.S))[0], 2)

    def test_exact_range(self):
        self.assertEqual(sl.exact_range(30, 30, 30), (30, 30))  # 다 봤으면 불확실한 것이 없다
        lo, hi = sl.exact_range(24, 30, 46)
        self.assertTrue(24 <= lo < 24 / 30 * 46 < hi <= 40)
        self.assertLess((hi - lo) / 46, 0.293)  # 윌슨 구간(62.7~90.5%, 폭 27.8%p)보다 넓지 않다
        self.assertEqual(sl.exact_range(30, 30, 46)[1], 46)


if __name__ == "__main__":
    unittest.main()
