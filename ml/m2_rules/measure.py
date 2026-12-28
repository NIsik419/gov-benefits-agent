#!/usr/bin/env python3
"""페르소나별 후보 수와 거르는 그룹 분포. 저장된 원본만 읽는다 (API 호출 없음).

  python ml/m2_rules/measure.py     # 마크다운 표를 화면에 출력
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "ml" / "m1_pipeline")]
from engine import CANDIDATE, EXCLUDED, GROUPS, INELIGIBLE, NEEDS_INFO, Profile, judge, spike  # noqa: E402
from store import Store  # noqa: E402


def load_personas(path: Path = ROOT / "eval" / "personas.v0.jsonl") -> list[tuple[dict, Profile]]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [(r, Profile(r["age"], r["gender"], r["income_percent"], frozenset(r["life"]), frozenset(r["household"]))) for r in rows]


def measure(rows: list[dict], profile: Profile) -> dict:
    status, failed, only, ids = Counter(), Counter(), Counter(), []
    for r in rows:
        d = judge(r, profile)
        status[d.status] += 1
        failed.update(d.failed)
        if len(d.failed) == 1:
            only[d.failed[0]] += 1
        if d.status == CANDIDATE:
            ids.append(r.get("서비스ID"))
    return {"status": status, "failed": failed, "only": only, "candidates": ids}


def table(head: list[str], rows: list[list]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(str, r)) + " |" for r in rows])


def main() -> None:
    store = Store(ROOT / "data")
    conds, info = store.load_rows("supportConditions"), {r["서비스ID"]: r for r in store.load_rows("serviceList")}
    pct, total = spike.pct, len(conds)
    results = [(p, measure(conds, prof)) for p, prof in load_personas()]
    personal = {i for i, r in info.items() if spike.is_personal(r)}
    target = {i for i in personal if any(spike.classify(info[i]))}

    print(f"조건 {total}건\n")
    print(table(["페르소나", "후보", "불가", "정보 부족", "제외(사업자)", "후보 중 사용자구분이 개인·가구", "후보 중 청년·구직"], [
        [p["name"], f"{m['status'][CANDIDATE]} ({pct(m['status'][CANDIDATE], total)})", m["status"][INELIGIBLE], m["status"][NEEDS_INFO],
         m["status"][EXCLUDED], len(personal & set(m["candidates"])), len(target & set(m["candidates"]))] for p, m in results]))
    judged = total - results[0][1]["status"][EXCLUDED]
    print(f"\n사업자 제외 뒤 {judged}건 기준, 그룹별로 떨어뜨린 서비스 수 (괄호: 그 그룹 하나 때문에 떨어진 수)\n")
    print(table(["페르소나", *GROUPS], [[p["name"], *(f"{m['failed'][g]} ({m['only'][g]})" for g in GROUPS)] for p, m in results]))
    excluded = {r["서비스ID"] for r in conds if judge(r, Profile()).status == EXCLUDED}
    print(f"\n제외된 {len(excluded)}건 중 사용자구분에 개인·가구가 있는 것: {len(excluded & personal)}건")
    print(f"세 페르소나 모두의 후보인 서비스: {len(set.intersection(*(set(m['candidates']) for _, m in results)))}건")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
