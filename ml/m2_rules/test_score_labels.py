"""python -m unittest ml/m2_rules/test_score_labels.py

서비스도 라벨도 전부 시험용 가짜다. 실제 시트는 읽지 않고, 시트 생성기로 같은 모양을 만든다."""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import labeling_sheet  # noqa: E402
import recall_sheet  # noqa: E402
import score_labels as sl  # noqa: E402
from engine import Service, judge  # noqa: E402
from test_engine import JOBSEEKER, row  # noqa: E402

PERSONA = {"id": "v1-jobseeker", "name": "청년 구직자", "age": 26, "gender": "남성", "sido": "경기도", "sigungu": "남양주시",
           "income_percent": 80, "life": ["구직자/실업자"], "household": ["1인가구"]}
RUNS = {"serviceList": "run-l", "supportConditions": "run-c"}
ROW = re.compile(r"(\| 라벨 \(.*\n\|---\|---\|\n)\|.*\|")


def fill(text: str, rows: list[str]) -> str:
    """시트의 라벨 줄을 차례로 바꾼다."""
    it = iter(rows)
    return ROW.sub(lambda m: m[1] + next(it), text)


def fake_sheets() -> tuple[str, str]:
    """후보 30건, 정보 부족 15건(겸용), 불가 15건(나이 9, 성별 5, 나이 탈락이면서 겸용 1)."""
    kinds = {"C": [(row(), Service())] * 30, "H": [(row("JA1102"), Service(personal=True))] * 15,
             "F": [(row(age=(60, 120)), Service())] * 9 + [(row(JA0101=None), Service())] * 5
             + [(row("JA1102", age=(60, 120)), Service(personal=True))]}
    made = {f"{k}{i:02d}": judge(r, JOBSEEKER, s) for k, rows in kinds.items() for i, (r, s) in enumerate(rows, 1)}
    info = {i: {"서비스명": f"서비스 {i}", "서비스ID": i, "상세조회URL": "https://example.test", "소관기관명": "경기도", "신청기한": "상시신청",
                "지원대상": "## 1. 원문 속 제목\n| 라벨 (원문) | 표 |\n누구나"} for i in made}
    ids = {k: [i for i in made if i[0] == k] for k in kinds}
    items = [labeling_sheet.item(n, info[i], made[i]) for n, i in enumerate(ids["C"], 1)]
    chosen = {"정보 부족": ids["H"], "한 그룹만 탈락한 불가": ids["F"]}
    pops = {"정보 부족": {f"P{i}" for i in range(76)}, "한 그룹만 탈락한 불가": {f"P{i}" for i in range(2240)}}
    return (labeling_sheet.build(PERSONA, {f"P{i}" for i in range(347)}, ids["C"], items, RUNS, 42),
            recall_sheet.build(PERSONA, pops, chosen, made, info, RUNS, 42))


class ScoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.lab, self.rec = fake_sheets()

    def run_with(self, lab_rows, rec_rows, *args, lab=None):
        a, b = self.dir / "l.md", self.dir / "r.md"
        a.write_text(lab or fill(self.lab, lab_rows), encoding="utf-8")
        b.write_text(fill(self.rec, rec_rows), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = sl.main(["--labeling", str(a), "--recall", str(b), *args])
        return code, out.getvalue()

    def full(self):
        lab = ["| 맞음 | 누구나 |"] * 18 + ["| 아님 | 군인만 |"] * 9 + ["| 애매함 | 소득 모름 |"] * 3
        rec = ["| 맞음 | 개인도 됨 |"] * 3 + ["| 아님 | 사업자만 |"] * 12 + ["| 맞음 | 누구나 이용 |"] + ["| 아님 | 다른 지역 |"] * 14
        return lab, rec

    def test_all_blank_reports_remaining_and_no_result(self):
        code, out = self.run_with(["|  |  |"] * 30, ["|  |  |"] * 30)
        self.assertEqual(code, 1)
        self.assertIn("남은 라벨 60건 / 전체 60건", out)
        self.assertNotIn("정밀도", out)

    def test_one_blank_blocks_everything(self):
        lab, rec = self.full()
        rec[16] = "|  | 이유만 적음 |"
        code, out = self.run_with(lab, rec)
        self.assertEqual(code, 1)
        self.assertIn("남은 라벨 1건", out)
        self.assertIn("재현율 시트 B. 불가: 14/15건 완료, 빈 항목 B2", out)
        self.assertNotIn("95% 구간", out)

    def test_unknown_label_is_pointed_out(self):
        lab, rec = self.full()
        lab[4] = "| 맞음? | |"
        code, out = self.run_with(lab, rec)
        self.assertEqual(code, 1)
        self.assertIn("5: '맞음?' 은 알 수 없는 라벨", out)

    def test_full_result(self):
        code, out = self.run_with(*self.full())
        self.assertEqual(code, 0)
        for s in ("| 후보 | 18 (60.0%) | 9 (30.0%) | 3 (10.0%) |", "18/30 = 60.0% (95% 구간 42.3%~75.4%)", "18/27 = 66.7%", "21/30 = 70.0%",
                  "맞는데 후보가 아닌 비율: 3/15 = 20.0%", "집단 전체로 어림하면 15건", "맞는데 후보가 아닌 비율: 1/15 = 6.7%",
                  "집단 전체로 어림하면 149건", "- 가설:", "- 실패 사례:", "- 결정:", "- 다음 실험:"):
            self.assertIn(s, out)

    def test_groups_are_separate_and_missed_types_are_classified(self):
        _, out = self.run_with(*self.full())
        held, failed = out.split("- 결과 2.")[1].split("- 결과 3.")
        self.assertIn("| 사업자 | 15 | 3 | 12 | 0 |", held)
        self.assertNotIn("나이", held)
        for s in ("| 나이 | 9 | 1 | 8 | 0 |", "| 성별 | 5 | 0 | 5 | 0 |", "| 나이 (보류: 사업자) | 1 | 0 | 1 | 0 |",
                  "B1. 서비스 F01 (F01) [나이]: 누구나 이용"):
            self.assertIn(s, failed)

    def test_labels_survive_editor_formatting(self):
        lab, rec = self.full()
        lab[0] = "|  **맞음**   | a \\| b |"
        code, out = self.run_with(lab, rec)
        self.assertEqual((code, "18/30" in out), (0, True))
        padded = fill(self.lab, lab).replace("|---|---|", "| ------------- | --- |")
        self.assertEqual(self.run_with(lab, rec, lab=padded)[0], 0)

    def test_sheet_saved_by_rich_editor(self):
        """편집기가 빈 머리줄을 넣고, 칸 간격을 없애고, 목록 기호를 겹쳐 쓴 시트."""
        lab, rec = self.full()
        want = self.run_with(lab, rec)

        def mangle(t):
            t = re.sub(r"^(\|.*\|)\n(\|(?:---\|)+)\n", lambda m: "|" + "   |" * (m[2].count("|") - 1) + f"\n{m[2]}\n{m[1]}\n", t, flags=re.M)
            t = re.sub(r"^\|.*\S.*\|$", lambda m: m[0] if "---" in m[0] or not m[0].strip("| ") else re.sub(r" *\| *", "|", m[0]), t, flags=re.M)
            return re.sub(r"^  - (탈락|보류)", r"- - \1", t, flags=re.M)
        self.lab, self.rec = mangle(fill(self.lab, lab)), mangle(fill(self.rec, rec))
        self.assertIn("|집단|전체|표본|지문|", self.rec)
        self.assertIn("- - 보류", self.rec)
        self.assertEqual(self.run_with([], []), want)

    def test_deleted_item_is_an_error(self):
        lab, rec = self.full()
        cut = re.sub(r"## 30\. .*", "", fill(self.lab, lab), flags=re.S)
        code, out = self.run_with(lab, rec, lab=cut)
        self.assertEqual(code, 2)
        self.assertIn("29건", out)

    def test_out_file_is_not_overwritten(self):
        p = self.dir / "result.md"
        self.assertEqual(self.run_with(*self.full(), "--out", str(p))[0], 0)
        p.write_text("고친 결과", encoding="utf-8")
        self.assertEqual(self.run_with(*self.full(), "--out", str(p))[0], 2)
        self.assertEqual(p.read_text(encoding="utf-8"), "고친 결과")

    def test_wilson(self):
        for (k, n), want in (((0, 15), (0, 0.2039)), ((15, 15), (0.7961, 1)), ((15, 30), (0.3315, 0.6685))):
            for got, w in zip(sl.wilson(k, n), want):
                self.assertAlmostEqual(got, w, places=3)

    def test_all_unsure_does_not_divide_by_zero(self):
        code, out = self.run_with(["| 애매함 | x |"] * 30, ["| 애매함 | x |"] * 30)
        self.assertEqual(code, 0)
        self.assertIn("계산할 수 없음", out)


if __name__ == "__main__":
    unittest.main()
