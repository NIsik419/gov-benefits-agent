"""키 없이 돌리는 테스트: 가짜 응답으로 list → sample → report 흐름 확인.

python -m unittest ml/m0_spike/test_spike.py
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import spike  # noqa: E402


def fake_rows(n):
    rows = []
    names = ["청년 구직활동 지원금", "청년 월세 지원", "중장년 일자리 연계", "노인 돌봄", "소상공인 경영 지원"]
    for i in range(n):
        name = names[i % len(names)]
        rows.append({
            "서비스ID": f"SVC{i:05d}", "서비스명": f"{name} {i}",
            "지원대상": "만 19~34세 미취업 청년" if "청년" in name else "",
            "선정기준": "", "서비스분야": "고용·창업" if "일자리" in name or "구직" in name else "주거·자립",
            "사용자구분": "소상공인" if "소상공인" in name else "개인",
            "신청기한": "상시신청" if i % 2 else "2026.12.31",
        })
    return rows


class FakeAPI:
    def __init__(self, n=23, honor_detail_filter=True, key_ok=True):
        self.rows = fake_rows(n)
        self.honor = honor_detail_filter
        self.key_ok = key_ok
        self.urls = []

    def __call__(self, url, headers):
        self.urls.append(url)
        if not self.key_ok:
            return 401, json.dumps({"code": -4, "msg": "등록되지 않은 인증키 입니다."}, ensure_ascii=False)
        parsed = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(parsed.query))
        op = parsed.path.rsplit("/", 1)[-1]
        page, per = int(q["page"]), int(q["perPage"])
        sid = q.get("cond[서비스ID::EQ]")
        if op == "serviceList" or (sid is None and op != "serviceList"):
            src = self.rows[(page - 1) * per: page * per]
            if op == "serviceList":
                data = src
            elif op == "serviceDetail":
                data = [{"서비스ID": r["서비스ID"], "서비스명": r["서비스명"], "구비서류": "신분증"} for r in src]
            else:
                data = [{"서비스ID": r["서비스ID"], "JA0327": "Y"} for r in src]
            body = {"currentCount": len(data), "data": data, "matchCount": len(self.rows), "page": page,
                    "perPage": per, "totalCount": len(self.rows)}
            return 200, json.dumps(body, ensure_ascii=False)
        elif op == "serviceDetail":
            src = [r for r in self.rows if r["서비스ID"] == sid] if self.honor else self.rows[:per]
            data = [{"서비스ID": r["서비스ID"], "서비스명": r["서비스명"], "구비서류": "신분증", "법령": None} for r in src]
        else:
            odd = int(sid[3:]) % 2 == 1
            data = [{"서비스ID": sid, "서비스명": "x", "JA0101": "Y", "JA0102": "Y",
                     "JA0201": "Y", "JA0202": None,
                     "JA0326": None, "JA0327": "Y", "JA0322": None if odd else "Y",
                     "JA0410": "Y", "JA0411": "Y" if odd else None,
                     "JA1101": "Y" if sid.endswith("5") else None,
                     "JA0110": 19, "JA0111": 34}]
        body = {"currentCount": len(data), "data": data, "matchCount": len(self.rows) if op == "serviceList" else len(data),
                "page": page, "perPage": per, "totalCount": len(self.rows)}
        return 200, json.dumps(body, ensure_ascii=False)


class SpikeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "raw"
        self.rep = Path(self.tmp.name) / "report.md"
        os.environ["DATA_GO_KR_KEY"] = "test+key/=="

    def tearDown(self):
        self.tmp.cleanup()

    def run_all(self, api, *extra):
        return spike.main(["all", "--out", str(self.out), "--report-path", str(self.rep),
                           "--per-page", "10", "--sample-size", "6", "--sleep", "0", *extra], transport=api)

    def test_full_flow(self):
        api = FakeAPI()
        self.assertEqual(self.run_all(api), 0)
        self.assertEqual(len(spike.read_jsonl(self.out / "service_list.jsonl")), 23)
        self.assertEqual(sum(1 for u in api.urls if "/serviceList?" in u), 3)
        self.assertIn("serviceKey=test%2Bkey%2F%3D%3D", api.urls[0])  # 키 인코딩
        notes = spike.read_jsonl(self.out / "sample_notes.jsonl")
        self.assertTrue(notes and all(n["detail"] == "ok" for n in notes))
        # 소상공인 대상은 샘플에서 빠진다
        self.assertFalse(any("소상공인" in n["서비스명"] for n in notes))
        text = self.rep.read_text(encoding="utf-8")
        for s in ("serviceList totalCount: 23", "| 서비스ID |", "JA0327", "상시신청", "공식 명세 아님",
                  "| 생애·직업 |", "| 가구 |", "사업자 코드", "19~34"):
            self.assertIn(s, text)

    def test_limit_pages(self):
        api = FakeAPI()
        spike.main(["list", "--out", str(self.out), "--per-page", "10", "--limit", "1", "--sleep", "0"], transport=api)
        self.assertEqual(len(spike.read_jsonl(self.out / "service_list.jsonl")), 10)

    def test_detail_filter_ignored_is_reported(self):
        api = FakeAPI(honor_detail_filter=False)
        self.run_all(api)
        notes = spike.read_jsonl(self.out / "sample_notes.jsonl")
        self.assertTrue(any(n["detail"].startswith(("filter_ignored", "not_found")) for n in notes))

    def test_bad_key_no_retry_and_logged(self):
        api = FakeAPI(key_ok=False)
        spike.main(["list", "--out", str(self.out), "--sleep", "0"], transport=api)
        self.assertEqual(len(api.urls), 1)  # 401 은 재시도 안 함
        calls = spike.read_jsonl(self.out / "calls.jsonl")
        self.assertEqual(calls[0]["status"], 401)
        self.assertIn("인증키", calls[0]["error_body"])

    def test_dry_run_no_network(self):
        api = FakeAPI()
        del os.environ["DATA_GO_KR_KEY"]
        self.assertEqual(self.run_all(api, "--dry-run"), 0)
        self.assertEqual(api.urls, [])

    def test_full_fetch_mode(self):
        api = FakeAPI()
        self.assertEqual(self.run_all(api, "--fetch-mode", "full"), 0)
        self.assertEqual(len(spike.read_jsonl(self.out / "serviceDetail_full.jsonl")), 23)
        self.assertFalse(any("cond%5B" in u for u in api.urls))
        notes = spike.read_jsonl(self.out / "sample_notes.jsonl")
        self.assertTrue(notes and all(n["detail"] == "ok" and n["conditions"] == "ok" for n in notes))

    def test_classify_group(self):
        g = spike.CONDITION_GROUPS["생애·직업"]
        codes = ["JA0322", "JA0326", "JA0327"]
        self.assertEqual(spike.classify_group({"JA0327": "Y"}, g, codes), ("일부만 켜짐", False))
        self.assertEqual(spike.classify_group({"JA0326": "Y", "JA0327": "Y"}, g, codes), ("전부 켜짐", False))
        self.assertEqual(spike.classify_group({"JA0322": "Y", "JA0327": "Y"}, g, codes), ("해당사항없음 켜짐", True))
        self.assertEqual(spike.classify_group({"JA0322": "Y"}, g, codes), ("해당사항없음 켜짐", False))
        self.assertEqual(spike.classify_group({"JA0327": "N"}, g, codes), ("아무것도 안 켜짐", False))
        # 성별 그룹에 나이 코드가 섞이지 않는다
        self.assertEqual(spike.group_codes(spike.CONDITION_GROUPS["성별"], ["JA0101", "JA0102", "JA0110", "JA0111"]),
                         ["JA0101", "JA0102"])

    def test_report_rebuild_without_calls(self):
        api = FakeAPI()
        self.run_all(api)
        n_calls = len(api.urls)
        self.rep.unlink()
        self.assertEqual(spike.main(["report", "--out", str(self.out), "--report-path", str(self.rep)], transport=api), 0)
        self.assertEqual(len(api.urls), n_calls)
        self.assertIn("5-1. 그룹별 상태", self.rep.read_text(encoding="utf-8"))

    def test_header_auth(self):
        c = spike.Client("k", self.out, auth="header")
        url, headers = c.build_url("serviceList", {"page": 1})
        self.assertEqual(headers["Authorization"], "Infuser k")
        self.assertNotIn("serviceKey", url)


if __name__ == "__main__":
    unittest.main()
