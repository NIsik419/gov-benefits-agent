#!/usr/bin/env python3
"""수집한 원본으로 데이터 리포트를 만든다. API 호출 없음.

  python ml/m1_pipeline/report.py     # → docs/experiments/m1-data-report.md
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import region  # noqa: E402
from client import spike  # noqa: E402
from store import Store  # noqa: E402

LENGTH_BINS = (20, 50, 100, 200, 500, 1000)
PERSONAL_GROUPS = [g for g, d in spike.CONDITION_GROUPS.items() if not d["business"]]
NO_CONTENT = {"해당없음", "없음", "해당사항없음", "구비서류없음", "별도구비서류없음", "제출서류없음", "필요없음", "불필요"}


def length(row: dict, field: str) -> int:
    return len(str(row.get(field) or "").strip())


def percentile(values: list[int], q: float) -> int:
    """가장 가까운 순위 방식."""
    s = sorted(values)
    return s[max(0, math.ceil(len(s) * q / 100) - 1)]


def histogram(values: list[int]) -> list[tuple[str, int]]:
    edges = (0, *LENGTH_BINS)
    out = [(f"{lo + 1 if lo else 0}~{hi}자", sum((lo < v or lo == v == 0) and v <= hi for v in values))
           for lo, hi in zip(edges, edges[1:])]
    return out + [(f"{edges[-1]}자 초과", sum(v > edges[-1] for v in values))]


def has_content(v) -> bool:
    """칸이 차 있어도 '해당없음'뿐이면 내용이 없는 것으로 본다."""
    return not spike.is_empty(v) and re.sub(r"[\s○ㅇ◦•∙\-*.·]", "", str(v)) not in NO_CONTENT | {""}


_DATE = re.compile(r"\d{2,4}\s*[.\-/년]\s*\d{1,2}|\d{1,2}\s*월|\d{1,2}\s*[./]\s*\d{1,2}|분기|상반기|하반기|연초|연말|월초|월말")


def period_kind(v) -> str:
    if spike.is_empty(v):
        return "비어 있음"
    t = re.sub(r"\s", "", str(v))
    if "상시" in t or "연중" in t or "수시" in t:
        return "상시"
    if re.search(r"신청(이)?불(필)?요|신청절차(가)?없음|자동", t):
        return "신청 불필요"
    if _DATE.search(str(v)):
        return "날짜·시기 있음"
    if re.search(r"접수기관별상이|문의|공고|별도|다를수|추후|상이", t):
        return "기관·공고 확인"
    return "그 밖"


def group_stats(conds: list[dict]) -> tuple[dict[str, Counter], Counter]:
    """그룹별 상태 수, 서비스별 '실제로 거르는 개인 그룹' 수."""
    codes = sorted({k for r in conds[:1] for k in r if k.startswith("JA")})
    states = {g: Counter() for g in PERSONAL_GROUPS}
    active = Counter()
    for r in conds:
        n = 0
        for g in PERSONAL_GROUPS:
            d = spike.CONDITION_GROUPS[g]
            s = spike.classify_group(r, d, spike.group_codes(d, codes))[0]
            states[g][s] += 1
            n += s == "일부만 켜짐"
        active[n] += 1
    return states, active


def table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(str, r)) + " |" for r in rows]


def build(store: Store) -> str:
    lst, det, cond = (store.load_rows(op) for op in ("serviceList", "serviceDetail", "supportConditions"))
    latest, runs = store.latest(), {r["run_id"]: r for r in store.runs()}
    pct = spike.pct
    personal = {r["서비스ID"] for r in lst if spike.is_personal(r)}
    target = {r["서비스ID"] for r in lst if r["서비스ID"] in personal and any(spike.classify(r))}
    scopes = [("전체", {r["서비스ID"] for r in lst}), ("개인·가구", personal), ("청년·구직", target)]
    pick = lambda rows, ids: [r for r in rows if r["서비스ID"] in ids]  # noqa: E731

    out = ["# M1 데이터 리포트", "", "자동 생성: `python ml/m1_pipeline/report.py`. 저장된 원본만 읽는다 (API 호출 없음).", "",
           "## 1. 수집 실행", ""]
    out += table(["오퍼레이션", "시작 (KST)", "상태", "받은 건수 / 전체", "중복", "호출", "실패"],
                 [[op, r["started_at"][:16].replace("T", " "), r["status"], f"{r['unique']} / {r['expected']}", r["duplicates"],
                   r["calls"], len(r["failures"])] for op in spike.OPS for r in [runs[latest[op]]]])
    same = {r["서비스ID"] for r in lst} == {r["서비스ID"] for r in det} == {r["서비스ID"] for r in cond}
    out += ["", f"- 세 오퍼레이션의 서비스ID 집합이 같은가: **{'예' if same else '아니오'}**",
            f"- 범위: 전체 {len(lst)}건, 개인·가구 대상 {len(personal)}건, 그중 청년·구직 관련 {len(target)}건 (M0과 같은 키워드 필터)"]

    out += ["", "## 2. 지원대상 텍스트 길이", ""]
    lens = {name: [length(r, "지원대상") for r in pick(lst, ids)] for name, ids in scopes}
    out += table(["범위", "건수", "p10", "중앙값", "p90", "p99", "최대"],
                 [[n, len(v), *(percentile(v, q) for q in (10, 50, 90, 99)), max(v)] for n, v in lens.items()])
    out += [""] + table(["길이", *lens], [[label, *(f"{histogram(v)[i][1]} ({pct(histogram(v)[i][1], len(v))})" for v in lens.values())]
                                        for i, (label, _) in enumerate(histogram(lens["전체"]))])

    out += ["", "## 3. 신청기간·구비서류 채움률", "",
            "'칸 채움'은 비어 있지 않은 비율, '내용 있음'은 `해당없음`·`없음`뿐인 칸을 뺀 비율이다.", ""]
    rows = []
    for f in ("신청기한", "구비서류", "공무원확인구비서류", "본인확인필요구비서류", "선정기준", "온라인신청사이트URL"):
        cells = [f]
        for _, ids in (scopes[0], scopes[2]):
            rs = pick(det, ids)
            cells += [pct(sum(not spike.is_empty(r.get(f)) for r in rs), len(rs)), pct(sum(has_content(r.get(f)) for r in rs), len(rs))]
        rows.append(cells)
    out += table(["필드 (serviceDetail)", "전체: 칸 채움", "전체: 내용 있음", "청년·구직: 칸 채움", "청년·구직: 내용 있음"], rows)
    out += ["", "신청기한을 글 모양으로 나눈 것 (키워드 규칙이라 어림값. 날짜를 실제로 해석한 것은 아니다):", ""]
    kinds = {n: Counter(period_kind(r.get("신청기한")) for r in pick(det, ids)) for n, ids in (scopes[0], scopes[2])}
    out += table(["종류", *kinds], [[k, *(f"{c[k]} ({pct(c[k], c.total())})" for c in kinds.values())] for k, _ in kinds["전체"].most_common()])

    out += ["", "## 4. 조건 코드가 실제로 거르는 비율", "", "M0 표본(40건)의 비율이 전량에서도 맞는지 확인한다.", ""]
    stats = {n: group_stats(pick(cond, ids)) for n, ids in scopes[1:]}
    m0 = {"성별": "2.5%", "소득": "25.0%", "생애·직업": "62.5%", "가구": "15.0%"}
    out += table(["그룹 ('일부만 켜짐' 비율)", "M0 표본 40건", *(f"{n} {len(ids)}건" for n, ids in scopes[1:])],
                 [[g, m0[g], *(pct(s[g]["일부만 켜짐"], a.total()) for s, a in stats.values())] for g in PERSONAL_GROUPS]
                 + [["거르는 그룹이 하나도 없음", "20.0%", *(pct(a[0], a.total()) for _, a in stats.values())]])
    out += ["", "아무 코드도 안 켜진 그룹 (조건 없음인지 누락인지 알 수 없음):", ""]
    out += table(["그룹", *stats], [[g, *(f"{s[g]['아무것도 안 켜짐']} ({pct(s[g]['아무것도 안 켜짐'], a.total())})" for s, a in stats.values())]
                                  for g in PERSONAL_GROUPS])

    regs = [region.region_by_name(r["소관기관명"], r["소관기관유형"]) for r in lst]
    levels, rules = Counter(x.level for x in regs), Counter(x.rule for x in regs)
    val = region.validate(lst)
    with mock.patch.object(region, "EXCEPTIONS", {}):
        bare = region.validate(lst)
    n = val["agencies"]
    out += ["", "## 5. 지역 판별", "", "규칙과 예외 목록: [region.py](../../ml/m1_pipeline/region.py). 기관이 있는 곳이지 지원 대상 지역은 아니다.", ""]
    out += table(["수준", "서비스 수"], [[k, f"{v} ({pct(v, len(lst))})"] for k, v in levels.most_common()])
    out += ["", "규칙별 서비스 수: " + ", ".join(f"{k} {v}" for k, v in sorted(rules.items())), "",
            f"검산: 이름이 제각각인 지방공기업·출연기관 {n}곳을 소관기관코드(모지자체와 같은 코드를 씀)와 대조했다.", ""]
    out += table(["", "일치", "틀림", "미상"], [
        ["규칙만", *(f"{x} ({pct(x, n)})" for x in (bare["agree"], len(bare["mismatch"]), len(bare["unknown"])))],
        ["규칙 + 예외 목록", *(f"{x} ({pct(x, n)})" for x in (val["agree"], len(val["mismatch"]), len(val["unknown"])))]])
    out += ["", "예외 목록은 이 데이터를 보고 만들었으므로 둘째 줄은 새 기관에 대한 정확도가 아니다.", "", "예외 목록:", ""]
    out += table(["기관명", "지역", "근거"], [[k, " ".join(filter(None, v[:2])), v[2]] for k, v in region.EXCEPTIONS.items()])
    out += ["", "전국 기관이지만 특정 지역 대상 서비스가 확인된 곳:", ""] + [f"- {k}: {v}" for k, v in region.NATIONAL_CHECK.items()]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("docs/experiments/m1-data-report.md"))
    a = ap.parse_args()
    a.out.write_text(build(Store(a.data_dir)), encoding="utf-8", newline="\n")
    print(f"→ {a.out}")
