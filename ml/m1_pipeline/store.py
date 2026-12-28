"""data/ 아래 저장 구조와 수집 실행 기록. data/ 는 커밋하지 않는다.

data/
  usage/YYYY-MM-DD.json                     날짜(KST)별 API 호출 수
  runs/collection_runs.jsonl                수집 실행 기록 (한 실행 = 한 줄)
  raw/m1/<run_id>/<op>/page-0001.json       응답 원문 그대로
  raw/m1/latest.json                        오퍼레이션별로 마지막에 성공한 전량 수집
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def _write_json(path: Path, obj) -> None:
    """임시 파일에 쓰고 바꿔 끼운다. 중간에 죽어도 반쪽짜리 파일이 남지 않는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Usage:
    """하루 호출 수 장부. 요청을 보내기 전에 센다 (실패한 요청도 트래픽으로 본다)."""

    def __init__(self, data_dir: Path, day: str | None = None):
        self.dir, self.fixed_day = data_dir / "usage", day

    @property
    def path(self) -> Path:
        return self.dir / f"{self.fixed_day or now_kst().date().isoformat()}.json"

    def counts(self) -> dict[str, int]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def total(self) -> int:
        return sum(self.counts().values())

    def add(self, op: str) -> None:
        c = self.counts()
        c[op] = c.get(op, 0) + 1
        _write_json(self.path, c)


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.raw = data_dir / "raw" / "m1"
        self.runs_path = data_dir / "runs" / "collection_runs.jsonl"

    def save_raw(self, run_id: str, op: str, name: str, body: str) -> None:
        path = self.raw / run_id / op / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8", newline="")

    def append_run(self, record: dict) -> None:
        self.runs_path.parent.mkdir(parents=True, exist_ok=True)
        with self.runs_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def runs(self) -> list[dict]:
        if not self.runs_path.exists():
            return []
        return [json.loads(l) for l in self.runs_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def latest(self) -> dict[str, str]:
        p = self.raw / "latest.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def mark_latest(self, op: str, run_id: str) -> None:
        _write_json(self.raw / "latest.json", {**self.latest(), op: run_id})

    def load_rows(self, op: str) -> list[dict]:
        """마지막 성공 수집의 행. 서비스ID 기준으로 중복을 없앤다."""
        run_id = self.latest().get(op)
        if not run_id:
            raise FileNotFoundError(f"{op}: 성공한 전량 수집이 없습니다. collect.py 를 먼저 실행하세요.")
        rows: dict[str, dict] = {}
        for p in sorted((self.raw / run_id / op).glob("page-*.json")):
            for r in json.loads(p.read_text(encoding="utf-8")).get("data") or []:
                rows[str(r["서비스ID"])] = r
        return list(rows.values())
