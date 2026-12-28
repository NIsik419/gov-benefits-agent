"""지원대상 원문에서 신청자 나이를 뽑아 조건 코드의 나이와 비교한다.

놓치는 것보다 잘못 뽑는 것을 더 피한다. 아래는 비교하지 않는다.
  - 자녀·아동·부모처럼 신청자가 아닌 사람의 나이일 수 있는 표현
  - 우선순위·제외 대상·감면 대상 목록처럼 일부 사람에게만 걸리는 나이
  - 서로 다른 나이 조건이 둘 이상 나오는 글
단서(또는, 우선, 제외 …)는 나이가 적힌 줄에서 찾고, 한쪽만 적힌 나이는 글 전체에서 찾는다.
원문에 적힌 쪽(하한이나 상한)만 비교한다. "65세 이상"만 있으면 상한은 비교하지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

OPEN_UPPER = 99  # 코드 상한이 이 값 이상이면 상한 없음으로 본다

_N = r"만?\s*(\d{1,3})\s*(?:세|살)"
_CMP = r"(이상|이하|미만|초과)"
_RANGE = re.compile(rf"만?\s*(\d{{1,3}})\s*(?:세|살)?\s*(이상|초과)?\s*(?:[~∼～\-–]|부터|에서)\s*{_N}\s*(?:까지)?\s*(이하|미만)?")
_PAIR = re.compile(rf"{_N}\s*(이상|초과)\s*[,·]?\s*{_N}\s*(이하|미만)")
_SINGLE = re.compile(rf"{_N}\s*{_CMP}")

_OTHERS = re.compile(r"자녀|아동|영유아|유아|영아|아이|손자|손녀|부모|부양|양육|보호자|한부모|가정|세대|가구|부부|배우자|막내|동반|피보험|모 또는 부")
_PARTIAL = re.compile(r"우선|우대|제외|가점|순위|감면|할인|면제|무료|단,|다만|경우|예외|불가")
_LIST = re.compile(r"장애인|유공자|수급자|차상위|의료급여|임산부|임신|다자녀|한부모|다문화|또는|이거나")

_LINE = re.compile(r"[\r\n○◦❍ㅇ●■▢◆❏①-⑳]+")


@dataclass(frozen=True)
class AgeRange:
    lo: int | None
    hi: int | None
    quote: str

    def allows(self, age: int) -> bool:
        return (self.lo is None or age >= self.lo) and (self.hi is None or age <= self.hi)


def _find(line: str) -> list[tuple[int | None, int | None, re.Match]]:
    found, rest = [], line
    for pattern in (_PAIR, _RANGE):
        for m in pattern.finditer(rest):
            lo, lo_cmp, hi, hi_cmp = m.groups()
            found.append((int(lo) + (lo_cmp == "초과"), int(hi) - (hi_cmp == "미만"), m))
        rest = pattern.sub(lambda m: "□" * len(m.group()), rest)  # 같은 나이를 두 번 세지 않게 지운다
    for m in _SINGLE.finditer(rest):
        n, cmp = int(m.group(1)), m.group(2)
        found.append(({"이상": n, "초과": n + 1}.get(cmp), {"이하": n, "미만": n - 1}.get(cmp), m))
    return found


def extract(text: str) -> AgeRange | None:
    """글에 나온 나이 조건이 모두 같고, 그중 신청자 나이로 읽히는 줄이 있을 때만 돌려준다."""
    ranges, usable = set(), None
    for line in _LINE.split(text or ""):
        line = re.sub(r"\s+", " ", line)
        cue = _PARTIAL.search(line) or _LIST.search(line)
        for lo, hi, m in _find(line):
            ranges.add((lo, hi))
            near = line[max(0, m.start() - 15):m.end() + 15]
            if not usable and not cue and not _OTHERS.search(near):
                usable = AgeRange(lo, hi, line[max(0, m.start() - 10):m.end() + 10].strip())
    if len(ranges) != 1 or not usable:
        return None
    # "장애인 / 유공자 / 65세 이상"처럼 여러 대상 중 하나로 적힌 나이는 전체 조건이 아니다
    if (usable.lo is None or usable.hi is None) and (_PARTIAL.search(text) or _LIST.search(text)):
        return None
    if usable.lo is not None and usable.hi is not None and usable.lo > usable.hi:
        return None
    return usable


def differs(code_lo, code_hi, a: AgeRange) -> bool:
    lo = int(code_lo or 0)
    hi = None if code_hi is None or int(code_hi) >= OPEN_UPPER else int(code_hi)
    return (a.lo is not None and a.lo != lo) or (a.hi is not None and a.hi != hi)
