"""python -m unittest ml/m2_rules/test_layers.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from layers import ADMIN, CORE, EVENT, INTEREST, NONE, layer  # noqa: E402


class LayerTest(unittest.TestCase):
    def check(self, want, name, target=""):
        self.assertEqual(layer({"서비스명": name, "지원대상": target})[0], want, name)

    def test_each_layer(self):
        self.check(CORE, "광역구직활동비", "거주지에서 25km 떨어진 곳에서 구직활동을 한 사람")
        self.check(INTEREST, "한식진흥 및 음식관광활성화", "한식에 관심있는 국민")
        self.check(EVENT, "의료비 감면", "의사상자 등록자")
        self.check(ADMIN, "운전면허 적성검사", "1종 보통 운전면허 적성검사 대상")
        self.check(NONE, "상담 서비스", "신청한 사람")

    def test_status_word_in_target_does_not_beat_youth(self):
        self.check(CORE, "기회사다리 금융지원", "25~39세 청년. 연체가 없고 채무조정 중이 아닌 사람")

    def test_status_word_in_name_beats_job_word(self):
        self.check(EVENT, "전역예정장병 취업활동지원", "전역예정장병")

    def test_income_only_counts_after_status(self):
        self.check(CORE, "생활 지원", "기준 중위소득 100% 이하")
        self.check(EVENT, "생활 지원", "한부모 가구 중 중위소득 60% 이하")

    def test_free_legal_aid_is_status_not_income(self):
        self.check(EVENT, "무료 소송대리 서비스(전시납북자가족)", "기준중위소득 125% 이하인 자")

    def test_listing_every_age_is_not_youth(self):
        self.check(INTEREST, "식생활교육 지원", "영유아, 청소년, 청년, 노인 등 전 국민")
        self.check(INTEREST, "생활 안내", "청소년, 청년, 노인 등 누구나")
        self.check(CORE, "교통비 지원", "만 19~34세 청년")

    def test_job_employer_and_other_region(self):
        self.check(EVENT, "퇴직수당", "사립학교 교직원")
        self.check(EVENT, "일자리전환 지원금", "디지털 전환 사업주")
        self.check(EVENT, "경남동행론", "경상남도 거주 중이고 연소득 3,500만원 이하")

    def test_open_to_everyone_is_interest_unless_local(self):
        self.check(INTEREST, "금융교육", "전국민")
        self.assertEqual(layer({"서비스명": "지역사랑상품권", "지원대상": "누구나", "소관기관명": "경기도 남양주시"})[0], CORE)

    def test_missing_text(self):
        self.assertEqual(layer({"서비스명": None, "지원대상": None}), (NONE, ""))


if __name__ == "__main__":
    unittest.main()
