"""python -m unittest ml/m2_rules/test_engine.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import engine  # noqa: E402
import measure  # noqa: E402
import age_text  # noqa: E402
import income_text  # noqa: E402
from engine import CANDIDATE, EXCLUDED, INELIGIBLE, NEEDS_INFO, Profile, Service, judge  # noqa: E402
from region import Region, resolve  # noqa: E402

INCOME = ("JA0201", "JA0202", "JA0203", "JA0204", "JA0205")
JOBSEEKER = Profile(26, "남성", 80, frozenset({"구직자/실업자"}), frozenset({"1인가구"}))


def row(*on, age=(0, 120), **over):
    """기본은 아무도 거르지 않는 서비스."""
    r = {c: None for c in engine.NAMES}
    r.update({c: "Y" for c in ("JA0101", "JA0102", *INCOME, "JA0322", "JA0410")})
    r["JA0110"], r["JA0111"] = age
    r.update({c: "Y" for c in on})
    r.update(over)
    return r


class EngineTest(unittest.TestCase):
    def failed(self, r, p=JOBSEEKER):
        return judge(r, p).failed

    def test_open_service_passes_everyone_even_unknown(self):
        self.assertEqual(judge(row(), JOBSEEKER).status, CANDIDATE)
        self.assertEqual(judge(row(), Profile()).status, CANDIDATE)

    def test_age_bounds_are_inclusive(self):
        r = row(age=(19, 34))
        for age, ok in ((18, False), (19, True), (34, True), (35, False)):
            self.assertEqual(engine.judge_age(r, age).state == engine.PASS, ok, age)

    def test_age_open_ended_and_missing(self):
        self.assertEqual(engine.judge_age(row(age=(65, 120)), 121).state, engine.PASS)
        self.assertEqual(engine.judge_age(row(age=(None, 18)), 19).state, engine.FAIL)
        missing = engine.judge_age(row(age=(None, None)), 26)
        self.assertEqual((missing.state, bool(missing.note)), (engine.PASS, True))

    def test_none_code_passes_even_with_other_codes_on(self):
        r = row("JA0326")  # 해당사항없음 + 근로자
        self.assertEqual(judge(r, JOBSEEKER).status, CANDIDATE)
        self.assertTrue(engine.judge_codes(r, "생애·직업", set()).note)

    def test_or_within_group(self):
        r = row("JA0320", "JA0327", JA0322=None)  # 대학생 또는 구직자
        self.assertEqual(self.failed(r), ())
        self.assertEqual(self.failed(r, Profile(26, "남성", 80, frozenset({"근로자/직장인"}), frozenset())), ("생애·직업",))

    def test_and_between_groups_reports_every_failure(self):
        r = row("JA0326", age=(40, 64), JA0322=None, JA0101=None)
        d = judge(r, JOBSEEKER)
        self.assertEqual((d.status, d.failed), (INELIGIBLE, ("나이", "성별", "생애·직업")))
        self.assertIn("40~64세 대상, 26세", d.reason)

    def test_one_failed_group_beats_passing_ones(self):
        self.assertEqual(self.failed(row("JA0327", JA0322=None, JA0101=None)), ("성별",))

    def test_income_brackets(self):
        for pct, code in ((0, "JA0201"), (50, "JA0201"), (50.5, "JA0202"), (75, "JA0202"), (100, "JA0203"),
                          (200, "JA0204"), (201, "JA0205")):
            self.assertEqual(engine.income_code(pct), code, pct)
        self.assertEqual(self.failed(row(JA0203=None, JA0204=None, JA0205=None)), ("소득",))

    def test_household(self):
        r = row("JA0412", JA0410=None)  # 무주택만
        self.assertEqual(self.failed(r), ("가구",))
        self.assertEqual(self.failed(r, Profile(26, "남성", 80, frozenset(), frozenset({"무주택세대", "1인가구"}))), ())

    def test_unknown_is_not_the_same_as_none_of_them(self):
        r = row("JA0327", JA0322=None)
        unknown = judge(r, Profile(26, "남성", 80, None, frozenset()))
        self.assertEqual((unknown.status, unknown.unknown), (NEEDS_INFO, ("생애·직업",)))
        self.assertEqual(judge(r, Profile(26, "남성", 80, frozenset(), frozenset())).status, INELIGIBLE)

    def test_failure_beats_unknown(self):
        self.assertEqual(judge(row("JA0327", age=(60, 120), JA0322=None), Profile(age=26)).status, INELIGIBLE)

    def test_empty_group_passes_with_note(self):
        r = engine.judge_codes(row(JA0410=None), "가구", set())
        self.assertEqual((r.state, bool(r.note)), (engine.PASS, True))

    def test_all_codes_on_passes_everyone(self):
        all_life = [c for c in engine.CODES["생애·직업"] if c != "JA0322"]
        self.assertEqual(engine.judge_codes(row(*all_life, JA0322=None), "생애·직업", set()).state, engine.PASS)

    def test_business_service_is_excluded_with_reason(self):
        for code in ("JA1101", "JA1299", "JA2101", "JA2202"):
            d = judge(row(code), JOBSEEKER)
            self.assertEqual(d.status, EXCLUDED)
            self.assertIn(engine.NAMES[code], d.reason)

    def test_typo_in_profile_is_an_error(self):
        with self.assertRaises(ValueError):
            Profile(life=frozenset({"구직자"}))
        with self.assertRaises(ValueError):
            Profile(gender="남")

    def test_measure_counts(self):
        rows = [row(), row(age=(60, 120)), row("JA0326", age=(60, 120), JA0322=None), row("JA2101")]
        m = measure.measure(rows, JOBSEEKER)
        self.assertEqual((m["status"][CANDIDATE], m["status"][INELIGIBLE], m["status"][EXCLUDED]), (1, 2, 1))
        self.assertEqual((m["failed"]["나이"], m["only"]["나이"], m["failed"]["생애·직업"], m["only"]["생애·직업"]), (2, 1, 1, 0))

    def test_personas_file_loads(self):
        self.assertEqual([p["id"] for p, _ in measure.load_personas()], ["v1-jobseeker", "v1-student", "v1-worker"])

    def test_measure_steps_add_one_rule_at_a_time(self):
        info = {"서비스ID": "A", "소관기관명": "강원특별자치도 고성군", "소관기관유형": "시군구", "소관기관코드": "9",
                "사용자구분": "개인||소상공인", "지원대상": "19~39세 청년"}
        r = row("JA1102", age=(19, 34), 서비스ID="A")
        p = Profile(26, "남성", 80, frozenset(), frozenset(), "경기도")
        got = [judge(r, p, s["A"]).status for s in measure.steps([info]).values()]
        self.assertEqual(got, [EXCLUDED, EXCLUDED, INELIGIBLE, INELIGIBLE, INELIGIBLE])


class RegionFilterTest(unittest.TestCase):
    def status(self, region, sido="경기도", gu="남양주시"):
        return judge(row(), Profile(26, "남성", 80, frozenset(), frozenset(), sido, gu), Service(region=region)).status

    def test_levels(self):
        for region, want in ((Region("전국"), CANDIDATE), (Region("시도", "경기도"), CANDIDATE), (Region("시도", "서울특별시"), INELIGIBLE),
                             (Region("시군구", "경기도", "남양주시"), CANDIDATE), (Region("시군구", "경기도", "수원시"), INELIGIBLE),
                             (Region("미상"), NEEDS_INFO)):
            self.assertEqual(self.status(region), want, region)

    def test_unknown_residence_is_needs_info_not_ineligible(self):
        self.assertEqual(self.status(Region("시군구", "경기도", "수원시"), gu=None), NEEDS_INFO)
        self.assertEqual(self.status(Region("시군구", "서울특별시", "중구"), gu=None), INELIGIBLE)
        self.assertEqual(self.status(Region("시도", "경기도"), None, None), NEEDS_INFO)
        self.assertEqual(self.status(Region("전국"), None, None), CANDIDATE)

    def test_same_sigungu_name_in_other_sido(self):
        self.assertEqual(self.status(Region("시군구", "강원특별자치도", "고성군"), "경상남도", "고성군"), INELIGIBLE)

    def test_profile_rejects_wrong_residence(self):
        for kw in ({"sido": "경기"}, {"sido": "서울특별시", "sigungu": "남양주시"}, {"sigungu": "남양주시"}):
            with self.assertRaises(ValueError):
                Profile(**kw)

    def test_resolve_prefers_code_and_flags_conflict(self):
        table = {"1": ("경기도", "광주시"), "2": ("부산광역시", None)}
        r = lambda n, t, c: resolve({"소관기관명": n, "소관기관유형": t, "소관기관코드": c}, table)  # noqa: E731
        self.assertEqual(r("이름모를재단", "지방출자_출연기관", "1").sigungu, "광주시")
        self.assertEqual(r("고양문화재단", "지방출자_출연기관", "2").level, "미상")
        self.assertEqual(r("보건복지부", "중앙행정기관", "x").level, "전국")
        self.assertEqual(r("경기도교육청", "교육청", "y").sido, "경기도")


class MixedBusinessTest(unittest.TestCase):
    def test_personal_service_becomes_needs_info(self):
        d = judge(row("JA1102"), JOBSEEKER, Service(personal=True))
        self.assertEqual((d.status, d.unknown), (NEEDS_INFO, ("사업자",)))
        self.assertIn("영업중", d.reason)
        self.assertEqual(judge(row("JA1102"), JOBSEEKER, Service(personal=False)).status, EXCLUDED)

    def test_other_failure_still_wins(self):
        self.assertEqual(judge(row("JA1102", age=(60, 120)), JOBSEEKER, Service(personal=True)).failed, ("나이",))


class AgeTextTest(unittest.TestCase):
    def ex(self, text):
        a = age_text.extract(text)
        return a and (a.lo, a.hi)

    def test_extract(self):
        for text, want in (("만18~49세의 청년", (18, 49)), ("19세 ~ 39세 이하", (19, 39)), ("만 18세 이상 ~ 만 40세 미만", (18, 39)),
                           ("만 20세 이상 65세 미만의 자", (20, 64)), ("만 65세 이상 농업인", (65, None)), ("만 60세 초과", (61, None)),
                           ("신청대상: 19세~39세 청년\n - 연령: 19세 ~ 39세 이하\n - 단기근로자의 경우 또는 별도 증빙", (19, 39))):
            self.assertEqual(self.ex(text), want, text)

    def test_does_not_guess(self):
        for text in ("", "청년 누구나", "18세 이하 자녀가 있는 가구", "고엽제후유증 2세 환자", "19~34세 청년, 65세 이상 노인",
                     "39세 이하 우선 선발", "○ 장애인\n○ 국가유공자\n○ 65세 이상", "2026. 1. 1. ~ 2026. 12. 31."):
            self.assertIsNone(self.ex(text), text)

    def test_differs_only_on_written_side(self):
        a = age_text.extract("만 65세 이상 농업인")
        self.assertFalse(age_text.differs(65, 80, a))
        self.assertTrue(age_text.differs(60, 120, a))
        self.assertFalse(age_text.differs(None, 18, age_text.extract("18세 이하")))

    def test_mismatch_is_needs_info_unless_both_reject(self):
        text, r = "19~39세 청년", row(age=(19, 34))
        for age, want in ((37, NEEDS_INFO), (26, NEEDS_INFO), (45, INELIGIBLE)):
            d = judge(r, Profile(age, "남성", 80, frozenset(), frozenset()), Service(target_text=text))
            self.assertEqual(d.status, want, age)
        self.assertIn("코드와 원문의 나이가 다름", judge(r, JOBSEEKER, Service(target_text=text)).reason)

    def test_matching_text_changes_nothing(self):
        self.assertEqual(judge(row(age=(19, 39)), JOBSEEKER, Service(target_text="19~39세 청년")).status, CANDIDATE)


class IncomeTextTest(unittest.TestCase):
    def on(self, *codes):
        return row(**{c: "Y" if c in codes else None for c in INCOME})

    def status(self, r, percent, text, **kw):
        return judge(r, Profile(26, "남성", percent, frozenset(), frozenset()), Service(target_text=text, **kw)).status

    def test_extract(self):
        for text, want in (("기준중위소득 120% 이하 가구", (120, True)), ("중위 소득의 60 % 미만인 자", (60, False)),
                           ("○ 관내 청년\n○ 소득기준: 기준 중위소득 150%이하", (150, True)),
                           ("○ 등록장애인\n○ 소득기준: 기준 중위소득 80% 이내", (80, True))):
            got = income_text.extract(text)
            self.assertEqual(got and (got.percent, got.inclusive), want, text)

    def test_does_not_guess(self):
        for text in ("", "저소득 가구", "연소득 5천만원 이하", "중위소득 120% 이하(국비), 중위소득 120% 초과(군비)", "중위소득 50% 초과 100% 이하",
                     "중위소득 60% 이하, 한부모는 중위소득 63% 이하", "중위소득 150% 이하 출산가정 및 예외지원 대상자",
                     "중위소득 60% 이하 우선 선발", "○ 중위소득 80% 이하\n○ 특수교육대상 학생"):
            self.assertIsNone(income_text.extract(text), text)

    def test_mismatch_is_needs_info_unless_both_reject(self):
        r = self.on("JA0201")
        for percent, want in ((80, NEEDS_INFO), (30, NEEDS_INFO), (150, INELIGIBLE)):
            self.assertEqual(self.status(r, percent, "기준중위소득 120% 이하"), want, percent)
        self.assertEqual(self.status(self.on("JA0203", "JA0204", "JA0205"), 30, "중위소득 80% 이하"), NEEDS_INFO)

    def test_all_codes_on_or_none_means_no_limit(self):
        for r in (row(), self.on()):
            self.assertEqual(self.status(r, 180, "중위소득 150% 이하"), NEEDS_INFO)

    def test_same_band_but_different_answer(self):
        r = self.on(*INCOME[:4])  # 0~200%
        self.assertEqual(self.status(r, 150, "중위소득 120% 이하"), NEEDS_INFO)
        self.assertEqual(self.status(r, 110, "중위소득 120% 이하"), CANDIDATE)

    def test_small_overlap_is_not_a_mismatch(self):
        self.assertEqual(self.status(self.on("JA0201"), 40, "중위소득 52% 이하"), CANDIDATE)
        self.assertEqual(self.status(self.on("JA0201", "JA0202"), 40, "중위소득 52% 이하"), CANDIDATE)

    def test_can_be_turned_off_for_labeled_samples(self):
        self.assertEqual(self.status(self.on("JA0201"), 80, "중위소득 120% 이하", check_income=False), INELIGIBLE)


if __name__ == "__main__":
    unittest.main()
