"""정부24 API 클라이언트. 호출 예산을 넘기는 요청은 보내지 않는다."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m0_spike"))
import spike  # noqa: E402  (URL 조립·전송·.env 읽기는 M0 코드를 그대로 쓴다)
from store import Usage  # noqa: E402

# 개발계정 하루 한도. 오퍼레이션별로 따로인지 확인하지 못해서 셋을 합친 한도로 본다 (안전한 쪽).
DAILY_LIMIT = 10_000
# 장부에 없는 호출(다른 PC, 수동 확인)에 대비해 남겨 두는 몫.
DEFAULT_RESERVE = 1_000
STOP_STATUSES = (401, 403, 429)  # 키·한도 문제. 다시 보내도 트래픽만 쓴다.


class BudgetExceeded(RuntimeError):
    pass


class FatalAPIError(RuntimeError):
    pass


class PageError(RuntimeError):
    """재시도까지 실패한 요청 하나. 다른 페이지는 계속 받는다."""


class Budget:
    def __init__(self, usage: Usage, limit: int = DAILY_LIMIT, reserve: int = DEFAULT_RESERVE):
        self.usage, self.limit, self.reserve = usage, limit, reserve

    def remaining(self) -> int:
        return max(0, self.limit - self.reserve - self.usage.total())

    def spend(self, op: str) -> None:
        if self.remaining() < 1:
            raise BudgetExceeded(f"오늘 {self.usage.total()}회 사용. 한도 {self.limit} - 예비 {self.reserve}")
        self.usage.add(op)


class Client:
    def __init__(self, key: str, budget: Budget, transport: Callable = spike.urllib_transport,
                 sleep: float = 0.2, retries: int = 3):
        self._urls = spike.Client(key, Path("."), transport)  # build_url 만 쓴다
        self.key, self.budget, self.transport = key, budget, transport
        self.sleep, self.retries = sleep, retries
        self.calls = 0

    def _redact(self, text: str) -> str:
        return text.replace(self.key, "<KEY>") if self.key else text

    def get(self, op: str, params: dict) -> tuple[str, dict]:
        """(응답 원문, 파싱한 JSON). 실패하면 예외. 예외 메시지에 키를 남기지 않는다."""
        url, headers = self._urls.build_url(op, {**params, "returnType": "JSON"})
        reason = ""
        for attempt in range(1, self.retries + 1):
            self.budget.spend(op)
            self.calls += 1
            try:
                status, body = self.transport(url, headers)
            except Exception as e:
                status, body = -1, type(e).__name__
            if status == 200:
                try:
                    data = json.loads(body)
                    if isinstance(data.get("data"), list):
                        time.sleep(self.sleep)
                        return body, data
                    reason = "200 인데 data 목록이 없음"
                except (json.JSONDecodeError, AttributeError):
                    reason = "200 인데 JSON 객체가 아님"
            else:
                reason = f"status={status} {self._redact(body[:200])}"
            if status in STOP_STATUSES:
                raise FatalAPIError(reason)
            if attempt < self.retries:
                time.sleep(self.sleep * 2 ** attempt)
        raise PageError(reason)
