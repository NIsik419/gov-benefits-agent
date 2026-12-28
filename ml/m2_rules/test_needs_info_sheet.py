"""python -m unittest ml/m2_rules/test_needs_info_sheet.py"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import labeling_sheet as sheet  # noqa: E402
import needs_info as ni  # noqa: E402
from engine import CANDIDATE, INELIGIBLE, NEEDS_INFO, Profile, Service, judge  # noqa: E402
from region import Region  # noqa: E402
from test_engine import row  # noqa: E402

SEOUL = Profile(26, "남성", 80, frozenset(), frozenset(), "서울특별시")
JUNGGU = Region("시군구", "서울특별시", "중구")


class CauseTest(unittest.TestCase):
    def cause(self, r, service, p=SEOUL):
        return ni.causes(judge(r, p, service))

    def test_each_cause(self):
        self.assertEqual(self.cause(row(), Service(region=JUNGGU)), {ni.SIGUNGU_UNKNOWN})
        self.assertEqual(self.cause(row("JA1102"), Service(personal=True)), {ni.MIXED})
        self.assertEqual(self.cause(row(age=(19, 34)), Service(target_text="19~39세 청년")), {ni.AGE_DIFF})

    def test_other_unknowns_are_not_mislabeled(self):
        self.assertEqual(self.cause(row(), Service(region=Region("미상"))), {ni.OTHER})
        self.assertEqual(self.cause(row(), Service(region=JUNGGU), Profile()), {ni.OTHER})  # 시도부터 모름
        self.assertEqual(self.cause(row(age=(19, 34)), Service(), Profile()), {ni.OTHER})  # 나이를 안 물음

    def test_multiple_causes(self):
        self.assertEqual(self.cause(row("JA1102"), Service(region=JUNGGU, personal=True)), {ni.SIGUNGU_UNKNOWN, ni.MIXED})

    def test_ask_sigungu(self):
        rows = [row(서비스ID="A"), row("JA1102", 서비스ID="B")]
        services = {"A": Service(region=JUNGGU), "B": Service(region=JUNGGU, personal=True)}
        self.assertEqual(set(ni.breakdown(rows, SEOUL, services)), {"A", "B"})
        got = ni.ask_sigungu(rows, SEOUL, services, {"A", "B"})
        self.assertEqual(len(got), 25)
        self.assertEqual(got["중구"], {CANDIDATE: 1, NEEDS_INFO: 1})  # 겸용은 구를 알아도 남는다
        self.assertEqual(got["노원구"], {INELIGIBLE: 2})


class SheetTest(unittest.TestCase):
    def test_pick_is_reproducible_and_order_free(self):
        ids = [f"S{i:03d}" for i in range(100)]
        a = sheet.pick(ids, 30, 42)
        self.assertEqual(a, sheet.pick(set(reversed(ids)), 30, 42))
        self.assertEqual(len(set(a)), 30)
        self.assertNotEqual(a, sheet.pick(ids, 30, 43))

    def test_fingerprint_changes_with_population(self):
        self.assertEqual(sheet.fingerprint(["b", "a"]), sheet.fingerprint(["a", "b"]))
        self.assertNotEqual(sheet.fingerprint(["a"]), sheet.fingerprint(["a", "b"]))

    def test_quote_keeps_text_literal(self):
        self.assertEqual(sheet.quote("만 19~39세\r\n\r\n* <단서> | 있음"), r"> 만 19\~39세<br>\* &lt;단서&gt; \| 있음")

    def test_item_has_every_field_and_blank_label(self):
        info = {"서비스명": "청년 지원", "서비스ID": "S1", "상세조회URL": "https://example.test", "소관기관명": "경기도",
                "신청기한": "상시신청", "지원대상": "19세 이상"}
        text = sheet.item(1, info, judge(row(), SEOUL))
        for s in ("청년 지원", "경기도", "상시신청", "19세 이상", "나이: 나이 제한 없음", "|  |  |"):
            self.assertIn(s, text)

    def test_existing_sheet_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sheet.md"
            p.write_text("내 라벨", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(sheet.main(["--out", str(p)]), 1)
            self.assertEqual(p.read_text(encoding="utf-8"), "내 라벨")


if __name__ == "__main__":
    unittest.main()
