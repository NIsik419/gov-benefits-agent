"""python -m unittest ml/m2_rules/test_income_question.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import income_question as q  # noqa: E402
from score_labels import NO, UNSURE, YES  # noqa: E402


def answer(sid, won):
    return q.READ[sid][1](won)


class IncomeQuestionTest(unittest.TestCase):
    def test_boundaries(self):
        youth, general, special, eitc = "B55370100009", "B55370100037", "B55370100038", "105100000001"
        self.assertEqual([answer(youth, w) for w in (0, 3500, 3600)], [YES, YES, NO])
        self.assertEqual([answer(general, w) for w in (3500, 3600, 4500, 4600)], [YES, UNSURE, UNSURE, NO])
        self.assertEqual([answer(special, w) for w in (3500, 3600)], [UNSURE, NO])
        self.assertEqual([answer(eitc, w) for w in (0, 100, 5000)], [NO, UNSURE, UNSURE])
        self.assertEqual([q.with_criteria(eitc, w) for w in (2100, 2200)], [UNSURE, NO])

    def test_bands_group_equal_answers(self):
        got = q.bands(lambda w: (w > 3500,))
        self.assertEqual(got, [(0, 3500, (False,)), (3600, 6000, (True,))])

    def test_check_rejects_unknown_service_and_missing_quote(self):
        text = "\n".join(["## 1. 가", "", "- 서비스ID: X1", "", "> 연소득<br> 100만원 이하", "",
                          "| 자격 (맞음 / 아님 / 애매함) | 층 (1 / 2 / 3 / 4) | 이유 |", "|---|---|---|", "| 애매함 | 1 | 몰라서 |", ""])
        self.assertEqual(len(q.check(text, {"X1": ("연소득 100만원", q.stay, "")})), 1)
        with self.assertRaises(SystemExit):
            q.check(text, {"X2": ("연소득", q.stay, "")})
        with self.assertRaises(SystemExit):
            q.check(text, {"X1": ("신용점수", q.stay, "")})

    def test_real_sheet_matches_the_reading(self):
        self.assertEqual(len(q.check(q.SHEET.read_text(encoding="utf-8-sig"))), 13)


if __name__ == "__main__":
    unittest.main()
