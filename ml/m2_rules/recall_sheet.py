#!/usr/bin/env python3
"""후보에서 빠진 서비스(정보 부족, 한 그룹만 탈락한 불가)에서 표본을 뽑아 재현율 측정용 시트를 만든다. API 호출 없음.

  python ml/m2_rules/recall_sheet.py     # → eval/recall-sheet.md

이미 있는 시트는 덮어쓰지 않는다. 후보 쪽 시트(labeling-sheet.md)와는 다른 파일이다.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import FAIL, INELIGIBLE, NEEDS_INFO, UNKNOWN, Decision, judge  # noqa: E402
from labeling_sheet import PERSONA, fingerprint, pick, quote  # noqa: E402
from measure import LABELED_STEP, ROOT, Store, load_personas, steps, table  # noqa: E402

SEED, SIZE = 42, 15


def populations(decisions: dict[str, Decision]) -> dict[str, set[str]]:
    """표본을 뽑을 두 집단. 둘 이상의 그룹에서 떨어진 불가는 넣지 않는다."""
    return {
        "정보 부족": {i for i, d in decisions.items() if d.status == NEEDS_INFO},
        "한 그룹만 탈락한 불가": {i for i, d in decisions.items() if d.status == INELIGIBLE and len(d.failed) == 1},
    }


def why(d: Decision) -> str:
    """후보가 되지 못한 이유만. 탈락을 먼저, 보류(모름)를 다음에 적는다."""
    label = {FAIL: "탈락", UNKNOWN: "보류"}
    return "\n".join(f"  - {label[s]} · {r.group}: {r.reason}" for s in (FAIL, UNKNOWN) for r in d.results if r.state == s)


def item(no: str, info: dict, d: Decision) -> str:
    return f"""### {no}. {info['서비스명'].strip()}

- 서비스ID: {info['서비스ID']} ([정부24 원문]({info['상세조회URL']}))
- 소관기관: {info['소관기관명']}
- 신청기한: {' '.join(str(info['신청기한'] or '(비어 있음)').split())}
- 판정: {d.status}
- 탈락·보류 사유:
{why(d)}
- 지원대상 원문:

{quote(str(info['지원대상'] or '(비어 있음)'))}

| 라벨 (맞음 / 아님 / 애매함) | 이유 |
|---|---|
|  |  |
"""


def build(persona: dict, pops: dict[str, set], chosen: dict[str, list[str]], decisions: dict, info: dict, run_ids: dict, seed: int) -> str:
    who = (f"{persona['age']}세 {persona['gender']}, {persona['sido']} {persona['sigungu'] or ''} 거주, 기준중위소득 {persona['income_percent']}%, "
           f"{'·'.join(persona['life'])}, {'·'.join(persona['household'])}")
    out = [f"# 재현율 시트: {persona['name']}의 후보에서 빠진 서비스 {sum(map(len, chosen.values()))}건", "",
           "규칙 엔진이 후보로 내지 않은 서비스 중에 이 사람이 받을 수 있는 것이 있는지 사람이 확인한다. 라벨과 이유는 사람이 직접 채운다.", "",
           f"**가상 인물:** {who}", "",
           "**라벨 기준** ([후보 시트](labeling-sheet.md)와 같다. 판정이 아니라 지원대상 원문을 기준으로 단다)", "",
           "- 맞음: 원문의 요건을 위 정보만으로 모두 채운다. 엔진이 놓친 서비스라는 뜻이다.",
           "- 아님: 원문의 요건 중 분명히 어긋나는 것이 있다.",
           "- 애매함: 위 정보만으로는 알 수 없는 요건이 있거나, 원문이 모호하다.", "",
           "거주지가 다르다는 사유는 원문에 지역이 없어도 소관기관을 보고 판단한다.", "",
           "**표본 추출**", ""]
    out.append(table(["집단", "전체", "표본", "지문"], [[k, len(v), len(chosen[k]), f"`{fingerprint(v)}`"] for k, v in pops.items()]))
    out += ["", f"- 방법: 집단마다 서비스ID를 오름차순으로 정렬하고 `random.Random({seed}).sample(ids, 표본 수)`. 단순 무작위, 뽑힌 순서대로 적음",
            f"- 데이터: 목록 `{run_ids['serviceList']}`, 조건 `{run_ids['supportConditions']}`",
            "- 다시 만들기: `python ml/m2_rules/recall_sheet.py --out <다른 파일>`. 지문이 같으면 같은 표본이다",
            "- 두 집단의 크기가 크게 다르므로 라벨을 합쳐서 비율을 내지 않는다. 집단별 비율에 집단 크기를 곱해 어림한다", ""]
    for letter, (name, ids) in zip("AB", chosen.items()):
        out += [f"## {letter}. {name} ({len(ids)}건)", ""]
        out += [item(f"{letter}{i}", info[s], decisions[s]) for i, s in enumerate(ids, 1)]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--size", type=int, default=SIZE, help="집단마다 뽑을 수")
    ap.add_argument("--out", type=Path, default=ROOT / "eval" / "recall-sheet.md")
    a = ap.parse_args(argv)
    if a.out.exists():
        print(f"{a.out} 이 이미 있습니다. 라벨을 지키려고 덮어쓰지 않습니다. --out 으로 다른 파일을 지정하세요.", file=sys.stderr)
        return 1
    store = Store(ROOT / "data")
    info = {r["서비스ID"]: r for r in store.load_rows("serviceList")}
    services = steps(list(info.values()))[LABELED_STEP]
    persona, profile = next((p, q) for p, q in load_personas() if p["id"] == PERSONA)
    decisions = {r["서비스ID"]: judge(r, profile, services[r["서비스ID"]]) for r in store.load_rows("supportConditions")}
    pops = populations(decisions)
    chosen = {k: pick(v, a.size, a.seed) for k, v in pops.items()}
    a.out.write_text(build(persona, pops, chosen, decisions, info, store.latest(), a.seed), encoding="utf-8", newline="\n")
    print(f"→ {a.out}")
    for k, v in pops.items():
        of = lambda ids: dict(Counter(" + ".join(decisions[i].failed or decisions[i].unknown) for i in ids).most_common())  # noqa: E731
        print(f"{k}: 전체 {len(v)} {of(v)} / 표본 {len(chosen[k])} {of(chosen[k])}")
    print("둘 이상의 그룹에서 떨어진 불가:", sum(len(d.failed) > 1 for d in decisions.values()))
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
