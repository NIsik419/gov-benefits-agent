"""규칙 엔진: 지원조건 코드로 1차 판정하고, 서비스 정보(Service)를 주면 지역과 원문의 나이·소득도 본다.

규칙 (공식 명세가 아니라 기존 구현 2곳의 해석, M0 실험 기록 참고)
  - 그룹 안은 OR, 그룹 사이는 AND
  - '해당사항없음'이 켜진 그룹은 누구나 통과. 그룹의 코드가 전부 켜져도 누구나 통과
  - 코드가 하나도 안 켜진 그룹은 통과시키되 '조건 없음인지 누락인지 모름'을 메모로 남긴다
  - 사업자 코드가 하나라도 켜진 서비스는 개인 판정에서 빼고 사유를 남긴다.
    단 사용자구분에 개인·가구가 있으면 빼지 않고 '정보 부족'으로 둔다
  - 지역: 전국은 통과. 시도가 다르면 탈락. 시도만 알고 시군구를 모르면 시군구 서비스는 '모름'
  - 코드 나이와 지원대상 원문 나이가 다르면 '모름'. 둘 다 이 사람을 받지 않을 때만 탈락
  - 소득 코드와 원문의 중위소득 상한이 다를 때도 같다. 구간이 같아도 이 사람의 결과가 갈리면 '모름'
  - 탈락이 모름보다 먼저다

'후보'는 코드로는 떨어지지 않았다는 뜻이지 '받을 수 있다'는 뜻이 아니다.
지원대상 원문은 나이와 중위소득 상한만 읽는다. 원문 추출 결과만으로 떨어뜨리지 않는다 (ADR-0001).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

ML = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ML / "m2_rules"), str(ML / "m1_pipeline"), str(ML / "m0_spike")]
import age_text  # noqa: E402
import income_text  # noqa: E402
import spike  # noqa: E402  (조건 코드 이름과 그룹 정의)
from region import SIGUNGU, Region  # noqa: E402

CANDIDATE, NEEDS_INFO, INELIGIBLE, EXCLUDED = "후보", "정보 부족", "불가", "제외"
PASS, FAIL, UNKNOWN = "통과", "탈락", "모름"
GROUPS = ("지역", "나이", "성별", "소득", "생애·직업", "가구", "사업자")
SIDOS = {*SIGUNGU, "세종특별자치시", "제주특별자치도"}
NO_UPPER_AGE = 120  # 이 값 이상은 상한 없음으로 쓴다

NAMES = spike.CONDITION_CODES
CODE_OF = {name: code for code, name in NAMES.items()}
CODES = {g: spike.group_codes(d, NAMES) for g, d in spike.CONDITION_GROUPS.items()}
BUSINESS_CODES = [c for g, d in spike.CONDITION_GROUPS.items() if d["business"] for c in CODES[g]]
INCOME_UPPER = ((50, "JA0201"), (75, "JA0202"), (100, "JA0203"), (200, "JA0204"))


@dataclass(frozen=True)
class Profile:
    """None 은 '아직 묻지 않음', 빈 집합은 '해당하는 것이 없음'. 둘은 판정이 다르다."""
    age: int | None = None
    gender: str | None = None            # "남성" | "여성"
    income_percent: float | None = None  # 기준중위소득 대비 %
    life: frozenset[str] | None = None        # 예: {"구직자/실업자"}
    household: frozenset[str] | None = None   # 예: {"1인가구", "무주택세대"}
    sido: str | None = None              # 예: "경기도"
    sigungu: str | None = None           # 예: "남양주시"

    def __post_init__(self):
        if self.sido not in (None, *SIDOS):
            raise ValueError(f"모르는 시도: {self.sido}")
        if self.sigungu and self.sigungu not in SIGUNGU.get(self.sido, ()):
            raise ValueError(f"{self.sido}에 없는 시군구: {self.sigungu}")
        if self.gender not in (None, "남성", "여성"):
            raise ValueError(f"모르는 성별: {self.gender}")
        for group, traits in (("생애·직업", self.life), ("가구", self.household)):
            allowed = {NAMES[c] for c in CODES[group] if c != spike.CONDITION_GROUPS[group]["none"]}
            if bad := set(traits or ()) - allowed:  # 오타가 조용히 '탈락'이 되지 않게 한다
                raise ValueError(f"{group}에 없는 값: {sorted(bad)}")


@dataclass(frozen=True)
class Service:
    """조건 코드 밖의 서비스 정보. None 인 항목은 판정에 쓰지 않는다."""
    region: Region | None = None
    personal: bool | None = None      # 사용자구분에 개인·가구가 있는가
    target_text: str | None = None    # 지원대상 원문
    check_income: bool = True         # 원문의 중위소득 상한도 비교할까 (라벨 당시 규칙을 재현할 때만 끈다)


@dataclass(frozen=True)
class GroupResult:
    group: str
    state: str
    reason: str
    note: str = ""


@dataclass(frozen=True)
class Decision:
    status: str
    results: tuple[GroupResult, ...] = ()
    reason: str = ""
    failed: tuple[str, ...] = field(default=())
    unknown: tuple[str, ...] = field(default=())


def judge_age(row: dict, age: int | None) -> GroupResult:
    lo, hi = row.get("JA0110"), row.get("JA0111")
    if lo is None and hi is None:
        return GroupResult("나이", PASS, "나이 값 없음", "조건 없음인지 누락인지 모름")
    lo = int(lo or 0)
    hi = NO_UPPER_AGE if hi is None else int(hi)
    if lo <= 0 and hi >= NO_UPPER_AGE:
        return GroupResult("나이", PASS, "나이 제한 없음")
    label = f"{lo}세 이상" if hi >= NO_UPPER_AGE else f"{lo}~{hi}세"
    if age is None:
        return GroupResult("나이", UNKNOWN, f"{label} 대상, 나이를 모름")
    ok = lo <= age and (hi >= NO_UPPER_AGE or age <= hi)
    return GroupResult("나이", PASS if ok else FAIL, f"{label} 대상, {age}세")


def judge_age_with_text(row: dict, age: int | None, text: str) -> GroupResult:
    """코드 나이로 판정하되 원문 나이와 다르면 '모름'으로 바꾼다."""
    by_code = judge_age(row, age)
    written = age_text.extract(text)
    if not written or not age_text.differs(row.get("JA0110"), row.get("JA0111"), written):
        return by_code
    note = f"코드와 원문의 나이가 다름 (원문: {written.quote})"
    if by_code.state == FAIL and not written.allows(age):
        return GroupResult("나이", FAIL, by_code.reason, note)
    return GroupResult("나이", UNKNOWN, f"{note}, 코드: {row.get('JA0110')}~{row.get('JA0111')}", note)


def judge_region(region: Region, p: Profile) -> GroupResult:
    if region.level == "전국":
        return GroupResult("지역", PASS, "전국", region.note)
    if region.level == "미상":
        return GroupResult("지역", UNKNOWN, "지역을 판별하지 못함", region.note)
    label = " ".join(filter(None, (region.sido, region.sigungu)))
    if p.sido is None:
        return GroupResult("지역", UNKNOWN, f"{label} 서비스, 거주지를 모름")
    if p.sido != region.sido or (region.sigungu and p.sigungu and p.sigungu != region.sigungu):
        return GroupResult("지역", FAIL, f"{label} 서비스, 거주지 {p.sido} {p.sigungu or ''}".rstrip())
    if region.sigungu and not p.sigungu:
        return GroupResult("지역", UNKNOWN, f"{label} 서비스, 거주 시군구를 모름")
    return GroupResult("지역", PASS, label)


def judge_codes(row: dict, group: str, mine: set[str] | None) -> GroupResult:
    """체크박스형 그룹 하나. mine 은 사용자가 가진 코드 집합, None 이면 모름."""
    none = spike.CONDITION_GROUPS[group]["none"]
    subs = [c for c in CODES[group] if c != none]
    on = [c for c in subs if spike.is_on(row.get(c))]
    if none and spike.is_on(row.get(none)):
        return GroupResult(group, PASS, "해당사항없음", "다른 코드도 함께 켜져 있음" if on else "")
    if not on:
        return GroupResult(group, PASS, "켜진 코드 없음", "조건 없음인지 누락인지 모름")
    if len(on) == len(subs):
        return GroupResult(group, PASS, "모든 코드가 켜짐")
    label = "·".join(NAMES[c] for c in on)
    if mine is None:
        return GroupResult(group, UNKNOWN, f"{label} 대상, 해당 여부를 모름")
    hit = [NAMES[c] for c in on if c in mine]
    return GroupResult(group, PASS, f"{'·'.join(hit)} 해당") if hit else GroupResult(group, FAIL, f"{label} 대상, 해당 없음")


def judge_income_with_text(row: dict, percent: float | None, text: str) -> GroupResult:
    """소득 코드로 판정하되 원문의 중위소득 상한과 다르면 '모름'으로 바꾼다."""
    by_code = judge_codes(row, "소득", None if percent is None else {income_code(percent)})
    limit = income_text.extract(text)
    if not limit:
        return by_code
    on = {c for c in CODES["소득"] if spike.is_on(row.get(c))}
    split = percent is not None and (by_code.state == PASS) != limit.allows(percent)
    if not split and not income_text.differs(on, limit):
        return by_code
    note = f"코드와 원문의 소득이 다름 (원문: {limit.quote})"
    if by_code.state == FAIL and not limit.allows(percent):
        return GroupResult("소득", FAIL, by_code.reason, note)
    codes = "·".join(NAMES[c] for c in CODES["소득"] if c in on) or "없음"
    return GroupResult("소득", UNKNOWN, f"{note}, 코드: {codes}", note)


def income_code(percent: float) -> str:
    return next((code for upper, code in INCOME_UPPER if percent <= upper), "JA0205")


def _codes(names) -> set[str] | None:
    return None if names is None else {CODE_OF[n] for n in names}


def judge(row: dict, p: Profile, service: Service = Service()) -> Decision:
    """supportConditions 한 행을 판정한다. service 를 주지 않으면 조건 코드만 본다 (v0)."""
    biz = "·".join(NAMES[c] for c in BUSINESS_CODES if spike.is_on(row.get(c)))
    if biz and not service.personal:
        return Decision(EXCLUDED, reason=f"사업자 조건이 있는 서비스: {biz}")
    results = (
        *([judge_region(service.region, p)] if service.region else []),
        judge_age(row, p.age) if service.target_text is None else judge_age_with_text(row, p.age, service.target_text),
        judge_codes(row, "성별", _codes({p.gender}) if p.gender else None),
        judge_income_with_text(row, p.income_percent, service.target_text) if service.target_text and service.check_income
        else judge_codes(row, "소득", None if p.income_percent is None else {income_code(p.income_percent)}),
        judge_codes(row, "생애·직업", _codes(p.life)),
        judge_codes(row, "가구", _codes(p.household)),
        *([GroupResult("사업자", UNKNOWN, f"개인·가구와 사업자를 함께 받는 서비스 ({biz}), 원문 확인 필요")] if biz else []),
    )
    failed = tuple(r.group for r in results if r.state == FAIL)
    unknown = tuple(r.group for r in results if r.state == UNKNOWN)
    status = INELIGIBLE if failed else NEEDS_INFO if unknown else CANDIDATE
    reason = "; ".join(f"{r.group}: {r.reason}" for r in results if r.state == (FAIL if failed else UNKNOWN))
    return Decision(status, results, reason, failed, unknown)
