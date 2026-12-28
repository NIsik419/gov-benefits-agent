"""python -m unittest ml/m1_pipeline/test_region_report.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import region  # noqa: E402
import report  # noqa: E402

LOCAL, CORP = "지방출자_출연기관", "지방공기업"


class RegionTest(unittest.TestCase):
    def check(self, name, typ, level, sido=None, gu=None, rule=None):
        r = region.region_by_name(name, typ)
        self.assertEqual((r.level, r.sido, r.sigungu), (level, sido, gu), name)
        if rule:
            self.assertEqual(r.rule, rule, name)

    def test_each_rule(self):
        self.check("보건복지부", "중앙행정기관", "전국", rule="R1")
        self.check("경기도", "광역시도", "시도", "경기도", rule="R2")
        self.check("서울특별시 중구", "시군구", "시군구", "서울특별시", "중구", "R2")
        self.check("서울특별시중구시설관리공단", CORP, "시군구", "서울특별시", "중구", "R2")
        self.check("세종특별자치시교육청", "교육청", "시도", "세종특별자치시", rule="R2")
        self.check("(재)평택시청소년재단", LOCAL, "시군구", "경기도", "평택시", "R3")
        self.check("재단법인충북학사", LOCAL, "시도", "충청북도", rule="R4")
        self.check("(재)대구동구교육재단", LOCAL, "시군구", "대구광역시", "동구", "R4")
        self.check("고양문화재단", LOCAL, "시군구", "경기도", "고양시", "R5")

    def test_longest_name_wins(self):
        self.check("재단법인부산진구장학회", LOCAL, "시군구", "부산광역시", "부산진구")  # '부산'보다 먼저
        self.check("광주시민장학회", LOCAL, "시군구", "경기도", "광주시")  # 옛 광주광역시가 아님
        self.check("광주교통공사", CORP, "시도", "전남광주통합특별시")

    def test_ambiguous_or_unknown_is_not_guessed(self):
        self.check("고성문화재단", LOCAL, "미상", rule="R5")
        self.check("중구문화재단", LOCAL, "미상", rule="R3")
        self.check("미래인재재단", LOCAL, "미상", rule="R6")

    def test_old_sido_names(self):
        self.check("전라남도 순천시", "시군구", "시군구", "전남광주통합특별시", "순천시")
        self.check("강원도", "광역시도", "시도", "강원특별자치도")

    def test_exceptions_have_reason_and_valid_region(self):
        for name, (sido, gu, why) in region.EXCEPTIONS.items():
            self.assertIn(sido, region.SHORT_SIDO.values())
            self.assertTrue(gu is None or gu in region.SIGUNGU[sido], name)
            self.assertTrue(why)

    def test_validate_uses_parent_code(self):
        rows = [{"소관기관명": n, "소관기관유형": t, "소관기관코드": c} for n, t, c in (
            ("경기도 고양시", "시군구", "1"), ("부산광역시", "광역시도", "2"),
            ("고양문화재단", LOCAL, "1"), ("고양산업진흥원", LOCAL, "2"), ("미래인재재단", LOCAL, "2"))]
        v = region.validate(rows)
        self.assertEqual((v["agree"], len(v["mismatch"]), len(v["unknown"])), (1, 1, 1))


class ReportTest(unittest.TestCase):
    def test_percentile_and_histogram(self):
        v = list(range(1, 101))
        self.assertEqual([report.percentile(v, q) for q in (10, 50, 90, 99)], [10, 50, 90, 99])
        h = report.histogram([0, 20, 21, 1000, 1001])
        self.assertEqual(h[0], ("0~20자", 2))
        self.assertEqual(h[1], ("21~50자", 1))
        self.assertEqual(h[-1], ("1000자 초과", 1))
        self.assertEqual(sum(n for _, n in h), 5)

    def test_has_content(self):
        for v in (None, "", "-", "해당없음", "○ 해당 없음", "구비서류 없음"):
            self.assertFalse(report.has_content(v), v)
        self.assertTrue(report.has_content("신분증"))

    def test_period_kind(self):
        for text, kind in (("상시신청", "상시"), ("2026. 2. 1. ~ 2026. 11. 30.", "날짜·시기 있음"), ("매년 1~2월", "날짜·시기 있음"),
                           ("접수기관 별 상이", "기관·공고 확인"), ("신청 불필요", "신청 불필요"), ("신청불요", "신청 불필요"),
                           ("", "비어 있음"), ("예산 소진 시까지", "그 밖")):
            self.assertEqual(report.period_kind(text), kind, text)


if __name__ == "__main__":
    unittest.main()
