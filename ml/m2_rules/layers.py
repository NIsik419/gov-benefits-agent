#!/usr/bin/env python3
"""서비스를 보여 주는 방식에 따라 네 층으로 나눈다. 자격 판정(engine.py)은 바꾸지 않는다. API 호출 없음.

  python ml/m2_rules/layers.py            # 층별 건수
  python ml/m2_rules/layers.py --list 1   # 그 층의 서비스 목록

키워드로만 나누는 1차 분류다. 어느 규칙에도 걸리지 않으면 미분류로 남긴다.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import ROOT, Store, load_personas, steps, table  # noqa: E402
from engine import CANDIDATE, NEEDS_INFO, judge  # noqa: E402

CORE, INTEREST, EVENT, ADMIN, NONE = LAYERS = ("1 핵심 추천", "2 관심", "3 사건·신분", "4 행정 서비스", "미분류")
PERSONA = "v1-jobseeker"

ADMIN_NAME = re.compile(r"심사|적성검사|점검|발급|면허|허가|귀화|검정|증명|열람|신고|민원|출원")
INTEREST_ANY = re.compile(r"한식|음식관광|동물|산림|숲|목재|펠릿|스포츠|체육|수산|어업|농업|농촌|영농|축산|원예|예술|공연|영화|관광|여행|도서관|박물관|캠핑")
STATUS = re.compile(
    r"피해|유족|유가족|유공|전사자|보훈|참전|의사상자|상이자|장병|군인|제대|폭력|범죄|재해|재난|위기|환자|질환|장애|"
    r"채무|폐업|재창업|소상공인|사업자|사업주|기업|법인|택시|근로자|노동자|비정규직|"
    r"한부모|조손|다문화|북한이탈|외국인|임산부|임신|출산|신생아|영유아|아동|어린이|청소년|고등학교|마이스터고|중학|초등|재학|학생|"
    r"노인|어르신|여성|수급자|성실납세|자원봉사|사회적 약자|경유차|주변지역|주민의")
CORE_STRONG = re.compile(r"청년|구직|미취업|실업|취업|일자리")
CORE_WEAK = re.compile(r"중위소득|저소득|소득\s*\d+\s*분위|경기도(?:에|민| 거주| 내)|남양주|도내")


def layer(row: dict) -> tuple[str, str]:
    """(층, 근거). 위에서부터 먼저 걸린 규칙을 쓴다.

    이름은 서비스의 성격을, 지원대상은 요건을 말한다. 요건에는 "연체가 없는 사람"처럼 신분 낱말이 곁가지로 나오므로,
    신분 낱말은 이름에 있을 때 먼저 보고, 지원대상에만 있으면 청년·구직 낱말보다 뒤에 본다."""
    name, target = str(row.get("서비스명") or ""), str(row.get("지원대상") or "")
    for where, text, rule, out in (("이름", name, ADMIN_NAME, ADMIN), ("이름", name, INTEREST_ANY, INTEREST), ("이름", name, STATUS, EVENT),
                                   ("이름", name, CORE_STRONG, CORE), ("대상", target, CORE_STRONG, CORE),
                                   ("대상", target, INTEREST_ANY, INTEREST), ("대상", target, STATUS, EVENT), ("대상", target, CORE_WEAK, CORE)):
        if m := rule.search(text):
            return out, f"{where}: {m[0]}"
    return NONE, ""


def load() -> dict[str, dict[str, dict]]:
    """{판정: {서비스ID: 목록 행}}. 후보와 정보 부족만."""
    store = Store(ROOT / "data")
    info = {r["서비스ID"]: r for r in store.load_rows("serviceList")}
    services = list(steps(list(info.values())).values())[-1]
    profile = next(q for p, q in load_personas() if p["id"] == PERSONA)
    out: dict[str, dict[str, dict]] = {CANDIDATE: {}, NEEDS_INFO: {}}
    for r in store.load_rows("supportConditions"):
        i = r["서비스ID"]
        if (s := judge(r, profile, services[i]).status) in out:
            out[s][i] = info[i]
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", choices=["1", "2", "3", "4", "0"], help="그 층의 서비스를 나열 (0은 미분류)")
    a = ap.parse_args(argv)
    groups = load()
    if a.list:
        want = LAYERS[int(a.list) - 1]
        for status, rows in groups.items():
            for i, r in sorted(rows.items()):
                if (got := layer(r))[0] == want:
                    print(f"{status} | {i} | {r['서비스명'].strip()} | {r['소관기관명']} | {got[1]}")
        return
    print(table(["판정", "전체", *LAYERS], [[s, len(rows), *(f"{c[l]} ({c[l] / len(rows):.0%})" for l in LAYERS)]
                                          for s, rows in groups.items() for c in [Counter(layer(r)[0] for r in rows.values())]]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
