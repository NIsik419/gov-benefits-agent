# M1 수집 파이프라인 (최소판)

정부24 목록·상세·지원조건을 전량 받아 원문 그대로 저장하고, 실행 기록과 데이터 리포트를 남긴다. 표준 라이브러리만 쓴다 (Python 3.10+). M0의 URL 조립·전송·조건 그룹 정의를 가져다 쓴다.

```bash
# 네트워크 없이 호출 수와 예산만 계산
python ml/m1_pipeline/collect.py list --dry-run
python ml/m1_pipeline/collect.py detail --dry-run

# 수집 (.env 에 DATA_GO_KR_KEY 필요)
python ml/m1_pipeline/collect.py list
python ml/m1_pipeline/collect.py detail

# 저장된 원본으로 리포트 (API 호출 없음)
python ml/m1_pipeline/report.py

# 테스트 (키 없이)
python -m unittest ml/m1_pipeline/test_collect.py ml/m1_pipeline/test_region_report.py
```

## 수집 방식과 호출 수 (전체 10,860건)

| 방식 | 호출 수 | 하루 예산 안인가 |
|---|---|---|
| 목록 전량, 페이지 1,000건씩 | 11 | 예 |
| 상세+조건 전량, 페이지 (`--mode pages`, 기본 선택) | 22 | 예 |
| 상세+조건 청년·구직 883건, 단건 조회 (`--mode by-id`) | 1,766 | 예 |
| 상세+조건 전량, 단건 조회 | 21,720 | 아니오 |

페이지 수집이 청년·구직만 단건으로 받는 것보다도 싸서 전량을 받는다. 단건 조회는 바뀐 서비스만 다시 받을 때를 위해 남겨 둔다. 이때는 청년+구직 → 청년 → 구직 순서로 받는다.

## 예산

- 하루 한도 10,000회에서 예비 1,000회를 뺀 만큼만 쓴다. 오퍼레이션별 한도가 따로인지는 확인하지 못해 셋을 합쳐서 센다.
- 요청을 보내기 전에 `data/usage/날짜.json`에 센다. 재시도도 센다. 다른 PC에서 쓴 호출은 알 수 없다.
- 계획이 예산을 넘으면 시작하지 않고(종료 코드 2), 도중에 바닥나면 그 자리에서 멈춘다. 401·403·429도 바로 멈춘다.

## 저장 (`data/`, 커밋하지 않음)

| 경로 | 내용 |
|---|---|
| `raw/m1/<run_id>/<op>/page-0001.json` | 응답 원문 |
| `raw/m1/latest.json` | 오퍼레이션별 마지막 성공 수집. 일부만 받은 실행은 여기에 올리지 않는다 |
| `runs/collection_runs.jsonl` | 실행마다 시각, 기대·수신·고유 건수, 중복, 호출 수, 실패 목록, 중단 이유 |

## 아직 없는 것

staging/mart 정규화, 해시 기반 변경 감지, 신청기간 날짜 해석, 매일 실행.
