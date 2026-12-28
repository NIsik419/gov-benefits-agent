#!/usr/bin/env python3
"""소관기관명 → 지역 판별 규칙 초안과 예외 목록.

시군구 이름표(sigungu.json)는 목록 API의 소관기관유형 '시군구' 기관명에서 뽑았다 (2026-12-28, 227곳).
다시 만들기: python ml/m1_pipeline/region.py --rebuild

규칙 (위에서부터 먼저 맞는 것)
  E  예외 목록에 이름이 있으면 그 값
  R1 중앙행정기관·공공기관 → 전국
  R2 시도 정식 이름으로 시작 → 그 시도. 바로 뒤에 그 시도의 시군구 이름이 오면 시군구까지
  R3 시군구 정식 이름으로 시작 → 전국에 하나뿐일 때만. 둘 이상이면 미상
  R4 시도 줄임말로 시작 (서울, 경기, 전남 …) → 그 시도. 뒤에 시군구 정식 이름이 오면 시군구까지
  R5 시군구 이름에서 시·군·구를 뗀 말로 시작 (고양, 마포 …) → 전국에 하나뿐일 때만
  R6 못 찾으면 미상. 짐작해서 채우지 않는다

주의: 기관이 있는 곳이지 지원 대상 지역이 아니다. 전국 기관도 특정 지역 주민만 지원할 수 있다.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIGUNGU_PATH = HERE / "sigungu.json"
GWANGJU_JEONNAM = "전남광주통합특별시"

SHORT_SIDO = {
    "서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "대전": "대전광역시",
    "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도", "충북": "충청북도",
    "충남": "충청남도", "전북": "전북특별자치도", "전남": GWANGJU_JEONNAM, "광주": GWANGJU_JEONNAM,
    "경북": "경상북도", "경남": "경상남도", "제주": "제주특별자치도",
}
# 행정구역 개편 전 이름. 옛 이름이 남은 기관명·원문을 새 이름으로 잇는다.
OLD_SIDO = {"전라남도": GWANGJU_JEONNAM, "광주광역시": GWANGJU_JEONNAM, "전라북도": "전북특별자치도", "강원도": "강원특별자치도"}

# 이름만으로는 틀리거나 못 찾는 기관. (시도, 시군구, 근거)
EXCEPTIONS: dict[str, tuple[str, str | None, str]] = {
    "재단법인세종문화회관": ("서울특별시", None, "세종은 도시가 아니라 시설 이름. 문의처 지역번호 02"),
    "재단법인고성교육재단": ("경상남도", "고성군", "고성군은 강원·경남 두 곳. 문의처 지역번호 055"),
    "광주도시관리공사": ("경기도", "광주시", "옛 광주광역시가 아님. 근거 조례가 '광주시 주차장 조례', 기관코드가 경기도 광주시"),
    "인천광역시남제물포구도시관리공단": ("인천광역시", "남동구", "문의처가 남동구도시관리공단. 동구→제물포구 일괄 치환 때 '남동구'까지 바뀐 것으로 추정"),
    "남도장학회": (GWANGJU_JEONNAM, None, "이름에 지역명이 없음. 남도학숙 운영, 문의처 061"),
    "(재)녹색에너지연구원": (GWANGJU_JEONNAM, None, "이름에 지역명이 없음. 대상이 전라남도 거주 청년"),
    "(재)한국전통문화전당": ("전북특별자치도", "전주시", "이름에 지역명이 없음. 문의처 063, 기관코드가 전주시"),
    "(주)벡스코": ("부산광역시", None, "이름에 지역명이 없음. 문의처 051"),
}
# 전국 기관이지만 원문에서 특정 지역 주민 대상 서비스를 확인한 곳. 지역 필터에서 원문 확인이 필요하다.
NATIONAL_CHECK = {"(주)강원랜드": "정선·태백·영월·삼척 등 폐광지역 대상 서비스", "국립호남권생물자원관": "목포시 고하도 주민 감면"}

_CORP = re.compile(r"^(?:\(재\)|\(주\)|\(사\)|재단법인|사단법인|주식회사|농업회사법인)\s*")


@dataclass(frozen=True)
class Region:
    level: str  # 전국 | 시도 | 시군구 | 미상
    sido: str | None = None
    sigungu: str | None = None
    rule: str = ""
    note: str = ""


def load_sigungu() -> dict[str, list[str]]:
    return json.loads(SIGUNGU_PATH.read_text(encoding="utf-8"))


SIGUNGU = load_sigungu() if SIGUNGU_PATH.exists() else {}


def _match(text: str, names) -> str | None:
    """text 가 시작하는 이름 중 가장 긴 것."""
    return max((n for n in names if text.startswith(n)), key=len, default=None)


def _in_sido(sido: str, rest: str, rule: str, note: str = "") -> Region:
    gu = _match(rest.strip(), SIGUNGU.get(sido, []))
    return Region("시군구" if gu else "시도", sido, gu, rule, note)


def _unique(name: str, pairs: list[tuple[str, str]], rule: str) -> Region:
    if len(pairs) == 1:
        return Region("시군구", *pairs[0], rule)
    return Region("미상", rule=rule, note=f"'{name}' 후보 {len(pairs)}곳: " + ", ".join(" ".join(p) for p in pairs))


def region_by_name(agency: str, agency_type: str) -> Region:
    agency = agency.strip()
    if agency in EXCEPTIONS:
        sido, gu, why = EXCEPTIONS[agency]
        return Region("시군구" if gu else "시도", sido, gu, "E", why)
    if agency_type in ("중앙행정기관", "공공기관"):
        return Region("전국", rule="R1", note=NATIONAL_CHECK.get(agency, ""))
    name = _CORP.sub("", agency)

    sidos = {**{s: s for s in SHORT_SIDO.values()}, **OLD_SIDO}
    if s := _match(name, sidos):
        return _in_sido(sidos[s], name[len(s):], "R2")

    pairs = [(sido, gu) for sido, gus in SIGUNGU.items() for gu in gus]
    if g := _match(name, {gu for _, gu in pairs}):
        return _unique(g, [p for p in pairs if p[1] == g], "R3")

    if s := _match(name, SHORT_SIDO):
        note = f"통합 전 '{s}' 지역만 담당할 수 있음" if s in ("전남", "광주") else ""
        return _in_sido(SHORT_SIDO[s], name[len(s):], "R4", note)

    # '중구'의 '중'처럼 한 글자만 남으면 아무 이름에나 걸리므로 뺀다
    if g := _match(name, {gu[:-1] for _, gu in pairs if len(gu) > 2}):
        return _unique(g, [p for p in pairs if p[1][:-1] == g], "R5")
    return Region("미상", rule="R6", note="이름에 지역명이 없음")


def code_table(rows: list[dict]) -> dict[str, tuple[str, str | None]]:
    """소관기관코드 → 지역. 지방공기업·출연기관은 모(母)지자체와 같은 코드를 쓴다. 이름 규칙의 검산용."""
    table = {}
    for r in rows:
        if r["소관기관유형"] in ("광역시도", "시군구"):
            sido, _, gu = r["소관기관명"].partition(" ")
            table[r["소관기관코드"]] = (sido, gu or None)
    return table


def resolve(row: dict, table: dict[str, tuple[str, str | None]]) -> Region:
    """서비스의 지역. 기관코드가 먼저, 코드로 모르면 이름 규칙. 둘이 다르면 미상으로 둔다."""
    named = region_by_name(row["소관기관명"], row["소관기관유형"])
    if row["소관기관코드"] not in table:  # 중앙행정기관·공공기관·교육청
        return named
    sido, gu = table[row["소관기관코드"]]
    if named.level != "미상" and (named.sido, named.sigungu) != (sido, gu):
        return Region("미상", rule="C", note=f"기관코드는 {sido} {gu or ''}, 이름은 {named.sido} {named.sigungu or ''}")
    return Region("시군구" if gu else "시도", sido, gu, "C")


def validate(rows: list[dict]) -> dict:
    """지방공기업·출연기관의 이름 규칙 결과를 기관코드와 대조한다. 기관 단위."""
    table = code_table(rows)
    agencies = {(r["소관기관명"], r["소관기관유형"], r["소관기관코드"]) for r in rows
                if r["소관기관유형"] in ("지방공기업", "지방출자_출연기관")}
    out = {"agencies": len(agencies), "no_code": [], "agree": 0, "unknown": [], "mismatch": []}
    for name, typ, code in sorted(agencies):
        got = region_by_name(name, typ)
        if code not in table:
            out["no_code"].append((name, code))
        elif got.level == "미상":
            out["unknown"].append((name, table[code], got.note))
        elif (got.sido, got.sigungu) == table[code]:
            out["agree"] += 1
        else:
            out["mismatch"].append((name, (got.sido, got.sigungu), table[code], got.rule))
    return out


def rebuild_sigungu(rows: list[dict]) -> dict[str, list[str]]:
    out: dict[str, set] = {}
    for r in rows:
        if r["소관기관유형"] == "시군구":
            sido, gu = r["소관기관명"].split(" ", 1)
            out.setdefault(sido, set()).add(gu)
    return {s: sorted(g) for s, g in sorted(out.items())}


if __name__ == "__main__":
    from store import Store
    sys.stdout.reconfigure(encoding="utf-8")
    list_rows = Store(Path("data")).load_rows("serviceList")
    if "--rebuild" in sys.argv:
        SIGUNGU = rebuild_sigungu(list_rows)
        SIGUNGU_PATH.write_text(json.dumps(SIGUNGU, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    result = validate(list_rows)
    for k, v in result.items():
        print(k, v if isinstance(v, int) else len(v))
        for x in v if isinstance(v, list) else []:
            print("   ", x)
