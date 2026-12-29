#!/usr/bin/env python3
"""연소득을 물으면 층 확인 시트의 '애매함' 중 몇 건의 자격이 확정되는지 잰다. API 호출 없음.

  python ml/m2_rules/income_question.py

요건은 사람이 원문에서 읽어 아래 READ 에 적었다. 규칙 엔진은 바꾸지 않는다.
확정 = 연소득만 더 알았을 때 맞음이나 아님으로 끝나는 것. 다른 모르는 요건이 남으면 애매함 그대로다.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import ROOT, table  # noqa: E402
from score_labels import NO, UNSURE, YES  # noqa: E402
from score_layers import exact_range, parse  # noqa: E402

SHEET = ROOT / "eval" / "layer-sheet.md"
INCOMES = range(0, 6001, 100)  # 작년 근로·사업소득, 만원. 요건의 경계(2,200, 3,500, 4,500)를 모두 지난다
POPULATION = 46

Answer = Callable[[int], str]
stay: Answer = lambda won: UNSURE

# 서비스ID: (원문에서 근거가 되는 문장, 연소득 → 자격, 연소득을 알아도 남는 것)
READ: dict[str, tuple[str, Answer, str]] = {
    "B55370100009": ("연소득이 35백만원 이하인 청년", lambda w: YES if w <= 3500 else NO, "없음"),
    "B55370100037": ("연소득 4,500만원 이하이면서 신용점수 하위 20% 이하", lambda w: YES if w <= 3500 else UNSURE if w <= 4500 else NO,
                     "3,500만~4,500만원이면 신용점수"),
    "B55370100038": ("연소득 3,500만원 이하이면서, 신용점수 하위 20% 이하", lambda w: UNSURE if w <= 3500 else NO, "3,500만원 이하면 신용점수"),
    "105100000001": ("근로소득, 사업소득 또는 종교인소득이 있는 가구", lambda w: NO if w == 0 else UNSURE, "소득이 있으면 원문이 말하는 '신청요건'(재산 등)"),
    "B55370100042": ("아래의 한가지 기준을 충족하는", stay, "신용평점, 차상위 여부, 재산"),
    "641000000115": ("취업취약계층", stay, "취업취약계층 여부 (저소득층의 금액 기준이 원문에 없음)"),
    "149200005002": ("25km 떨어진 곳에서 구직활동", stay, "구직활동 거리와 소개 여부"),
    "B55201500201": ("국민연금 지역가입자", stay, "국민연금 가입 종류, 재산"),
    "641000000664": ("1년 이상 계속 거주", stay, "거주 기간, 졸업 여부"),
    "999000000012": ("훈련을 받도록 지시", stay, "훈련 지시, 상담 횟수"),
    "B55151000068": ("차상위 및 저소득계층", stay, "차상위 여부 (저소득의 금액 기준이 원문에 없음)"),
    "SD0000015536": ("비자발적으로 이직한 피보험자", stay, "이직 사유, 고용보험 기간"),
    "B55252900201": ("일반 상환 학자금대출 잔액 보유자", stay, "대출 잔액, 추가 요건"),
}


def with_criteria(sid: str, won: int, read: dict = READ) -> str:
    """참고값: 근로장려금만 선정기준(단독가구 총소득 2,200만원 미만)까지 읽었을 때."""
    return NO if sid == "105100000001" and won >= 2200 else read[sid][1](won)


def bands(answers: Callable[[int], tuple]) -> list[tuple[int, int, tuple]]:
    """답이 같은 연소득끼리 묶는다 → [(처음, 끝, 답)]"""
    out: list[tuple[int, int, tuple]] = []
    for won in INCOMES:
        got = answers(won)
        if out and out[-1][2] == got:
            out[-1] = (out[-1][0], won, got)
        else:
            out.append((won, won, got))
    return out


def check(text: str, read: dict = READ) -> list:
    """시트의 애매함과 READ 가 정확히 같은 서비스인지, 근거 문장이 원문에 있는지 확인한다."""
    items = [i for i in parse(text) if i.fit == UNSURE]
    if {i.sid for i in items} != set(read):
        raise SystemExit(f"시트의 애매함과 요건 표가 다릅니다: {sorted({i.sid for i in items} ^ set(read))}")
    flat = lambda s: re.sub(r"\s+|<br>|\\", "", s)
    quotes = {re.search(r"서비스ID: (\S+)", part)[1]: flat(part) for part in re.split(r"^## (?=\d+\. )", text, flags=re.M)[1:]}
    missing = [i.name for i in items if flat(read[i.sid][0]) not in quotes[i.sid]]
    if missing:
        raise SystemExit(f"근거 문장이 원문에 없습니다: {missing}")
    return items


def report(text: str) -> str:
    items, every = check(text), parse(text)
    yes = sum(i.fit == YES for i in every)
    core_yes = sum(i.fit == YES and i.layer == 1 for i in every)
    label = lambda a, b: f"{a:,}만원" if a == b else f"{a:,}만~{b:,}만원"
    rows = []
    for a, b, got in bands(lambda w: tuple(READ[i.sid][1](w) for i in items)):
        done = [(i, g) for i, g in zip(items, got) if g != UNSURE]
        up = sum(g == YES for _, g in done)
        lo, hi = exact_range(len(done), len(every), POPULATION)
        rows.append([label(a, b), f"{len(done)}/{len(items)}", f"{lo}~{hi}건", up, len(done) - up, f"{yes + up}/{len(every)}",
                     f"{core_yes + sum(g == YES and i.layer == 1 for i, g in done)}/{len(every)}", ", ".join(f"{i.name}({g})" for i, g in done)])
    ref = bands(lambda w: (sum(with_criteria(i.sid, w) != UNSURE for i in items),))
    return "\n".join([
        f"묻기 전: 자격 맞음 {yes}/{len(every)}, 층 1이고 자격 맞음 {core_yes}/{len(every)}, 애매함 {len(items)}건", "",
        table(["연소득 답", "확정", "46건으로 넓히면 (95%)", "맞음", "아님", "자격 맞음", "층 1이고 맞음", "확정된 서비스"], rows), "",
        "참고, 근로장려금의 선정기준까지 읽으면 확정 건수: " + ", ".join(f"{label(a, b)} {n[0]}건" for a, b, n in ref), "",
        table(["애매한 서비스", "연소득을 알아도 남는 것"], [[f"{i.no}. {i.name}", READ[i.sid][2]] for i in items])])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(report(SHEET.read_text(encoding="utf-8-sig")))
