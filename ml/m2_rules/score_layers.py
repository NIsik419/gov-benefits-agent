#!/usr/bin/env python3
"""층 확인 시트를 집계해 실험 기록 양식으로 출력한다. 시트는 읽기만 한다. API 호출 없음.

  python ml/m2_rules/score_layers.py                 # 화면에 출력
  python ml/m2_rules/score_layers.py --out <새 파일>   # 파일로 저장 (이미 있으면 쓰지 않음)

빈 칸이나 잘못 적은 칸이 하나라도 있으면 집계하지 않고 남은 항목을 알려 준다.
종료 코드: 0 집계함, 1 라벨이 남음, 2 시트를 읽을 수 없거나 출력 파일이 이미 있음
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass
from math import comb
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layers import LAYERS  # noqa: E402
from measure import ROOT, table  # noqa: E402
from score_labels import _HEAD, _ID, _RULE, LABELS, NO, UNSURE, YES, SheetError, indent, rate  # noqa: E402
from store import now_kst  # noqa: E402

_POP = re.compile(r"핵심 추천으로 둔 (\d+)건 \(지문 `(\w+)`\)")
_SIZE = re.compile(r"^# 층 확인 시트: .* (\d+)건$", re.M)
_CELLS = re.compile(r"^\|\s*자격 \(")
_LAYER = re.compile(r"^([1-4])(?:층|\s.*)?$")


@dataclass
class Item:
    no: str
    name: str
    sid: str = ""
    cells: tuple[str, str, str] | None = None  # 자격, 층, 이유. None 은 표를 못 찾음

    @property
    def fit(self) -> str | None:
        return self.cells[0] if self.cells[0] in LABELS else None

    @property
    def layer(self) -> int | None:
        m = _LAYER.match(self.cells[1])
        return int(m[1]) if m else None


def parse(text: str) -> list[Item]:
    items: list[Item] = []
    in_table = False
    for line in text.splitlines():
        if line.startswith(">"):
            continue
        if m := _HEAD.match(line):
            items.append(Item(m[1], m[2].strip()))
            in_table = False
        elif not items:
            continue
        elif m := _ID.match(line):
            items[-1].sid = m[1]
        elif _CELLS.match(line):
            in_table = True
        elif in_table and line.startswith("|") and not _RULE.match(line):
            cells = [c.strip().strip("*` ") for c in line.strip().removeprefix("|").removesuffix("|").split("|", 2)]
            items[-1].cells = tuple((cells + ["", ""])[:3])
            in_table = False
    return items


def exact_range(k: int, n: int, population: int, alpha: float = 0.05) -> tuple[int, int]:
    """모집단 population 건 중 '맞는 것'의 수로 가능한 범위 (초기하분포, 양쪽 2.5%씩).

    표본이 모집단의 큰 부분이면 남은 건수만 불확실하다. 이미 본 k 건보다 작거나, 본 '아닌 것'까지 맞는 수는 나올 수 없다."""
    def tail(total: int, xs) -> float:
        return sum(comb(total, x) * comb(population - total, n - x) for x in xs) / comb(population, n)
    ok = [t for t in range(k, population - (n - k) + 1)
          if tail(t, range(k, n + 1)) > alpha / 2 and tail(t, range(0, k + 1)) > alpha / 2]
    return ok[0], ok[-1]


def finite(k: int, n: int, population: int) -> str:
    lo, hi = exact_range(k, n, population)
    return f"{k}/{n} = {k / n:.1%} (95% 구간 {lo / population:.1%}~{hi / population:.1%}, {population}건 중 {lo}~{hi}건)"


def listing(items: list[Item]) -> list[str]:
    return [f"    - {i.no}. {i.name} ({i.sid}) [자격 {i.fit}, 층 {i.layer}]: {i.cells[2] or '(이유 없음)'}" for i in items] or ["    - 없음"]


def render(items: list[Item], population: int, mark: str) -> str:
    n, fit, lay = len(items), Counter(i.fit for i in items), Counter(i.layer for i in items)
    both = sum(i.fit == YES and i.layer == 1 for i in items)
    return "\n".join([
        f"# 실험: 핵심 추천 목록은 얼마나 깨끗한가, 라벨 {n}건 ({now_kst():%Y-%m-%d})", "",
        "- 가설: (사람이 채움)", "- 예상: (라벨을 달기 전에 적은 것이 있으면 옮긴다. 없으면 \"기록 없음\")",
        "- 설정:",
        f"  - 표본: [층 확인 시트](../../eval/layer-sheet.md) {n}건. 규칙이 핵심 추천으로 둔 후보 {population}건에서 단순 무작위 (지문 `{mark}`)",
        "  - 계산 방법은 라벨을 보기 전에 [정했다](2026-12-30-m2-llm-layers.md)",
        "- 결과 1. 층 일치율 (규칙은 모두 1층이라고 했으므로, 핵심 추천의 정밀도와 같은 값이다)", "",
        *indent(table(["층", "건수"], [[LAYERS[k - 1], f"{lay[k]} ({lay[k] / n:.1%})"] for k in (1, 2, 3, 4)])), "",
        f"  - **정밀도 {finite(lay[1], n, population)}**",
        "  - 1층이 아니라고 단 서비스:", *listing([i for i in items if i.layer != 1]), "",
        "- 결과 2. 자격 (층과 따로 센다)", "",
        *indent(table(["", *LABELS], [["핵심 추천", *(f"{fit[x]} ({fit[x] / n:.1%})" for x in LABELS)]])), "",
        f"  - 애매함을 틀린 것으로 (대표값): {finite(fit[YES], n, population)}",
        f"  - 애매함을 빼고 (윌슨 구간): {rate(fit[YES], fit[YES] + fit[NO])}",
        f"  - 애매함을 맞은 것으로: {finite(fit[YES] + fit[UNSURE], n, population)}",
        "  - 자격이 아님인 서비스:", *listing([i for i in items if i.fit == NO]), "",
        f"- 결과 3. 층이 1이고 자격도 맞음: {finite(both, n, population)}",
        "- 실패 사례: (위 목록에서 2~3개를 골라 원인을 적는다)",
        "- 결정: 채택 / 기각 / 보류와 이유 (사람이 채움)",
        "- 한계:",
        "  - 규칙을 고칠 때 이미 읽은 서비스가 대부분이라, 처음 보는 서비스에서도 이만큼 맞는다는 뜻은 아니다",
        "  - 핵심인데 목록에 없는 서비스(재현율)는 이 시트로 알 수 없다",
        "- 다음 실험:", ""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sheet", type=Path, default=ROOT / "eval" / "layer-sheet.md")
    ap.add_argument("--out", type=Path, help="결과를 저장할 새 파일")
    a = ap.parse_args(argv)
    try:
        text = a.sheet.read_text(encoding="utf-8-sig")
        pop, size, items = _POP.search(text), _SIZE.search(text), parse(text)
        if not pop or not size:
            raise SheetError("표본 추출 정보를 찾을 수 없습니다.")
        if len(items) != int(size[1]) or len({i.sid for i in items} - {""}) != len(items):
            raise SheetError(f"항목 {size[1]}건이 있어야 하는데 {len(items)}건입니다.")
        if lost := [i.no for i in items if i.cells is None]:
            raise SheetError(f"라벨 표를 찾을 수 없는 항목 {', '.join(lost)}")
    except (OSError, SheetError) as e:
        print(f"시트를 읽을 수 없습니다. {e}", file=sys.stderr)
        return 2
    if left := [i for i in items if i.fit is None or i.layer is None]:
        print(f"아직 집계하지 않습니다. 남은 항목 {len(left)}건 / 전체 {len(items)}건")
        for i in left:
            bad = [f"{name} {'비어 있음' if not raw else repr(raw) + ' 은 알 수 없는 값'}"
                   for name, raw, value in (("자격", i.cells[0], i.fit), ("층", i.cells[1], i.layer)) if value is None]
            print(f"- {i.no}: {', '.join(bad)}")
        return 1
    out = render(items, int(pop[1]), pop[2])
    if not a.out:
        print(out)
        return 0
    if a.out.exists():
        print(f"{a.out} 이 이미 있습니다. 덮어쓰지 않습니다.", file=sys.stderr)
        return 2
    a.out.write_text(out, encoding="utf-8", newline="\n")
    print(f"→ {a.out}")
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
