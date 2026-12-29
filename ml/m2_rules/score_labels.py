#!/usr/bin/env python3
"""사람이 단 라벨을 집계해 실험 기록 양식으로 출력한다. 시트는 읽기만 한다. API 호출 없음.

  python ml/m2_rules/score_labels.py                 # 화면에 출력
  python ml/m2_rules/score_labels.py --out <새 파일>   # 파일로 저장 (이미 있으면 쓰지 않음)

빈 라벨이나 잘못 적은 라벨이 하나라도 있으면 집계하지 않고 남은 건수를 알려 준다.
종료 코드: 0 집계함, 1 라벨이 남음, 2 시트를 읽을 수 없거나 출력 파일이 이미 있음
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import ROOT, table  # noqa: E402
from store import now_kst  # noqa: E402

YES, NO, UNSURE = LABELS = ("맞음", "아님", "애매함")
Z = 1.96  # 95%

_HEAD = re.compile(r"^#{2,3} ([AB]?\d+)\. (.+)$")
_ID = re.compile(r"^- 서비스ID: (\S+)")
_WHY = re.compile(r"^[\s-]*- (탈락|보류) · ([^:]+): ")
_LABEL_HEAD = re.compile(r"^\|\s*라벨 \(")
_RULE = re.compile(r"^\|\s*:?-+")  # 표의 |---|---| 줄
_POP = {"precision": re.compile(r"후보 (\d+)건 \(지문 `(\w+)`\)"),
        "A": re.compile(r"^\|\s*정보 부족\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*`(\w+)`", re.M),
        "B": re.compile(r"^\|\s*한 그룹만 탈락한 불가\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*`(\w+)`", re.M)}


class SheetError(ValueError):
    pass


@dataclass
class Item:
    no: str
    name: str
    sid: str = ""
    label: str | None = None  # 시트에 적힌 그대로. None 은 라벨 줄을 못 찾음
    note: str = ""
    why: tuple[tuple[str, str], ...] = ()  # (탈락|보류, 그룹)

    def cause(self) -> str:
        """놓친 유형. 탈락한 그룹이 먼저고, 탈락을 풀어도 남는 보류는 괄호에 적는다."""
        failed, held = (" + ".join(g for s, g in self.why if s == state) for state in ("탈락", "보류"))
        return f"{failed} (보류: {held})" if failed and held else failed or held or "-"


def parse(text: str) -> list[Item]:
    """항목 제목 → 서비스ID·사유 → 라벨 표의 첫 줄 순서로 읽는다. 원문 인용(>)은 건너뛴다."""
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
        elif m := _WHY.match(line):
            items[-1].why += ((m[1], m[2]),)
        elif _LABEL_HEAD.match(line):
            in_table = True
        elif in_table and line.startswith("|") and not _RULE.match(line):
            label, _, note = line.strip().removeprefix("|").removesuffix("|").partition("|")
            items[-1].label, items[-1].note = label.strip().strip("*` "), note.strip()
            in_table = False
    return items


def check(items: list[Item], expected: int, name: str) -> tuple[list[Item], list[Item]]:
    """(빈 항목, 라벨을 알아볼 수 없는 항목). 항목이 빠지거나 겹치면 오류."""
    ids = [i.sid for i in items]
    if len(items) != expected or len(set(ids)) != expected or "" in ids:
        raise SheetError(f"{name}: 항목 {expected}건이 있어야 하는데 {len(items)}건, 고유 서비스ID {len(set(ids) - {''})}개입니다.")
    if lost := [i.no for i in items if i.label is None]:
        raise SheetError(f"{name}: 라벨 표를 찾을 수 없는 항목 {', '.join(lost)}")
    return [i for i in items if not i.label], [i for i in items if i.label and i.label not in LABELS]


def wilson(k: int, n: int) -> tuple[float, float]:
    """비율의 95% 윌슨 구간. 표본이 작거나 비율이 0·1에 가까워도 구간이 0~1을 벗어나지 않는다."""
    p, d = k / n, 1 + Z * Z / n
    mid, half = (p + Z * Z / (2 * n)) / d, Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def rate(k: int, n: int) -> str:
    if not n:
        return "계산할 수 없음 (0건)"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {k / n:.1%} (95% 구간 {lo:.1%}~{hi:.1%})"


def counts_row(items: list[Item]) -> list[str]:
    c = Counter(i.label for i in items)
    return [f"{c[l]} ({c[l] / len(items):.1%})" for l in LABELS]


def listing(items: list[Item], with_cause: bool = False) -> list[str]:
    return [f"    - {i.no}. {i.name} ({i.sid})" + (f" [{i.cause()}]" if with_cause else "") + f": {i.note or '(이유 없음)'}" for i in items] or ["    - 없음"]


def indent(text: str) -> list[str]:
    return ["  " + l for l in text.splitlines()]


def precision_section(items: list[Item], population: int) -> list[str]:
    c, n = Counter(i.label for i in items), len(items)
    out = [f"- 결과 1. 후보의 정밀도 (후보 {population}건 중 {n}건)", ""]
    out += indent(table(["", *LABELS], [["후보", *counts_row(items)]])) + [""]
    out += indent(table(["정밀도 계산 방식", "값"], [
        ["애매함을 틀린 것으로 (낮게 잡음)", rate(c[YES], n)],
        ["애매함을 빼고", rate(c[YES], c[YES] + c[NO])],
        ["애매함을 맞은 것으로 (높게 잡음)", rate(c[YES] + c[UNSURE], n)]])) + [""]
    return out + ["  - \"아님\"으로 단 서비스와 이유:", *listing([i for i in items if i.label == NO])]


def recall_section(items: list[Item], name: str, no: int, population: int) -> list[str]:
    c, n = Counter(i.label for i in items), len(items)
    lo, hi = wilson(c[YES], n)
    out = [f"- 결과 {no}. {name}에서 놓친 서비스 (전체 {population}건 중 {n}건)", ""]
    out += indent(table(["", *LABELS], [[name, *counts_row(items)]])) + [""]
    out += [f"  - 맞는데 후보가 아닌 비율: {rate(c[YES], n)}",
            f"  - 집단 전체로 어림하면 {c[YES] / n * population:.0f}건 (95% 구간 {lo * population:.0f}~{hi * population:.0f}건)", "",
            "  후보가 되지 못한 사유별 라벨. \"맞음\" 칸이 놓친 유형이다.", ""]
    kinds = Counter(i.cause() for i in items)
    out += indent(table(["사유", "표본", *LABELS], [[k, m, *(sum(i.cause() == k and i.label == l for i in items) for l in LABELS)] for k, m in kinds.most_common()]))
    return out + ["", "  - \"맞음\"으로 단 서비스와 이유:", *listing([i for i in items if i.label == YES], True)]


def render(cand: list[Item], held: list[Item], failed: list[Item], pop: dict[str, tuple[int, str]]) -> str:
    unsure, no_note = [i for i in cand + held + failed if i.label == UNSURE], [i.no for i in cand + held + failed if not i.note]
    return "\n".join([
        f"# 실험: 청년 구직자 판정 정확도, 라벨 60건 ({now_kst():%Y-%m-%d})", "",
        "- 가설: (사람이 채움)",
        "- 예상: (라벨을 달기 전에 적은 것이 있으면 옮긴다. 없으면 \"기록 없음\")",
        "- 설정:",
        "  - 라벨: 작성자의 기준으로 AI가 초안을 달고, 작성자가 모두 검수했다. 집계는 `python ml/m2_rules/score_labels.py`",
        f"  - 표본: [후보 시트](../../eval/labeling-sheet.md) {len(cand)}건 (지문 `{pop['precision'][1]}`), [재현율 시트](../../eval/recall-sheet.md) "
        f"정보 부족 {len(held)}건 (`{pop['A'][1]}`)·불가 {len(failed)}건 (`{pop['B'][1]}`)",
        "  - 구간: 95% 윌슨 구간. 작은 집단에서 뽑은 효과(유한 모집단 보정)는 넣지 않아 실제보다 조금 넓다",
        *precision_section(cand, pop["precision"][0]), "",
        *recall_section(held, "정보 부족", 2, pop["A"][0]), "",
        *recall_section(failed, "한 그룹만 탈락한 불가", 3, pop["B"][0]), "",
        "- 실패 사례: (위 목록에서 2~3개를 골라 원인을 적는다)",
        f"  - 애매함 {len(unsure)}건:", *listing(unsure),
        "- 결정: 채택 / 기각 / 보류와 이유 (사람이 채움)",
        "- 한계:",
        "  - 두 집단의 라벨을 합쳐 비율을 내지 않는다. 크기가 크게 다르다",
        "  - 둘 이상의 그룹에서 떨어진 불가와 제외된 서비스는 표본에 없다. 전체 재현율이 아니다",
        "  - 한 사람의 기준으로 한 가상 인물에 대해 단 라벨이다. 초안을 보고 검수했으므로 초안 쪽으로 기울었을 수 있다",
        *([f"  - 이유를 적지 않은 항목: {', '.join(no_note)}"] if no_note else []),
        "- 다음 실험:", ""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labeling", type=Path, default=ROOT / "eval" / "labeling-sheet.md")
    ap.add_argument("--recall", type=Path, default=ROOT / "eval" / "recall-sheet.md")
    ap.add_argument("--out", type=Path, help="결과를 저장할 새 파일")
    a = ap.parse_args(argv)
    try:
        texts = [p.read_text(encoding="utf-8-sig") for p in (a.labeling, a.recall)]
        found = {"precision": _POP["precision"].search(texts[0]), "A": _POP["A"].search(texts[1]), "B": _POP["B"].search(texts[1])}
        if missing := [k for k, m in found.items() if not m]:
            raise SheetError(f"시트의 표본 추출 정보를 읽을 수 없습니다: {missing}")
        pop = {k: (int(m[1]), m[m.lastindex]) for k, m in found.items()}
        cand, recall = parse(texts[0]), parse(texts[1])
        held, failed = ([i for i in recall if i.no.startswith(x)] for x in "AB")
        size = int(re.search(r"^# 라벨링 시트: .* (\d+)건$", texts[0], re.M)[1])
        groups = [("후보 시트", cand, size), ("재현율 시트 A. 정보 부족", held, int(found["A"][2])),
                  ("재현율 시트 B. 불가", failed, int(found["B"][2]))]
        problems = [(name, items, *check(items, n, name)) for name, items, n in groups]
    except (OSError, SheetError, TypeError) as e:
        print(f"시트를 읽을 수 없습니다. {e}", file=sys.stderr)
        return 2

    if any(blank or bad for _, _, blank, bad in problems):
        left = sum(len(blank) + len(bad) for *_, blank, bad in problems)
        print(f"아직 집계하지 않습니다. 남은 라벨 {left}건 / 전체 {sum(len(i) for _, i, *_ in problems)}건")
        for name, items, blank, bad in problems:
            print(f"- {name}: {len(items) - len(blank) - len(bad)}/{len(items)}건 완료" + (f", 빈 항목 {', '.join(i.no for i in blank)}" if blank else ""))
            for i in bad:
                print(f"  - {i.no}: '{i.label}' 은 알 수 없는 라벨입니다. {' / '.join(LABELS)} 중 하나로 적어 주세요.")
        return 1

    text = render(cand, held, failed, pop)
    if not a.out:
        print(text)
        return 0
    if a.out.exists():
        print(f"{a.out} 이 이미 있습니다. 덮어쓰지 않습니다.", file=sys.stderr)
        return 2
    a.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"→ {a.out}")
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
