#!/usr/bin/env python3
"""규칙이 핵심 추천으로 둔 후보에서 표본을 뽑아, 자격과 층을 따로 적는 시트를 만든다. API 호출 없음.

  python ml/m2_rules/layer_sheet.py     # → eval/layer-sheet.md

이미 있는 시트는 덮어쓰지 않는다. 규칙의 근거는 시트에 적지 않는다 (라벨이 끌려가지 않게).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import CANDIDATE  # noqa: E402
from labeling_sheet import fingerprint, pick, quote  # noqa: E402
from layers import CORE, PERSONA, layer, load  # noqa: E402
from measure import LABELED_STEP, ROOT, Store, load_personas  # noqa: E402

SEED, SIZE = 42, 30
LAYER_GUIDE = (  # LLM 분류(llm_layers.py)도 이 문장을 그대로 쓴다
    "- 1 핵심 추천: 청년·구직·지역·소득을 보고 주는 것. 기본 목록에 보인다.",
    "- 2 관심: 넓게 열려 있지만 분야가 뚜렷한 것. 관심 태그를 고르면 보인다.",
    "- 3 사건·신분: 특정한 일을 겪었거나 특정 신분인 사람의 것. 상황 태그를 고르면 보인다.",
    "- 4 행정 서비스: 민원. 검색하면 보인다.",
)


def item(i: int, info: dict) -> str:
    return f"""## {i}. {info['서비스명'].strip()}

- 서비스ID: {info['서비스ID']} ([정부24 원문]({info['상세조회URL']}))
- 소관기관: {info['소관기관명']}
- 신청기한: {' '.join(str(info['신청기한'] or '(비어 있음)').split())}
- 지원대상 원문:

{quote(str(info['지원대상'] or '(비어 있음)'))}

| 자격 (맞음 / 아님 / 애매함) | 층 (1 / 2 / 3 / 4) | 이유 |
|---|---|---|
|  |  |  |
"""


def build(persona: dict, ids: set, rows: list[dict], run_ids: dict, seed: int) -> str:
    who = (f"{persona['age']}세 {persona['gender']}, {persona['sido']} {persona['sigungu'] or ''} 거주, 기준중위소득 {persona['income_percent']}%, "
           f"{'·'.join(persona['life'])}, {'·'.join(persona['household'])}")
    return "\n".join([f"# 층 확인 시트: {persona['name']} 핵심 추천 {len(rows)}건", "",
        "규칙이 핵심 추천으로 둔 서비스가 정말 핵심인지 확인한다. **자격과 층은 서로 다른 질문이라 따로 적는다.**", "",
        f"**가상 인물:** {who}", "",
        "**자격: 이 사람이 받을 수 있나?** (지원대상 원문 기준)", "",
        "- 맞음: 원문의 요건을 위 정보만으로 모두 채운다. 누구나 쓸 수 있는 서비스도 맞음이다.",
        "- 아님: 분명히 어긋나는 요건이 있다. 나이 제한이 없다거나 추천할 만하지 않다는 것은 아님의 이유가 아니다.",
        "- 애매함: 위 정보만으로는 알 수 없는 요건이 있거나, 원문이 모호하다.", "",
        "**층: 언제 보여 줄까?** (자격과 상관없이 고른다)", "",
        *LAYER_GUIDE, "",
        "**표본 추출**", "",
        f"- 모집단: `{persona['id']}` 후보 중 규칙이 핵심 추천으로 둔 {len(ids)}건 (지문 `{fingerprint(ids)}`)",
        f"- 방법: 서비스ID를 오름차순으로 정렬하고 `random.Random({seed}).sample(ids, {len(rows)})`. 단순 무작위, 뽑힌 순서대로 적음",
        f"- 데이터: 목록 `{run_ids['serviceList']}`, 조건 `{run_ids['supportConditions']}`",
        "- 다시 만들기: `python ml/m2_rules/layer_sheet.py --out <다른 파일>`. 지문이 같으면 같은 표본이다", "",
        *(item(i, r) for i, r in enumerate(rows, 1))])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--size", type=int, default=SIZE)
    ap.add_argument("--out", type=Path, default=ROOT / "eval" / "layer-sheet.md")
    a = ap.parse_args(argv)
    if a.out.exists():
        print(f"{a.out} 이 이미 있습니다. 라벨을 지키려고 덮어쓰지 않습니다. --out 으로 다른 파일을 지정하세요.", file=sys.stderr)
        return 1
    core = {i: r for i, r in load(LABELED_STEP)[CANDIDATE].items() if layer(r)[0] == CORE}
    persona = next(p for p, _ in load_personas() if p["id"] == PERSONA)
    chosen = [core[i] for i in pick(core, a.size, a.seed)]
    a.out.write_text(build(persona, set(core), chosen, Store(ROOT / "data").latest(), a.seed), encoding="utf-8", newline="\n")
    print(f"→ {a.out} (핵심 추천 {len(core)}건 중 {len(chosen)}건, 지문 {fingerprint(core)})")
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
