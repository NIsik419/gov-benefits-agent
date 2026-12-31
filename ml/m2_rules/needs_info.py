#!/usr/bin/env python3
"""'정보 부족'의 원인을 나누고, 거주 시군구를 물었을 때 얼마나 줄어드는지 잰다. API 호출 없음.

  python ml/m2_rules/needs_info.py
"""
from __future__ import annotations

import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import CANDIDATE, INELIGIBLE, NEEDS_INFO, SIGUNGU, UNKNOWN, Decision, Profile, Service, judge  # noqa: E402
from measure import ROOT, Store, load_personas, steps, table  # noqa: E402

SIGUNGU_UNKNOWN, MIXED, AGE_DIFF, INCOME_DIFF, OTHER = CAUSES = ("시군구 미입력", "겸용 재분류", "나이 불일치", "소득 불일치", "그 외")


def causes(d: Decision) -> frozenset[str]:
    """정보 부족 하나에 원인이 여럿일 수 있다. 엔진이 '모름'을 낸 그룹마다 하나씩 붙인다."""
    out = set()
    for r in d.results:
        if r.state == UNKNOWN:
            out.add(MIXED if r.group == "사업자"
                    else SIGUNGU_UNKNOWN if r.group == "지역" and r.reason.endswith("거주 시군구를 모름")
                    else AGE_DIFF if r.group == "나이" and r.note.startswith("코드와 원문의 나이가 다름")
                    else INCOME_DIFF if r.group == "소득" and r.note.startswith("코드와 원문의 소득이 다름")
                    else OTHER)
    return frozenset(out)


def breakdown(rows: list[dict], p: Profile, services: dict[str, Service]) -> dict[str, frozenset[str]]:
    """정보 부족인 서비스ID → 원인 집합."""
    out = {}
    for r in rows:
        d = judge(r, p, services[r["서비스ID"]])
        if d.status == NEEDS_INFO:
            out[r["서비스ID"]] = causes(d)
    return out


def ask_sigungu(rows: list[dict], p: Profile, services: dict[str, Service], ids: set[str]) -> dict[str, Counter]:
    """시군구마다 그곳에 산다고 답했을 때 ids 의 상태가 어떻게 되는지."""
    target = [r for r in rows if r["서비스ID"] in ids]
    return {gu: Counter(judge(r, replace(p, sigungu=gu), services[r["서비스ID"]]).status for r in target)
            for gu in SIGUNGU.get(p.sido, ())}


def spread(values: list[int]) -> str:
    return f"평균 {sum(values) / len(values):.0f} ({min(values)}~{max(values)})"


def main() -> None:
    store = Store(ROOT / "data")
    rows, services = store.load_rows("supportConditions"), list(steps(store.load_rows("serviceList")).values())[-1]
    people = load_personas()
    found = [breakdown(rows, prof, services) for _, prof in people]

    print("원인별 건수. 앞은 그 원인이 있는 건수, 괄호는 그 원인만 있는 건수 (그것만 풀리면 판정이 끝난다)\n")
    print(table(["페르소나", "정보 부족", *CAUSES], [[p["name"], len(f), *(
        f"{sum(c in v for v in f.values())} ({sum(v == {c} for v in f.values())})" for c in CAUSES)] for (p, _), f in zip(people, found)]))
    print("\n원인 조합\n")
    for (p, _), f in zip(people, found):
        print(f"- {p['name']}: " + ", ".join(f"{k} {v}" for k, v in Counter(" + ".join(c for c in CAUSES if c in v) for v in f.values()).most_common()))

    print("\n거주 시군구를 물었을 때 (그 시도의 모든 시군구를 하나씩 답으로 넣어 본 평균과 범위)\n")
    out = []
    for (p, prof), f in zip(people, found):
        if prof.sigungu:
            out.append([p["name"], len(f), "이미 답함", "-", "-", "-"])
            continue
        got = ask_sigungu(rows, prof, services, set(f)).values()
        left = [c[NEEDS_INFO] for c in got]
        out.append([p["name"], len(f), spread(left), f"{1 - sum(left) / len(left) / len(f):.0%}",
                    spread([c[CANDIDATE] for c in got]), spread([c[INELIGIBLE] for c in got])])
    print(table(["페르소나", "묻기 전 정보 부족", "물은 뒤 정보 부족", "감소", "후보로 바뀜", "불가로 바뀜"], out))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
