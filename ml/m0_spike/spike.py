#!/usr/bin/env python3
"""M0 스파이크: 정부24 공공서비스(혜택) 정보 API 실제 응답 확인.

표준 라이브러리만 쓴다 (설치 없음). 키는 환경변수 DATA_GO_KR_KEY 또는 .env 에서 읽는다.

단계
  list    serviceList 전체 페이지 수집 → data/raw/m0/service_list.jsonl
  sample  청년·구직 관련 서비스를 골라 serviceDetail + supportConditions 수집
  report  저장된 원본(data/raw/m0)만 읽어 리포트를 다시 만든다. API 호출 없음.
          필드 채움 비율·예시값, 조건 그룹별 상태(일부만/전부/해당사항없음/아무것도 없음), 나이 값
  all     위 세 단계를 차례로

예
  python ml/m0_spike/spike.py all --dry-run          # 요청 계획만 출력, 네트워크 없음
  python ml/m0_spike/spike.py list --limit 2         # 목록 2페이지만 (키 동작 확인용)
  python ml/m0_spike/spike.py all                    # 전체 실행

공식 문서: https://www.data.go.kr/data/15113968/openapi.do (v3 경로 기준)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

BASE_URL = "https://api.odcloud.kr/api/gov24/v3"
OPS = ("serviceList", "serviceDetail", "supportConditions")

# 지원조건 코드 설명 (공식 문서 2026-12-23 확인). 리포트 가독성용.
CONDITION_CODES = {
    "JA0101": "남성", "JA0102": "여성", "JA0110": "대상연령(시작)", "JA0111": "대상연령(종료)",
    "JA0201": "중위소득 0~50%", "JA0202": "중위소득 51~75%", "JA0203": "중위소득 76~100%",
    "JA0204": "중위소득 101~200%", "JA0205": "중위소득 200% 초과",
    "JA0301": "예비부모/난임", "JA0302": "임산부", "JA0303": "출산/입양",
    "JA0313": "농업인", "JA0314": "어업인", "JA0315": "축산업인", "JA0316": "임업인",
    "JA0317": "초등학생", "JA0318": "중학생", "JA0319": "고등학생", "JA0320": "대학생/대학원생",
    "JA0322": "해당사항없음(직업·학생)", "JA0326": "근로자/직장인", "JA0327": "구직자/실업자",
    "JA0328": "장애인", "JA0329": "국가보훈대상자", "JA0330": "질병/질환자",
    "JA0401": "다문화가족", "JA0402": "북한이탈주민", "JA0403": "한부모가정/조손가정",
    "JA0404": "1인가구", "JA0410": "해당사항없음(가구)", "JA0411": "다자녀가구",
    "JA0412": "무주택세대", "JA0413": "신규전입", "JA0414": "확대가족",
    "JA1101": "예비창업자", "JA1102": "영업중", "JA1103": "생계곤란/폐업예정자",
    "JA1201": "음식점업", "JA1202": "제조업", "JA1299": "기타업종",
    "JA2101": "중소기업", "JA2102": "사회복지시설", "JA2103": "기관/단체",
    "JA2201": "제조업(법인)", "JA2202": "농업,임업 및 어업", "JA2203": "정보통신업", "JA2299": "기타업종(법인)",
}

# 조건 그룹 (코드 앞자리로 묶음). none = 그 그룹의 '해당사항없음' 코드.
# 판정 규칙(그룹 안 OR, 그룹 사이 AND, 해당사항없음 켜짐 = 그 그룹 누구나 통과)은
# 공식 명세가 아니라 같은 API를 쓰는 기존 구현 2곳의 해석이다. 리포트에도 그렇게 적는다.
CONDITION_GROUPS = {
    "성별": {"prefixes": ("JA010",), "exclude": ("JA0110", "JA0111"), "none": None, "business": False},
    "소득": {"prefixes": ("JA02",), "none": None, "business": False},
    "생애·직업": {"prefixes": ("JA03",), "none": "JA0322", "business": False},
    "가구": {"prefixes": ("JA04",), "none": "JA0410", "business": False},
    "창업·영업상태": {"prefixes": ("JA11",), "none": None, "business": True},
    "업종(개인사업자)": {"prefixes": ("JA12",), "none": None, "business": True},
    "법인유형": {"prefixes": ("JA21",), "none": None, "business": True},
    "업종(법인)": {"prefixes": ("JA22",), "none": None, "business": True},
}
AGE_CODES = ("JA0110", "JA0111")
GROUP_STATES = ("일부만 켜짐", "전부 켜짐", "해당사항없음 켜짐", "아무것도 안 켜짐")

# 샘플 필터 (리포트에 그대로 적힌다). 바꾸면 리포트의 필터 설명도 바뀐다.
YOUTH_KEYWORDS = ("청년",)
JOB_KEYWORDS = ("구직", "취업", "실업", "일자리", "고용", "취창업", "면접")
FILTER_FIELDS = ("서비스명", "지원대상", "선정기준", "서비스목적요약", "서비스분야")
JOB_FIELD_VALUES = ("고용", "창업")  # 서비스분야 값에 포함되면 구직 쪽으로 본다


# ---------------------------------------------------------------- 설정·유틸

def load_dotenv(path: Path = Path(".env")) -> None:
    """아주 작은 .env 파서. 이미 있는 환경변수는 덮어쓰지 않는다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def is_empty(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() in ("", "-", "null", "NULL", "없음")
    if isinstance(v, (list, dict)):
        return len(v) == 0
    return False


def short(v, n: int = 60) -> str:
    s = str(v).replace("\n", " ").replace("|", "/").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def write_jsonl(path: Path, rows: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    return n


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def pct(a: int, b: int) -> str:
    return f"{(100 * a / b):.1f}%" if b else "-"


# ---------------------------------------------------------------- HTTP

Transport = Callable[[str, dict], tuple[int, str]]  # (url, headers) -> (status, body)


def urllib_transport(url: str, headers: dict, timeout: float = 30.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


class Client:
    """요청마다 지연시간·상태코드를 calls.jsonl 에 남긴다 (트래픽·한도 확인용)."""

    def __init__(self, key: str, out_dir: Path, transport: Transport = urllib_transport,
                 auth: str = "query", sleep: float = 0.2, retries: int = 3, dry_run: bool = False):
        self.key, self.out_dir, self.transport = key, out_dir, transport
        self.auth, self.sleep, self.retries, self.dry_run = auth, sleep, retries, dry_run
        self.calls: list[dict] = []
        self.op_counts: Counter = Counter()

    def build_url(self, op: str, params: dict) -> tuple[str, dict]:
        params = dict(params)
        headers = {"Accept": "application/json"}
        if self.auth == "header":
            headers["Authorization"] = f"Infuser {self.key}"
        else:
            params["serviceKey"] = self.key  # Decoding 키를 넣으면 urlencode 가 인코딩한다
        return f"{BASE_URL}/{op}?{urllib.parse.urlencode(params)}", headers

    def get(self, op: str, params: dict) -> dict | None:
        url, headers = self.build_url(op, params)
        if self.dry_run:
            print("[dry-run] GET", url.replace(self.key, "<KEY>") if self.key else url)
            return None
        last = None
        for attempt in range(1, self.retries + 1):
            t0 = time.perf_counter()
            try:
                status, body = self.transport(url, headers)
            except Exception as e:  # 네트워크 오류도 기록
                status, body = -1, f"{type(e).__name__}: {e}"
            ms = (time.perf_counter() - t0) * 1000
            self.op_counts[op] += 1
            rec = {"op": op, "params": {k: v for k, v in params.items()}, "status": status,
                   "ms": round(ms, 1), "attempt": attempt, "bytes": len(body),
                   "at": datetime.now(timezone.utc).isoformat()}
            if status != 200:
                rec["error_body"] = body[:300]
            self.calls.append(rec)
            if status == 200:
                try:
                    data = json.loads(body)
                except json.JSONDecodeError:
                    rec["error_body"] = "JSON 아님: " + body[:300]
                    return None
                time.sleep(self.sleep)
                return data
            last = status
            if status in (401, 403):  # 키 문제는 재시도해도 같다
                break
            time.sleep(self.sleep * (2 ** attempt))
        print(f"  ! {op} 실패 status={last} params={params}", file=sys.stderr)
        return None

    def save_calls(self) -> None:
        path = self.out_dir / "calls.jsonl"
        existing = read_jsonl(path)
        write_jsonl(path, existing + self.calls)


# ---------------------------------------------------------------- 1. 목록

def paginate(client: Client, op: str, per_page: int, limit_pages: int | None) -> tuple[list[dict], dict]:
    """op 를 처음부터 끝까지 페이지 수집. (rows, meta) 를 돌려준다."""
    rows: list[dict] = []
    meta: dict = {}
    page = 1
    while True:
        if limit_pages is not None and page > limit_pages:
            page -= 1
            break
        res = client.get(op, {"page": page, "perPage": per_page, "returnType": "JSON"})
        if client.dry_run:
            if page >= 2:
                print("[dry-run] … totalCount/perPage 만큼 반복")
                break
            page += 1
            continue
        if res is None:
            break
        if not meta:
            meta = {k: v for k, v in res.items() if k != "data"}
            print(f"  {op} totalCount={meta.get('totalCount')} matchCount={meta.get('matchCount')}")
        data = res.get("data") or []
        rows.extend(data)
        print(f"  {op} page {page}: +{len(data)} (누적 {len(rows)})")
        total = res.get("matchCount") or res.get("totalCount") or 0
        if not data or len(rows) >= total:
            break
        page += 1
    meta.update({"per_page": per_page, "pages_fetched": page, "collected": len(rows), "limit_pages": limit_pages})
    return rows, meta


def collect_list(client: Client, per_page: int, limit_pages: int | None) -> list[dict]:
    rows, meta = paginate(client, "serviceList", per_page, limit_pages)
    if not client.dry_run:
        write_jsonl(client.out_dir / "service_list.jsonl", rows)
        (client.out_dir / "service_list_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


# ---------------------------------------------------------------- 2. 샘플

def _text(row: dict, fields=FILTER_FIELDS) -> str:
    return " ".join(str(row.get(f) or "") for f in fields)


def classify(row: dict) -> tuple[bool, bool]:
    t = _text(row)
    youth = any(k in t for k in YOUTH_KEYWORDS)
    job = any(k in t for k in JOB_KEYWORDS) or any(v in str(row.get("서비스분야") or "") for v in JOB_FIELD_VALUES)
    return youth, job


def is_personal(row: dict) -> bool:
    u = str(row.get("사용자구분") or "")
    return (not u) or ("개인" in u) or ("가구" in u)


def pick_sample(rows: list[dict], n: int, seed: int) -> tuple[list[dict], dict]:
    """청년+구직 둘 다 → 청년만 → 구직만 순으로 채운다. 버킷 안에서는 seed 고정 무작위."""
    both, youth_only, job_only = [], [], []
    for r in rows:
        if not is_personal(r):
            continue
        y, j = classify(r)
        if y and j:
            both.append(r)
        elif y:
            youth_only.append(r)
        elif j:
            job_only.append(r)
    rng = random.Random(seed)
    for b in (both, youth_only, job_only):
        rng.shuffle(b)
    # 절반은 둘 다, 나머지는 청년만/구직만 반씩 (부족하면 다음 버킷에서 채움)
    quota = [n // 2, n // 4, n - n // 2 - n // 4]
    chosen: list[dict] = []
    pools = [both, youth_only, job_only]
    for q, pool in zip(quota, pools):
        chosen.extend(pool[:q])
    leftovers = [r for pool, q in zip(pools, quota) for r in pool[q:]]
    chosen.extend(leftovers[: max(0, n - len(chosen))])
    stats = {"개인·가구 대상 중 청년+구직": len(both), "청년만": len(youth_only),
             "구직만": len(job_only), "샘플": len(chosen), "seed": seed}
    return chosen, stats


def fetch_one(client: Client, op: str, sid: str) -> tuple[dict | None, str]:
    """cond[서비스ID::EQ] 로 1건 조회. 필터가 먹지 않으면(여러 건·다른 ID) 그 사실을 돌려준다."""
    res = client.get(op, {"page": 1, "perPage": 10, "returnType": "JSON", "cond[서비스ID::EQ]": sid})
    if res is None:
        return None, "error"
    data = res.get("data") or []
    hit = [d for d in data if str(d.get("서비스ID")) == str(sid)]
    if hit:
        note = "ok" if len(data) == 1 else f"filter_ignored(rows={len(data)},total={res.get('totalCount')})"
        return hit[0], note
    return None, f"not_found(rows={len(data)},total={res.get('totalCount')})"


def collect_sample(client: Client, list_rows: list[dict], n: int, seed: int,
                   mode: str = "by-id", per_page: int = 500, limit_pages: int | None = None) -> dict:
    """by-id: 샘플마다 cond[서비스ID::EQ] 단건 조회 (샘플 수 × 2 호출).
    full : serviceDetail·supportConditions 를 전량 페이지 수집한 뒤 샘플만 골라냄
           (perPage 500 이면 각 20여 호출. 문서상 serviceDetail 에는 cond 파라미터가 없어서 대안으로 둠)."""
    chosen, stats = pick_sample(list_rows, n, seed)
    stats["fetch_mode"] = mode
    print(f"  샘플 {len(chosen)}건 선택: {stats}")
    details, conds, notes = [], [], []
    if mode == "full":
        full = {}
        for op in ("serviceDetail", "supportConditions"):
            rows, meta = paginate(client, op, per_page, limit_pages)
            full[op] = {str(r.get("서비스ID")): r for r in rows}
            stats[f"{op}_전량"] = meta.get("collected")
            if not client.dry_run:
                write_jsonl(client.out_dir / f"{op}_full.jsonl", rows)
        for r in chosen:
            sid = str(r.get("서비스ID"))
            d, c = full["serviceDetail"].get(sid), full["supportConditions"].get(sid)
            if d:
                details.append(d)
            if c:
                conds.append(c)
            notes.append({"서비스ID": sid, "서비스명": r.get("서비스명"),
                          "detail": "ok" if d else "missing_in_full", "conditions": "ok" if c else "missing_in_full",
                          "bucket": "/".join(k for k, v in zip(("청년", "구직"), classify(r)) if v)})
    else:
        for i, r in enumerate(chosen, 1):
            sid = r.get("서비스ID")
            d, dn = fetch_one(client, "serviceDetail", sid)
            c, cn = fetch_one(client, "supportConditions", sid)
            if d:
                details.append(d)
            if c:
                conds.append(c)
            notes.append({"서비스ID": sid, "서비스명": r.get("서비스명"), "detail": dn, "conditions": cn,
                          "bucket": "/".join(k for k, v in zip(("청년", "구직"), classify(r)) if v)})
            print(f"  [{i}/{len(chosen)}] {sid} detail={dn} cond={cn}")
    if not client.dry_run:
        write_jsonl(client.out_dir / "sample_detail.jsonl", details)
        write_jsonl(client.out_dir / "sample_conditions.jsonl", conds)
        write_jsonl(client.out_dir / "sample_notes.jsonl", notes)
        (client.out_dir / "sample_meta.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


# ---------------------------------------------------------------- 3. 리포트

def field_table(rows: list[dict], skip: set[str] = frozenset()) -> list[str]:
    n = len(rows)
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields and k not in skip:
                fields.append(k)
    out = ["| 필드 | 키 존재 | 채움(비어있지 않음) | 평균 글자수 | 예시 1 | 예시 2 |", "|---|---|---|---|---|---|"]
    for f in fields:
        present = sum(1 for r in rows if f in r)
        vals = [r.get(f) for r in rows if not is_empty(r.get(f))]
        avg = round(statistics.mean(len(str(v)) for v in vals)) if vals else 0
        uniq = list(dict.fromkeys(short(v) for v in vals))
        ex = (uniq + ["", ""])[:2]
        out.append(f"| {f} | {pct(present, n)} | {pct(len(vals), n)} | {avg} | {ex[0]} | {ex[1]} |")
    return out


def top_values(rows: list[dict], field: str, k: int = 10) -> list[str]:
    c = Counter(short(r.get(field), 40) if not is_empty(r.get(field)) else "(비어있음)" for r in rows)
    return [f"- {v}: {cnt}" for v, cnt in c.most_common(k)]


def latency_lines(calls: list[dict]) -> list[str]:
    out = ["| 오퍼레이션 | 호출 수 | 성공 | p50 ms | p95 ms | 최대 ms | 실패 상태코드 |", "|---|---|---|---|---|---|---|"]
    for op in OPS:
        cs = [c for c in calls if c["op"] == op]
        if not cs:
            continue
        ok = [c["ms"] for c in cs if c["status"] == 200]
        fails = Counter(str(c["status"]) for c in cs if c["status"] != 200)
        q = sorted(ok)
        p50 = q[len(q) // 2] if q else "-"
        p95 = q[min(len(q) - 1, int(len(q) * 0.95))] if q else "-"
        out.append(f"| {op} | {len(cs)} | {len(ok)} | {p50} | {p95} | {max(ok) if ok else '-'} | "
                   f"{', '.join(f'{s}×{n}' for s, n in fails.items()) or '-'} |")
    errs = [c for c in calls if c["status"] != 200]
    if errs:
        out += ["", "실패 응답 예시 (최대 3개):", ""]
        out += [f"- {c['op']} status={c['status']}: `{short(c.get('error_body', ''), 200)}`" for c in errs[:3]]
    return out


def is_on(v) -> bool:
    """체크박스형 코드가 켜졌는지. 'Y' 등 값이 있고 N/0 이 아니면 켜짐."""
    return not is_empty(v) and str(v).strip().upper() not in ("N", "0", "FALSE")


def group_codes(group: dict, codes: Iterable[str]) -> list[str]:
    return sorted(c for c in codes if c.startswith(group["prefixes"]) and c not in group.get("exclude", ()))


def classify_group(row: dict, group: dict, codes: list[str]) -> tuple[str, bool]:
    """(상태, 해당사항없음과 다른 코드가 같이 켜졌는지)."""
    none = group["none"]
    subs = [c for c in codes if c != none]
    on = [c for c in subs if is_on(row.get(c))]
    none_on = bool(none) and is_on(row.get(none))
    if none_on:
        return "해당사항없음 켜짐", bool(on)
    if not on:
        return "아무것도 안 켜짐", False
    if len(on) == len(subs):
        return "전부 켜짐", False
    return "일부만 켜짐", False


def age_value(v):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def condition_lines(conds: list[dict], label: str = "샘플") -> list[str]:
    n = len(conds)
    if not n:
        return [f"(지원조건 {label} 없음)"]
    codes = sorted({k for r in conds for k in r if k.startswith("JA")})
    raw_vals = Counter(repr(r.get(k)) for r in conds for k in codes if k not in AGE_CODES)
    out = [
        f"대상: {label} {n}건. 응답에 있는 JA 코드 필드 {len(codes)}개 (문서 목록 {len(CONDITION_CODES)}개).",
        f"- 문서에 없는데 응답에 있는 코드: {', '.join(c for c in codes if c not in CONDITION_CODES) or '없음'}",
        f"- 문서에 있는데 응답에 없는 코드: {', '.join(c for c in CONDITION_CODES if c not in codes) or '없음'}",
        "",
        "> **해석 규칙 (공식 명세 아님, 기존 구현 2곳의 해석)**: 그룹 안은 OR, 그룹 사이는 AND. "
        "그룹의 '해당사항없음'이 켜져 있으면 그 그룹은 누구나 통과. 전부 켜짐도 사실상 누구나 통과. "
        "실제로 사람을 거르는 건 '일부만 켜짐'뿐이다. '아무것도 안 켜짐'은 조건 없음인지 데이터 누락인지 구분 안 됨.",
        "",
        "### 5-1. 그룹별 상태",
        "",
        "| 그룹 | 코드 수 | 일부만 켜짐 (실제로 거름) | 전부 켜짐 | 해당사항없음 켜짐 | 아무것도 안 켜짐 | 해당사항없음+다른 코드 동시 |",
        "|---|---|---|---|---|---|---|",
    ]
    per_service_filtering: list[int] = [0] * n
    business_on = 0
    # 그룹의 '전부'는 문서 코드 목록 기준 (응답에 필드가 빠져 있으면 꺼진 것으로 본다)
    all_codes = sorted(set(codes) | set(CONDITION_CODES))
    for gname, g in CONDITION_GROUPS.items():
        gc = group_codes(g, all_codes)
        if not gc:
            out.append(f"| {gname} | 0 | - | - | - | - | - |")
            continue
        states: Counter = Counter()
        both = 0
        for i, r in enumerate(conds):
            st, b = classify_group(r, g, gc)
            states[st] += 1
            both += b
            if st == "일부만 켜짐" and not g["business"]:
                per_service_filtering[i] += 1
        cell = lambda k: f"{states[k]} ({pct(states[k], n)})"  # noqa: E731
        both_cell = f"{both} ({pct(both, states['해당사항없음 켜짐'])} of 해당사항없음)" if g["none"] else "-"
        out.append(f"| {gname} | {len(gc)} | {cell('일부만 켜짐')} | {cell('전부 켜짐')} | "
                   f"{cell('해당사항없음 켜짐') if g['none'] else '-'} | {cell('아무것도 안 켜짐')} | {both_cell} |")
    for r in conds:
        if any(is_on(r.get(c)) for g in CONDITION_GROUPS.values() if g["business"] for c in group_codes(g, all_codes)):
            business_on += 1
    dist = Counter(per_service_filtering)
    no_filter = dist.get(0, 0)
    out += [
        "",
        "> 사업자 그룹 4개(창업·영업상태~업종(법인))의 '아무것도 안 켜짐'은 사업자 조건이 없다는 뜻으로 읽는다 (개인 대상 서비스는 보통 여기).",
        "",
        "> '해당사항없음+다른 코드 동시'가 높으면 입력할 때 '전부 체크'하는 습관이 있다는 신호다 (해당사항없음이면 논리상 나머지는 꺼져 있어야 함).",
        "",
        "### 5-2. 서비스 단위 요약",
        "",
        f"- 개인 그룹(성별·소득·생애·직업·가구) 중 실제로 거르는 그룹(일부만 켜짐)이 하나도 없는 서비스: **{no_filter}건 ({pct(no_filter, n)})** "
        "→ 코드만으로는 누구나 통과, 판정은 나이·원문에 기대야 함",
        "- 개인 그룹 중 거르는 그룹 수 분포: " + ", ".join(f"{k}개 {v}건" for k, v in sorted(dist.items())),
        f"- 사업자 코드(JA11xx·JA12xx·JA21xx·JA22xx)가 1개 이상 켜진 서비스: **{business_on}건 ({pct(business_on, n)})** "
        "(기존 구현은 개인용 검색에서 제외)",
    ]
    # 나이
    starts = [age_value(r.get("JA0110")) for r in conds]
    ends = [age_value(r.get("JA0111")) for r in conds]
    pairs = Counter((a, b) for a, b in zip(starts, ends))
    has_age = sum(1 for a, b in zip(starts, ends) if a is not None or b is not None)
    out += [
        "",
        "### 5-3. 나이 (JA0110 시작 / JA0111 종료, 값으로 보관)",
        "",
        f"- 값이 있는 서비스: {has_age}건 ({pct(has_age, n)})",
        f"- 시작 범위: {min([a for a in starts if a is not None], default='-')} ~ {max([a for a in starts if a is not None], default='-')}, "
        f"종료 범위: {min([b for b in ends if b is not None], default='-')} ~ {max([b for b in ends if b is not None], default='-')}",
        "- 자주 나오는 (시작, 종료) 상위 10개 (예: 0~999 같은 값이면 사실상 제한 없음):",
        "",
    ]
    out += [f"  - {a}~{b}: {c}건" for (a, b), c in pairs.most_common(10)]
    out += ["", "### 5-4. 코드 값 형태 (나이 제외, 상위 8개)", ""]
    out += [f"- `{v}`: {c}" for v, c in raw_vals.most_common(8)]
    set_count = Counter(k for r in conds for k in codes if k not in AGE_CODES and is_on(r.get(k)))
    out += ["", "### 5-5. 코드별 켜진 서비스 수", "", "| 코드 | 의미 | 켜진 서비스 수 |", "|---|---|---|"]
    out += [f"| {k} | {CONDITION_CODES.get(k, '?')} | {c} ({pct(c, n)}) |" for k, c in set_count.most_common()]
    return out


def build_report(out_dir: Path) -> str:
    lst = read_jsonl(out_dir / "service_list.jsonl")
    det = read_jsonl(out_dir / "sample_detail.jsonl")
    con = read_jsonl(out_dir / "sample_conditions.jsonl")
    notes = read_jsonl(out_dir / "sample_notes.jsonl")
    calls = read_jsonl(out_dir / "calls.jsonl")
    meta = json.loads((out_dir / "service_list_meta.json").read_text(encoding="utf-8")) if (out_dir / "service_list_meta.json").exists() else {}
    smeta = json.loads((out_dir / "sample_meta.json").read_text(encoding="utf-8")) if (out_dir / "sample_meta.json").exists() else {}
    ids = [r.get("서비스ID") for r in lst]
    full = read_jsonl(out_dir / "supportConditions_full.jsonl")  # --fetch-mode full 로 받았을 때만 있음
    full_cond = (["", "## 5b. supportConditions (전량)", ""] + condition_lines(full, "전량")) if full else []
    L = [f"# M0 필드 리포트 ({datetime.now().strftime('%Y-%m-%d %H:%M')})", "",
         "자동 생성: `ml/m0_spike/spike.py report`. 수치는 이 실행 기준.", "",
         "## 1. 수집 요약", "",
         f"- serviceList totalCount: {meta.get('totalCount', '-')}, 수집 {len(lst)}건, 고유 서비스ID {len(set(ids))}개 "
         f"(중복 {len(ids) - len(set(ids))})",
         f"- perPage {meta.get('per_page', '-')}, 페이지 {meta.get('pages_fetched', '-')}, limit_pages={meta.get('limit_pages')}",
         f"- 샘플: {smeta}", "",
         "## 2. 호출·지연시간·오류", ""] + latency_lines(calls) + [
         "", "개발계정 일일 한도와 비교: 오퍼레이션별 호출 수는 위 표. 전량 백필 시 상세·조건은 각 서비스 수만큼 필요.", "",
         "## 3. serviceList 필드 (전체)", ""] + field_table(lst) + [
         "", "### 분포", "", "서비스분야:", ""] + top_values(lst, "서비스분야") + [
         "", "사용자구분:", ""] + top_values(lst, "사용자구분") + [
         "", "소관기관유형:", ""] + top_values(lst, "소관기관유형") + [
         "", "신청기한 (형식 파악용):", ""] + top_values(lst, "신청기한", 12) + [
         "", "지원유형:", ""] + top_values(lst, "지원유형") + [
         "", "## 4. serviceDetail 필드 (샘플)", ""] + field_table(det) + [
         "", "## 5. supportConditions (샘플)", ""] + condition_lines(con, "청년·구직 샘플") + full_cond + [
         "", "## 6. 샘플 필터와 조회 결과", "",
         f"- 대상: 사용자구분이 비었거나 '개인'/'가구' 포함",
         f"- 청년: {FILTER_FIELDS} 중 하나에 {YOUTH_KEYWORDS} 포함",
         f"- 구직: 같은 필드에 {JOB_KEYWORDS} 포함, 또는 서비스분야에 {JOB_FIELD_VALUES} 포함",
         "- 채우는 순서: 청년+구직 절반 → 청년만 1/4 → 구직만 1/4, 버킷 안은 seed 고정 무작위", "",
         "단건 조회(cond[서비스ID::EQ]) 결과:", ""]
    for key in ("detail", "conditions"):
        c = Counter(n_[key].split("(")[0] for n_ in notes)
        L.append(f"- {key}: " + ", ".join(f"{k} {v}" for k, v in c.items()))
    L += ["", "> `filter_ignored` 가 많으면 serviceDetail 은 cond 필터를 받지 않는 것 (문서에도 cond 파라미터 없음). "
          "그 경우 `--fetch-mode full` 로 다시 돌리면 전량 페이지 수집 후 샘플을 골라낸다 (호출 수도 더 적다).", "",
          "## 7. 모르는 것 (사람이 채움)", "", "- ", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None, transport: Transport = urllib_transport) -> int:
    p = argparse.ArgumentParser(description="정부24 공공서비스 API M0 스파이크")
    p.add_argument("step", choices=("list", "sample", "report", "all"))
    p.add_argument("--out", default="data/raw/m0", help="원본 저장 폴더 (gitignore 됨)")
    p.add_argument("--report-path", default="docs/experiments/m0-field-report.md")
    p.add_argument("--per-page", type=int, default=500)
    p.add_argument("--limit", type=int, default=None, help="serviceList 최대 페이지 수 (시험용)")
    p.add_argument("--sample-size", type=int, default=40)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--fetch-mode", choices=("by-id", "full"), default="by-id",
                   help="by-id=샘플 단건 조회, full=상세·지원조건 전량 페이지 수집 후 샘플 추출")
    p.add_argument("--sleep", type=float, default=0.2, help="성공 호출 사이 대기(초)")
    p.add_argument("--auth", choices=("query", "header"), default="query",
                   help="query=serviceKey 파라미터(Decoding 키), header=Authorization: Infuser")
    p.add_argument("--dry-run", action="store_true", help="요청 URL만 출력, 네트워크 없음")
    a = p.parse_args(argv)

    load_dotenv()
    key = os.environ.get("DATA_GO_KR_KEY", "")
    if not key and not a.dry_run and a.step != "report":
        print("DATA_GO_KR_KEY 가 없습니다. .env 에 Decoding 키를 넣으세요 (.env.example 참고).", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    client = Client(key, out, transport=transport, auth=a.auth, sleep=a.sleep, dry_run=a.dry_run)

    try:
        if a.step in ("list", "all"):
            print("[1/3] serviceList")
            rows = collect_list(client, a.per_page, a.limit)
        else:
            rows = read_jsonl(out / "service_list.jsonl")
        if a.step in ("sample", "all"):
            print("[2/3] 샘플 상세·지원조건")
            if a.dry_run and not rows:
                rows = [{"서비스ID": "000000000000", "서비스명": "(예시) 청년 구직활동 지원", "사용자구분": "개인"}]
            if not rows:
                print("service_list.jsonl 이 없습니다. 먼저 list 를 실행하세요.", file=sys.stderr)
                return 2
            collect_sample(client, rows, a.sample_size, a.seed, a.fetch_mode, a.per_page, a.limit)
    finally:
        if not a.dry_run and client.calls:
            client.save_calls()
            print(f"  호출 수: {dict(client.op_counts)}")

    if a.step in ("report", "all") and not a.dry_run:
        print("[3/3] 리포트")
        text = build_report(out)
        rp = Path(a.report_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(text, encoding="utf-8")
        print(f"  → {rp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
