"""키 없이 돌리는 수집기 테스트.  python -m unittest ml/m1_pipeline/test_collect.py"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import collect  # noqa: E402
from store import Store, Usage  # noqa: E402

KEY = "secret+key/=="


class FakeAPI:
    def __init__(self, n=25, fail=None):
        names = ["청년 구직 지원", "청년 월세", "일자리 연계", "노인 돌봄"]
        self.rows = [{"서비스ID": f"S{i:04d}", "서비스명": names[i % 4], "사용자구분": "개인"} for i in range(n)]
        self.fail = fail or (lambda op, q, nth: None)
        self.urls = []

    def __call__(self, url, headers):
        self.urls.append(url)
        u = urllib.parse.urlparse(url)
        q, op = dict(urllib.parse.parse_qsl(u.query)), u.path.rsplit("/", 1)[-1]
        bad = self.fail(op, q, len(self.urls))
        if bad:
            return bad
        page, per, sid = int(q["page"]), int(q["perPage"]), q.get("cond[서비스ID::EQ]")
        rows = [r for r in self.rows if r["서비스ID"] == sid] if sid else self.rows[(page - 1) * per:page * per]
        return 200, json.dumps({"totalCount": len(self.rows), "data": rows}, ensure_ascii=False)


class CollectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.store = Store(self.data)
        env = mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": KEY})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, api, *args):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            return collect.main([*args, "--data-dir", str(self.data), "--sleep", "0"], transport=api)

    def test_list_collects_every_page_and_records_run(self):
        api = FakeAPI(25)
        self.assertEqual(self.run_cli(api, "list", "--per-page", "10"), 0)
        self.assertEqual(len(api.urls), 3)
        self.assertEqual(len(self.store.load_rows("serviceList")), 25)
        run = self.store.runs()[0]
        self.assertEqual((run["status"], run["unique"], run["duplicates"], run["calls"], run["failures"]),
                         ("success", 25, 0, 3, []))
        self.assertTrue(run["started_at"].endswith("+09:00"))
        self.assertEqual(Usage(self.data).counts(), {"serviceList": 3})

    def test_failed_page_is_recorded_and_does_not_replace_latest(self):
        self.run_cli(FakeAPI(25), "list", "--per-page", "10")
        good = self.store.latest()
        api = FakeAPI(25, fail=lambda op, q, n: (500, "boom") if q["page"] == "2" else None)
        self.assertEqual(self.run_cli(api, "list", "--per-page", "10"), 1)
        run = self.store.runs()[-1]
        self.assertEqual((run["status"], run["unique"], run["calls"]), ("partial", 15, 5))  # 2페이지는 3번 시도
        self.assertEqual(run["failures"][0]["request"], "page-0002")
        self.assertEqual(self.store.latest(), good)

    def test_transient_error_is_retried(self):
        api = FakeAPI(5, fail=lambda op, q, n: (503, "busy") if n == 1 else None)
        self.assertEqual(self.run_cli(api, "list"), 0)
        self.assertEqual(self.store.runs()[0]["calls"], 2)

    def test_quota_or_key_error_stops_at_once_without_leaking_key(self):
        for status in (401, 429):
            api = FakeAPI(25, fail=lambda op, q, n: (status, f"bad key {KEY}"))
            self.assertEqual(self.run_cli(api, "detail", "--mode", "pages"), 1)
            self.assertEqual(len(api.urls), 1)  # 재시도도, 다음 오퍼레이션도 없음
        for p in self.data.rglob("*"):
            if p.is_file():
                self.assertNotIn(KEY, p.read_text(encoding="utf-8"))
        self.assertNotIn(KEY, self.out.getvalue())

    def test_dry_run_makes_no_calls_and_needs_no_key(self):
        del os.environ["DATA_GO_KR_KEY"]
        api = FakeAPI()
        self.assertEqual(self.run_cli(api, "detail", "--dry-run"), 0)
        self.assertEqual(api.urls, [])
        self.assertIn("pages: 22회 → 가능", self.out.getvalue())
        self.assertIn("by-id/all: 21720회 → 예산 초과", self.out.getvalue())
        self.assertFalse(self.data.exists())

    def test_over_budget_does_not_start(self):
        api = FakeAPI()
        self.assertEqual(self.run_cli(api, "detail", "--mode", "pages", "--daily-limit", "1010"), 2)
        self.assertEqual(api.urls, [])

    def test_budget_is_enforced_mid_run_counting_retries(self):
        # 어림값 기준 11회는 통과하지만 실제로는 재시도 때문에 예산이 먼저 바닥난다
        api = FakeAPI(25, fail=lambda op, q, n: (500, "boom") if q["page"] == "2" else None)
        with mock.patch.object(collect, "FALLBACK_TOTAL", 20):
            self.assertEqual(self.run_cli(api, "list", "--per-page", "10", "--daily-limit", "2", "--reserve", "0"), 1)
        self.assertEqual(len(api.urls), 2)
        self.assertIn("BudgetExceeded", self.store.runs()[0]["stopped"])

    def test_by_id_takes_youth_job_first(self):
        api = FakeAPI(8)
        self.run_cli(api, "list")
        api.urls.clear()
        self.assertEqual(self.run_cli(api, "detail", "--mode", "by-id"), 0)
        ids = [dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))["cond[서비스ID::EQ]"] for u in api.urls]
        self.assertEqual(ids[:6], ["S0000", "S0004", "S0001", "S0005", "S0002", "S0006"])
        self.assertEqual(len(ids), 12)  # 노인 돌봄 2건은 빠지고 6건 × 2
        self.assertNotIn("serviceDetail", self.store.latest())  # 일부 대상 수집은 전량 최신본이 아니다

    def test_auto_mode_picks_cheaper_plan(self):
        api = FakeAPI(25)
        self.run_cli(api, "list")
        self.assertEqual(self.run_cli(api, "detail"), 0)
        self.assertEqual([r["mode"] for r in self.store.runs()[1:]], ["pages", "pages"])
        self.assertEqual(len(self.store.load_rows("supportConditions")), 25)

    def test_shifted_pages_are_not_called_success(self):
        # 수집 도중 목록이 밀려 같은 행이 두 번 오고 하나가 빠진 경우
        api = FakeAPI(20)
        dup = json.dumps({"totalCount": 20, "data": api.rows[9:19]}, ensure_ascii=False)
        api.fail = lambda op, q, n: (200, dup) if q["page"] == "2" else None
        self.assertEqual(self.run_cli(api, "list", "--per-page", "10"), 1)
        run = self.store.runs()[0]
        self.assertEqual((run["status"], run["unique"], run["duplicates"]), ("partial", 19, 1))


if __name__ == "__main__":
    unittest.main()
