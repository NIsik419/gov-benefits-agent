#!/usr/bin/env python3
"""M1 수집기: 정부24 목록·상세·지원조건.

  python ml/m1_pipeline/collect.py list --dry-run      # 호출 수 계산만 (네트워크 없음)
  python ml/m1_pipeline/collect.py list                # 목록 전량
  python ml/m1_pipeline/collect.py detail --dry-run    # 상세·조건 수집 방식별 예산 비교
  python ml/m1_pipeline/collect.py detail              # 상세·조건 (기본: 더 싼 방식 자동 선택)

종료 코드: 0 성공, 1 일부 실패, 2 예산 초과로 시작하지 않음, 3 키 없음
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from client import (DAILY_LIMIT, DEFAULT_RESERVE, Budget, BudgetExceeded, Client,  # noqa: E402
                    FatalAPIError, PageError, spike)
from store import Store, Usage, now_kst  # noqa: E402

DETAIL_OPS = ("serviceDetail", "supportConditions")
FALLBACK_TOTAL = 10_860  # 2026-12-28 확인값. 목록을 한 번도 안 받았을 때 dry-run 계산용.
MAX_PER_PAGE = 1_000


# ------------------------------------------------------------ 대상 고르기

def prioritize(rows: list[dict]) -> tuple[list[str], int]:
    """개인·가구 대상 중 청년+구직 → 청년 → 구직 → 나머지 순서. (서비스ID 목록, 앞쪽 청년·구직 건수)"""
    buckets: list[list[str]] = [[], [], [], []]
    for r in rows:
        youth, job = spike.classify(r) if spike.is_personal(r) else (False, False)
        i = 0 if youth and job else 1 if youth else 2 if job else 3
        buckets[i].append(str(r["서비스ID"]))
    return [s for b in buckets for s in b], sum(map(len, buckets[:3]))


# ------------------------------------------------------------ 예산 계획

def pages_for(total: int, per_page: int) -> int:
    return math.ceil(total / per_page)


def detail_plans(total: int, n_target: int, per_page: int) -> dict[str, int]:
    n = len(DETAIL_OPS)
    return {"pages": n * pages_for(total, per_page), "by-id/youth-job": n * n_target, "by-id/all": n * total}


def print_budget(budget: Budget) -> None:
    print(f"오늘 기록된 호출 {budget.usage.total()}회 {budget.usage.counts()}")
    print(f"한도 {budget.limit} - 예비 {budget.reserve} - 사용 = 남은 예산 {budget.remaining()}회")


def verdict(calls: int, budget: Budget) -> str:
    return "가능" if calls <= budget.remaining() else "예산 초과"


# ------------------------------------------------------------ 수집

def run_op(client: Client, store: Store, op: str, *, mode: str, per_page: int, ids: list[str] | None = None,
           limit_pages: int | None = None) -> dict:
    """오퍼레이션 하나를 수집하고 실행 기록 한 줄을 남긴다. 실패해도 기록은 남는다."""
    started = now_kst()
    run_id = f"{started:%Y%m%dT%H%M%S}-{op}-{uuid.uuid4().hex[:4]}"
    calls0, seen, received, failures, expected, stop = client.calls, set(), 0, [], None, None

    def requests():
        if mode == "by-id":
            for sid in ids or []:
                yield sid, {"page": 1, "perPage": 10, "cond[서비스ID::EQ]": sid}
            return
        page = 1
        # 첫 페이지가 실패하면 전체 건수를 몰라 멈춘다. 그 뒤로는 실패한 페이지를 건너뛰고 계속한다.
        while page == 1 or (expected is not None and page <= pages_for(expected, per_page)):
            if limit_pages and page > limit_pages:
                return
            yield f"page-{page:04d}", {"page": page, "perPage": per_page}
            page += 1

    try:
        for name, params in requests():
            try:
                body, data = client.get(op, params)
            except PageError as e:
                failures.append({"request": name, "reason": str(e)})
                continue
            rows = data["data"]
            if mode == "by-id":
                if [str(r.get("서비스ID")) for r in rows] != [name]:
                    failures.append({"request": name, "reason": f"단건 조회 결과가 {len(rows)}건이거나 ID가 다름"})
                    continue
            else:
                expected = int(data.get("totalCount") or 0)
            store.save_raw(run_id, op, name, body)
            received += len(rows)
            seen.update(str(r["서비스ID"]) for r in rows)
    except (BudgetExceeded, FatalAPIError) as e:
        stop = f"{type(e).__name__}: {e}"
    except KeyboardInterrupt:
        stop = "사용자 중단"

    if mode == "by-id":
        expected = len(ids or [])
    complete = bool(expected) and len(seen) == expected and not failures and not stop
    record = {
        "run_id": run_id, "op": op, "mode": mode, "status": "success" if complete else "partial" if seen else "failed",
        "started_at": started.isoformat(timespec="seconds"), "finished_at": now_kst().isoformat(timespec="seconds"),
        "expected": expected, "received": received, "unique": len(seen), "duplicates": received - len(seen),
        "calls": client.calls - calls0, "per_page": per_page if mode == "pages" else None,
        "limit_pages": limit_pages, "failures": failures, "stopped": stop,
    }
    store.append_run(record)
    if complete and mode == "pages":  # 덜 받은 수집이 최신 데이터를 덮지 않게 한다
        store.mark_latest(op, run_id)
    print(f"[{record['status']}] {op} {record['unique']}/{expected}건, 중복 {record['duplicates']}, "
          f"호출 {record['calls']}, 실패 {len(failures)}" + (f", 중단: {stop}" if stop else ""))
    return record


def main(argv: list[str] | None = None, transport=spike.urllib_transport) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", choices=("list", "detail"))
    ap.add_argument("--dry-run", action="store_true", help="호출 수와 예산만 계산")
    ap.add_argument("--mode", choices=("auto", "pages", "by-id"), default="auto", help="detail 수집 방식")
    ap.add_argument("--scope", choices=("youth-job", "all"), default="youth-job", help="by-id 일 때 대상")
    ap.add_argument("--per-page", type=int, default=MAX_PER_PAGE)
    ap.add_argument("--limit-pages", type=int, help="앞쪽 몇 페이지만 (시험용, 결과는 partial 로 기록)")
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--daily-limit", type=int, default=DAILY_LIMIT)
    ap.add_argument("--reserve", type=int, default=DEFAULT_RESERVE)
    ap.add_argument("--sleep", type=float, default=0.2)
    a = ap.parse_args(argv)
    if not 1 <= a.per_page <= MAX_PER_PAGE:
        ap.error(f"--per-page 는 1~{MAX_PER_PAGE}")

    store, budget = Store(a.data_dir), Budget(Usage(a.data_dir), a.daily_limit, a.reserve)
    list_rows = store.load_rows("serviceList") if "serviceList" in store.latest() else []
    total = len(list_rows) or FALLBACK_TOTAL
    ids, n_target = prioritize(list_rows)
    print_budget(budget)
    print(f"전체 건수 {total} ({'마지막 목록 수집' if list_rows else '목록 수집 전이라 어림값'})")

    if a.target == "list":
        mode, need, jobs = "pages", pages_for(total, a.per_page), [("serviceList", None)]
        print(f"- 목록 전량: {need}회 → {verdict(need, budget)}")
    else:
        plans = detail_plans(total, n_target, a.per_page)
        for name, calls in plans.items():
            note = " (목록 수집 전이라 대상 수 모름)" if name == "by-id/youth-job" and not list_rows else ""
            print(f"- 상세+조건 {name}: {calls}회 → {verdict(calls, budget)}{note}")
        by_id = f"by-id/{a.scope}"
        mode = a.mode if a.mode != "auto" else "by-id" if list_rows and plans[by_id] < plans["pages"] else "pages"
        need = plans["pages" if mode == "pages" else by_id]
        if mode == "by-id" and not list_rows:
            print("by-id 는 목록이 있어야 합니다. list 를 먼저 실행하세요.", file=sys.stderr)
            return 1
        chosen = ids[:n_target] if a.scope == "youth-job" else ids
        jobs = [(op, chosen if mode == "by-id" else None) for op in DETAIL_OPS]
        print(f"선택: {mode} {need}회")

    if a.dry_run:
        print("[dry-run] 호출하지 않고 끝냅니다.")
        return 0
    if need > budget.remaining():
        print(f"예산 초과: 필요 {need}회, 남은 예산 {budget.remaining()}회. 시작하지 않습니다.", file=sys.stderr)
        return 2
    spike.load_dotenv()
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        print("DATA_GO_KR_KEY 가 없습니다. .env.example 참고.", file=sys.stderr)
        return 3
    client = Client(key, budget, transport, sleep=a.sleep)
    results = []
    for op, op_ids in jobs:
        results.append(run_op(client, store, op, mode=mode, per_page=a.per_page, ids=op_ids, limit_pages=a.limit_pages))
        if results[-1]["stopped"]:
            break
    print(f"오늘 누적 호출 {budget.usage.total()}회")
    return 0 if len(results) == len(jobs) and all(r["status"] == "success" for r in results) else 1


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
