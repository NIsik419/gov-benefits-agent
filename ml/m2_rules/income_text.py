"""지원대상 원문에서 "중위소득 N% 이하"를 뽑아 소득 조건 코드와 비교한다.

놓치는 것보다 잘못 뽑는 것을 더 피한다 (age_text.py 와 같은 원칙). 아래는 비교하지 않는다.
  - 중위소득 비율이 둘 이상 나오거나 "N% 초과"가 함께 나오는 글 (구간별로 지원이 다르다)
  - 예외 대상·소득 무관이 적힌 글, 우선순위·본인부담처럼 일부에게만 걸리는 줄
  - 장애인·유공자처럼 소득과 상관없는 대상이 다른 줄에 나란히 있는 글. 단 "소득기준:"으로 적힌 줄은 전체 요건으로 본다
"연소득 5천만원 이하" 같은 금액은 읽지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# 소득 코드 구간의 (아래 경계, 코드). 아래 경계를 넘는 사람부터 그 구간이다
BANDS = ((0, "JA0201"), (50, "JA0202"), (75, "JA0203"), (100, "JA0204"), (200, "JA0205"))
SLACK = 5  # 원문이 구간을 이만큼만 넘으면(예: 52%) 그 구간은 켜져도 꺼져도 같은 것으로 본다

_MEDIAN = r"중위\s*소득[^\d%\n]{0,12}"
_LIMIT = re.compile(_MEDIAN + r"(\d{2,3})\s*%\s*(이하|이내|미만|까지)")
_ANY = re.compile(_MEDIAN + r"(\d{2,3})\s*%")
_OVER = re.compile(r"\d\s*%\s*(?:를|을)?\s*(?:초과|이상)|[~∼～]\s*\d{2,3}\s*%")
_EXCEPTION = re.compile(r"예외|무관|관계\s*없|상관\s*없|제한\s*없|하나에|한 가지|추천")
_PARTIAL = re.compile(r"우선|우대|제외|가점|순위|감면|할인|면제|전액|부담|차등|포함|경우|또는|이거나|다만|단,|국비|도비|시비|군비|구비")
_OTHERS = re.compile(r"장애|유공|보훈|한부모|다문화|다자녀|특수교육|긴급복지|북한이탈|위기|희귀|중증")
_LABEL = re.compile(r"소득\s*(?:기준|요건|조건|수준)")
_LINE = re.compile(r"[\r\n○◦❍ㅇ●■▢◆❏①-⑳]+")


@dataclass(frozen=True)
class IncomeLimit:
    percent: int
    inclusive: bool
    quote: str

    def allows(self, percent: float) -> bool:
        return percent <= self.percent if self.inclusive else percent < self.percent


def extract(text: str) -> IncomeLimit | None:
    """글 전체에 소득 상한이 하나뿐이고, 모든 신청자에게 걸리는 것으로 읽힐 때만 돌려준다."""
    text = text or ""
    flat = re.sub(r"\s+", " ", text)
    if _OVER.search(flat) or _EXCEPTION.search(flat) or len(set(_ANY.findall(flat))) != 1:
        return None
    lines = [re.sub(r"\s+", " ", l).strip() for l in _LINE.split(text)]
    for i, line in enumerate(lines):
        m = _LIMIT.search(line)
        if not m or _PARTIAL.search(line):
            continue
        if not _LABEL.search(line) and any(_OTHERS.search(l) for j, l in enumerate(lines) if j != i):
            return None
        return IncomeLimit(int(m[1]), m[2] != "미만", line[max(0, m.start() - 10):m.end() + 10].strip())
    return None


def differs(on: set[str], limit: IncomeLimit) -> bool:
    """켜진 소득 코드가 원문 상한과 다른 구간을 가리키는가. 켜진 코드가 없으면 제한 없음으로 본다."""
    on = on or {c for _, c in BANDS}
    return any((c in on) != (low < limit.percent) and not low < limit.percent <= low + SLACK for low, c in BANDS)
