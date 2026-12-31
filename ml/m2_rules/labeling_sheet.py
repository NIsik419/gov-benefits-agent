#!/usr/bin/env python3
"""후보에서 무작위 표본을 뽑아 사람이 채울 라벨링 시트를 만든다. API 호출 없음.

  python ml/m2_rules/labeling_sheet.py     # → eval/labeling-sheet.md

이미 있는 시트는 덮어쓰지 않는다 (직접 단 라벨이 지워지지 않게). 표본만 다시 확인하려면 --out 으로 다른 파일에 쓴다.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import CANDIDATE, Decision, judge  # noqa: E402
from measure import LABELED_STEP, ROOT, Store, load_personas, measure, steps  # noqa: E402

SEED, SIZE, PERSONA = 42, 30, "v1-jobseeker"


def fingerprint(ids) -> str:
    """후보 집합의 지문. 데이터나 규칙이 바뀌면 달라진다."""
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:12]


def pick(ids, n: int, seed: int) -> list[str]:
    """서비스ID를 정렬한 뒤 뽑는다. 수집 순서가 달라도 후보가 같으면 표본도 같다."""
    return random.Random(seed).sample(sorted(ids), n)


def quote(text: str) -> str:
    """원문의 줄바꿈은 살리고, 기호가 마크다운 서식으로 바뀌지 않게 한다."""
    lines = [re.sub(r"([\\`*_~\[\]#|])", r"\\\1", html.escape(l.strip(), quote=False)) for l in text.strip().splitlines()]
    return "> " + "<br>".join(l for l in lines if l)


def reasons(d: Decision) -> str:
    return "\n".join(f"  - {r.group}: {r.reason}" + (f" ({r.note})" if r.note else "") for r in d.results)


def item(i: int, info: dict, d: Decision) -> str:
    return f"""## {i}. {info['서비스명'].strip()}

- 서비스ID: {info['서비스ID']} ([정부24 원문]({info['상세조회URL']}))
- 소관기관: {info['소관기관명']}
- 신청기한: {' '.join(str(info['신청기한'] or '(비어 있음)').split())}
- 판정: {d.status}. 그룹별 사유
{reasons(d)}
- 지원대상 원문:

{quote(str(info['지원대상'] or '(비어 있음)'))}

| 라벨 (맞음 / 아님 / 애매함) | 이유 |
|---|---|
|  |  |
"""


def build(persona: dict, ids: set, chosen: list[str], items: list[str], run_ids: dict, seed: int) -> str:
    who = (f"{persona['age']}세 {persona['gender']}, {persona['sido']} {persona['sigungu'] or ''} 거주, 기준중위소득 {persona['income_percent']}%, "
           f"{'·'.join(persona['life'])}, {'·'.join(persona['household'])}")
    return "\n".join([f"# 라벨링 시트: {persona['name']} 후보 {len(chosen)}건", "",
        f"규칙 엔진이 \"후보\"로 낸 서비스가 이 사람에게 정말 맞는지 사람이 확인한다. 라벨과 이유는 사람이 직접 채운다.", "",
        f"**가상 인물:** {who}", "",
        "**라벨 기준**", "",
        "- 맞음: 지원대상 원문의 요건을 위 정보만으로 모두 채운다. 원하면 누구나 쓸 수 있는 서비스도 포함한다.",
        "- 아님: 원문의 요건 중 분명히 어긋나는 것이 있다.",
        "- 애매함: 위 정보만으로는 알 수 없는 요건이 있거나, 원문이 모호하다.", "",
        "**표본 추출**", "",
        f"- 모집단: `{persona['id']}` 후보 {len(ids)}건 (지문 `{fingerprint(ids)}`)",
        f"- 방법: 서비스ID를 오름차순으로 정렬하고 `random.Random({seed}).sample(ids, {len(chosen)})`. 층을 나누지 않은 단순 무작위, 뽑힌 순서대로 적음",
        f"- 데이터: 목록 `{run_ids['serviceList']}`, 조건 `{run_ids['supportConditions']}`",
        "- 다시 만들기: `python ml/m2_rules/labeling_sheet.py --out <다른 파일>`. 지문이 같으면 같은 표본이다", "",
        *items])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--size", type=int, default=SIZE)
    ap.add_argument("--out", type=Path, default=ROOT / "eval" / "labeling-sheet.md")
    a = ap.parse_args(argv)
    if a.out.exists():
        print(f"{a.out} 이 이미 있습니다. 라벨을 지키려고 덮어쓰지 않습니다. --out 으로 다른 파일을 지정하세요.", file=sys.stderr)
        return 1
    store = Store(ROOT / "data")
    info = {r["서비스ID"]: r for r in store.load_rows("serviceList")}
    conds = {r["서비스ID"]: r for r in store.load_rows("supportConditions")}
    services = steps(list(info.values()))[LABELED_STEP]
    persona, profile = next((p, q) for p, q in load_personas() if p["id"] == PERSONA)
    ids = measure(list(conds.values()), profile, services)["candidates"]
    chosen = pick(ids, a.size, a.seed)
    items = [item(i, info[s], judge(conds[s], profile, services[s])) for i, s in enumerate(chosen, 1)]
    a.out.write_text(build(persona, ids, chosen, items, store.latest(), a.seed), encoding="utf-8", newline="\n")
    print(f"→ {a.out} (후보 {len(ids)}건 중 {len(chosen)}건, 지문 {fingerprint(ids)})")
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
