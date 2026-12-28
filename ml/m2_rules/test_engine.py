"""python -m unittest ml/m2_rules/test_engine.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import engine  # noqa: E402
import measure  # noqa: E402
from engine import CANDIDATE, EXCLUDED, INELIGIBLE, NEEDS_INFO, Profile, judge  # noqa: E402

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
        self.assertEqual([p["id"] for p, _ in measure.load_personas()], ["v0-jobseeker", "v0-student", "v0-worker"])


if __name__ == "__main__":
    unittest.main()
