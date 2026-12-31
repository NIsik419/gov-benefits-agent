#!/usr/bin/env python3
"""규칙을 하나씩 더하며 페르소나별 후보 수를 잰다. 저장된 원본만 읽는다 (API 호출 없음).

  python ml/m2_rules/measure.py     # 마크다운 표를 화면에 출력
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import CANDIDATE, EXCLUDED, GROUPS, INELIGIBLE, NEEDS_INFO, Profile, Service, judge, spike  # noqa: E402
import region  # noqa: E402
from store import Store  # noqa: E402

LABELED_STEP = "3. + 나이 불일치 표시"  # 라벨링 시트의 표본을 뽑은 규칙. 시트는 이 단계에 고정한다
STATUSES = (CANDIDATE, NEEDS_INFO, INELIGIBLE, EXCLUDED)


def load_personas(path: Path = ROOT / "eval" / "personas.v1.jsonl") -> list[tuple[dict, Profile]]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [(r, Profile(r["age"], r["gender"], r["income_percent"], frozenset(r["life"]), frozenset(r["household"]),
                        r["sido"], r["sigungu"])) for r in rows]


def steps(list_rows: list[dict]) -> dict[str, dict[str, Service]]:
    """단계 이름 → 서비스ID별 Service. 뒤 단계는 앞 단계의 규칙을 모두 포함한다."""
    table = region.code_table(list_rows)
    full = {r["서비스ID"]: Service(region.resolve(r, table), spike.is_personal(r), str(r["지원대상"] or "")) for r in list_rows}
    return {
        "0. 조건 코드만 (v0)": {i: Service() for i in full},
        "1. + 지역 필터": {i: Service(region=s.region) for i, s in full.items()},
        "2. + 개인·사업자 겸용 재분류": {i: Service(s.region, s.personal) for i, s in full.items()},
        LABELED_STEP: {i: replace(s, check_income=False) for i, s in full.items()},
        "4. + 소득 불일치 표시": full,
    }


def measure(rows: list[dict], profile: Profile, services: dict[str, Service] | None = None) -> dict:
    status, failed, only, unknown, ids = Counter(), Counter(), Counter(), Counter(), {}
    for r in rows:
        sid = r.get("서비스ID")
        d = judge(r, profile, services[sid] if services else Service())
        status[d.status] += 1
        failed.update(d.failed)
        if len(d.failed) == 1:
            only[d.failed[0]] += 1
        if d.status == NEEDS_INFO:
            unknown[" + ".join(d.unknown)] += 1
        ids.setdefault(d.status, set()).add(sid)
    return {"status": status, "failed": failed, "only": only, "unknown": unknown, "ids": ids, "candidates": ids.get(CANDIDATE, set())}


def table(head: list[str], rows: list[list]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(str, r)) + " |" for r in rows])


def main() -> None:
    store = Store(ROOT / "data")
    conds, info = store.load_rows("supportConditions"), store.load_rows("serviceList")
    plan, people, total = steps(info), load_personas(), len(conds)
    results = {name: [measure(conds, prof, svc) for _, prof in people] for name, svc in plan.items()}
    first, last = list(results.values())[0], list(results.values())[-1]

    print(f"조건 {total}건\n")
    for i, (p, _) in enumerate(people):
        print(f"### {p['name']} ({p['sido']} {p['sigungu'] or '시군구 모름'})\n")
        print(table(["단계", *STATUSES, "후보 비율"], [[name, *(ms[i]["status"][s] for s in STATUSES),
                    spike.pct(ms[i]["status"][CANDIDATE], total)] for name, ms in results.items()]), "\n")
    print("마지막 단계에서 그룹별로 떨어뜨린 수 (괄호: 그 그룹 하나 때문에 떨어진 수)\n")
    print(table(["페르소나", *GROUPS[:-1]], [[p["name"], *(f"{m['failed'][g]} ({m['only'][g]})" for g in GROUPS[:-1])]
                                         for (p, _), m in zip(people, last)]))
    print("\n마지막 단계의 정보 부족 사유\n")
    for (p, _), m in zip(people, last):
        print(f"- {p['name']}: " + ", ".join(f"{k} {v}" for k, v in m["unknown"].most_common()))
    common = [len(set.intersection(*(m["candidates"] for m in ms))) for ms in (first, last)]
    print(f"\n세 페르소나 공통 후보: {common[0]} → {common[1]}")

    mixed = {r["서비스ID"] for r in info if spike.is_personal(r)} & first[0]["ids"][EXCLUDED]
    print(f"\n개인·사업자 겸용 {len(mixed)}건의 마지막 상태\n")
    print(table(["페르소나", *STATUSES], [[p["name"], *(len(mixed & m["ids"].get(s, set())) for s in STATUSES)] for (p, _), m in zip(people, last)]))

    for title, before, after in zip(("나이", "소득"), list(results.values())[2:], list(results.values())[3:]):
        print(f"\n{title} 불일치 표시로 바뀐 서비스\n")
        print(table(["페르소나", "후보 → 정보 부족", "불가 → 정보 부족"], [
            [p["name"], len(a["candidates"] & b["ids"].get(NEEDS_INFO, set())), len(a["ids"].get(INELIGIBLE, set()) & b["ids"].get(NEEDS_INFO, set()))]
            for (p, _), a, b in zip(people, before, after)]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
