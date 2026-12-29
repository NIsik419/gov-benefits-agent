"""python -m unittest ml/m2_rules/test_llm_layers.py

LLM은 부르지 않는다. 응답은 시험용 가짜다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import llm_layers as ll  # noqa: E402

ROW = {"서비스명": "청년 지원", "소관기관명": "경기도", "지원대상": "19~34세"}
USAGE = {"input_tokens": 2, "cache_creation_input_tokens": 998, "output_tokens": 100}


class LlmLayersTest(unittest.TestCase):
    def test_target_only_prompt_hides_name_and_agency(self):
        text = ll.prompt(ROW, "target")
        self.assertIn("19~34세", text)
        self.assertNotIn("청년 지원", text)
        self.assertNotIn("경기도", text)
        self.assertIn("서비스명: 청년 지원\n소관기관: 경기도", ll.prompt(ROW, "full"))

    def test_system_uses_sheet_guide_verbatim(self):
        for line in ll.LAYER_GUIDE:
            self.assertIn(line, ll.SYSTEM)

    def test_parse_and_cost(self):
        got = ll.parse({"structured_output": {"layer": 1, "reason": "청년"}, "usage": USAGE, "modelUsage": {"m": {}}, "duration_api_ms": 5})
        self.assertEqual((got["layer"], got["model"], got["in"], got["out"]), (1, "m", 1000, 100))
        self.assertAlmostEqual(got["usd"], 0.006)

    def test_bad_answer_is_never_filled_in(self):
        for out in ({"is_error": True, "result": "limit"}, {"structured_output": {"layer": 7, "reason": ""}}, {"result": "1"}):
            self.assertIsNone(ll.parse(out)["layer"])

    def test_compare_counts_missing_as_wrong_and_lists_core_missed_by_all(self):
        items = [{"id": "a", "name": "가", "layer": 1}, {"id": "b", "name": "나", "layer": 1}, {"id": "c", "name": "다", "layer": 3}]
        out = ll.compare(items, {"규칙": {"a": 3, "b": None, "c": 3}, "LLM": {"a": 1, "b": 2, "c": 1}})
        self.assertIn("| 규칙 | 1/3", out)
        self.assertIn("| 0/2 | 0건 | 1 |", out)
        self.assertIn("| 1/2 | 1건 | 0 |", out)
        self.assertIn("모두 놓친 핵심: 나\n", out)


if __name__ == "__main__":
    unittest.main()
