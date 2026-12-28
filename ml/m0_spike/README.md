# M0 스파이크: 정부24 공공서비스 API 응답 확인

표준 라이브러리만 쓴다 (Python 3.10+, 설치 없음).

## 준비
1. 공공데이터포털 마이페이지에서 **Decoding 키**를 복사해 `.env` 에 넣는다 (`.env.example` 참고, `.env` 는 커밋 금지).
   ```
   DATA_GO_KR_KEY=복사한_Decoding_키
   ```
2. 레포 루트에서 실행한다 (원본은 `data/raw/m0/`, gitignore 됨).

## 실행
```bash
# 네트워크 없이 요청 계획만 보기
python ml/m0_spike/spike.py all --dry-run

# 키가 활성화됐는지 확인 (목록 1페이지만)
python ml/m0_spike/spike.py list --limit 1

# 전체: 목록 전량 → 청년·구직 샘플 40건 상세·지원조건 → 리포트
python ml/m0_spike/spike.py all

# 리포트만 다시 만들기 (data/raw/m0 원본만 읽음, API 호출 없음)
python ml/m0_spike/spike.py report

# 지원조건 그룹 통계를 1만 건 전체로 보고 싶을 때 (상세·지원조건 전량 페이지 수집, 각 20여 호출)
python ml/m0_spike/spike.py sample --fetch-mode full
python ml/m0_spike/spike.py report
```

자주 쓰는 옵션
- `--per-page 500` 목록 페이지 크기, `--limit N` 목록 최대 페이지 수
- `--sample-size 40`, `--seed 42` 샘플 크기와 고정 시드
- `--fetch-mode full` 상세·지원조건을 단건 조회 대신 전량 페이지 수집 (리포트에 `filter_ignored` 가 보이면 이걸로)
- `--auth header` 키를 `Authorization: Infuser <키>` 헤더로 보냄 (기본은 `serviceKey` 파라미터)

## 나오는 것
| 파일 | 내용 |
|---|---|
| `data/raw/m0/service_list.jsonl` | 목록 원본 전체 |
| `data/raw/m0/sample_detail.jsonl`, `sample_conditions.jsonl` | 샘플 상세·지원조건 원본 |
| `data/raw/m0/sample_notes.jsonl` | 샘플별 버킷(청년/구직)과 단건 조회 결과 |
| `data/raw/m0/calls.jsonl` | 호출마다 상태코드·지연시간·실패 응답 (키는 남기지 않음) |
| `docs/experiments/m0-field-report.md` | 필드 채움 비율, 예시값, 분포, 조건 그룹별 상태, 나이 값, 호출 통계 |

## 리포트 5절 읽는 법
- 코드를 그룹으로 묶는다: 성별(JA010x), 소득(JA02xx), 생애·직업(JA03xx, 해당사항없음 JA0322), 가구(JA04xx, 해당사항없음 JA0410), 사업자 4개(JA11xx·JA12xx·JA21xx·JA22xx). 나이(JA0110·JA0111)는 값으로 따로 본다.
- 그룹마다 서비스를 **일부만 켜짐 / 전부 켜짐 / 해당사항없음 켜짐 / 아무것도 안 켜짐**으로 나눈다. 실제로 사람을 거르는 건 '일부만 켜짐'뿐이다.
- 해석 규칙(그룹 안 OR, 그룹 사이 AND, 해당사항없음 켜짐 = 그 그룹 누구나 통과)은 **공식 명세가 아니라 기존 구현 2곳의 해석**이다.
- '해당사항없음+다른 코드 동시' 비율이 높으면 입력 시 '전부 체크' 습관의 신호.
- `supportConditions_full.jsonl` 이 있으면(전량 수집) 5b절에 전체 기준 표가 같이 나온다.

## 테스트 (키 없이)
```bash
python -m unittest ml/m0_spike/test_spike.py
```

## 주의
- 실행 전에 `docs/experiments/2026-12-23-m0-gov24-api-spike.md` 의 **예상** 칸부터 채운다.
- 인증키 오류(401)는 재시도하지 않고 `calls.jsonl` 에 응답 본문을 남긴다. 키 발급 직후에는 활성화까지 시간이 걸릴 수 있다.
- 공식 문서상 serviceDetail 에는 `cond` 파라미터가 없다. 단건 조회가 안 먹으면 리포트 6절에 `filter_ignored`/`not_found` 로 보이고, `--fetch-mode full` 로 다시 돌리면 된다.
