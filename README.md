# gov-benefits-agent

사용자의 상황을 인터뷰로 묻고, 정부24 공공서비스 중 받을 가능성이 있는 혜택을 근거와 함께 찾아주는 에이전트입니다. 지금까지 만든 것은 정부24 전량 수집기, 데이터 리포트, 조건 코드와 거주 지역으로 거르는 1차 판정 엔진입니다. 원문은 나이만 코드와 비교합니다. 나머지 요건을 원문에서 읽는 판정과 인터뷰는 아직 구현하지 않았습니다.

> 상태 (2026-12-30): [M0 스파이크](ml/m0_spike/README.md) 완료, [M1 수집 파이프라인](ml/m1_pipeline/README.md) 최소판과 규칙 엔진(조건 코드 + 지역) 동작. 지역까지 보면 가상 인물별 후보 313~347건, 세 명 공통 후보 233건. 후보에서 뽑은 30건 중 실제로 맞는 것은 5건(17%, 95% 구간 7~34%)이라([라벨 집계](docs/experiments/2026-12-29-label-results.md)), 추천할 것만 앞에 보이도록 [네 층으로 나누는 중](docs/experiments/2026-12-30-m2-layers-v2.md)입니다. 키워드 규칙으로 뽑은 핵심 추천 46건은 30건을 확인해 보니 80%가 핵심이었고(95% 구간 70~87%, [라벨 집계](docs/experiments/2026-12-30-layer-labels.md)), 받을 수 있는지까지 확인된 것은 43%입니다. 연소득을 물어도 50%까지만 올라([실험](docs/experiments/2026-12-30-m2-income-question.md)) 질문이 더 필요합니다. 놓치는 핵심도 있습니다. LLM이 원문을 읽는 방식도 [비교](docs/experiments/2026-12-30-m2-llm-layers.md)했지만 더 낫지 않아 보류했습니다. 아직 안 된 것: 원문을 읽는 판정(나이 비교만 있음), LLM 설명.

## 파이프라인 흐름

```mermaid
flowchart LR
    API["정부24 공공서비스 API"]
    Ingest["전량 수집기 (예산 관리 · 원문 저장 · 실행 기록)"]
    Report["데이터 리포트"]
    Region["지역 판별 (기관코드 · 이름 규칙)"]
    Rule0["규칙 엔진 (조건 코드 · 거주지 · 원문 나이 비교)"]

    subgraph Planned["설계 단계 (미구현 · 점선)"]
        direction LR
        Delta["정규화 · 변경 감지"]
        Rule["원문까지 읽는 판정 (지원대상 원문 중심 · 코드 보조 → 가능 / 정보 부족 / 불가)"]
        LLM["LLM 설명 · 인터뷰 (질문 생성 · 원문 근거 인용)"]
    end

    API -->|"구현 완료"| Ingest
    Ingest --> Report
    Ingest --> Region
    Ingest --> Rule0
    Region --> Rule0
    Ingest -.->|"설계"| Delta
    Delta -.-> Rule
    Rule0 -.-> Rule
    Rule -.->|"판정 결과 + 근거"| LLM

    classDef planned stroke-dasharray: 5 5;
    class Planned,Delta,Rule,LLM planned;
```

## 문제 → 판단 → 결과

**문제.** 정부24 공공서비스는 1만 건이 넘습니다. 자격 조건이 코드와 글에 나뉘어 있어서, 신청해도 되는지 혼자 판단하기 어렵습니다. 신청 기간을 놓치면 다음 기회를 기다려야 합니다.

**처음 판단.** 정부24는 성별·나이·소득·생애·가구 조건을 코드로 제공합니다. 처음에는 이 코드로 1차 판정을 하고, 코드에 없는 조건만 원문으로 보완하려 했습니다.

**M0에서 확인한 것 (2026-12-26).** 목록 10,850건을 모두 수집했습니다. 상세와 지원조건은 청년·구직 관련 서비스에서 40건을 뽑아 봤습니다. API 호출 102번은 모두 성공했습니다.

| 확인 항목 | 결과 | 범위 |
|---|---|---|
| 지원대상 원문이 채워진 비율 | 100% | 목록 10,850건 |
| 선정기준 원문이 채워진 비율 | 9.7% | 목록 10,850건 |
| 성별·소득·생애·가구 코드로는 아무도 걸러지지 않는 서비스 | 8건 (20%) | 표본 40건 |
| 걸러 주는 코드 그룹이 1개뿐인 서비스 | 23건 (57.5%) | 표본 40건 |
| 가구 "해당사항없음"과 다른 가구 코드가 함께 켜진 서비스 | 28건 (70%) | 표본 40건 |

마지막 항목은 논리적으로 맞지 않는 조합입니다. 실행 전에 입력할 때 전부 체크하는 습관이 있을 거라 보고 75%로 예상했는데, 실제는 70%였습니다.

**바꾼 판단.** 코드만 믿으면 "누구나 가능"으로 잘못 읽히는 서비스가 나옵니다. 그래서 판정의 중심을 지원조건 코드에서 지원대상 원문으로 옮기고, 코드는 보조 정보로 쓰기로 했습니다. 선정기준은 비어 있는 경우가 많아 중심으로 삼을 수 없었습니다. ([ADR-0001](docs/adr/0001-rule-engine-decides-llm-explains.md))

**전량으로 다시 확인.** 상세와 조건도 1,000건씩 받을 수 있어, 호출 33번으로 목록·상세·조건 10,860건씩을 모두 모았습니다. 건별로 받으면 21,720번이 필요해 하루 한도를 넘습니다. 전량에서도 개인·가구 대상 서비스의 23.7%는 성별·소득·생애·가구 코드로 아무도 걸러지지 않았습니다. ([M1 실험](docs/experiments/2026-12-28-m1-full-collection.md))

지역 코드가 없어 소관기관명으로 지역을 정하는 규칙도 만들었습니다. 이름이 제각각인 지방공기업·출연기관 295곳에서 기관코드와 97.3% 일치했고, 나머지 8곳은 예외 목록으로 처리합니다.

규칙 엔진에 가상 인물 3명을 넣어 본 결과입니다. 먼저 조건 코드만 쓰고, 그다음 거주 지역을 더했습니다.

| 가상 인물 | 코드만 쓴 후보 | 지역까지 본 후보 | 정보 부족 |
|---|---|---|---|
| 청년 구직자 (26세, 경기도 남양주시) | 1,868건 (17.2%) | 347건 (3.2%) | 76건 |
| 대학생 (22세, 서울, 구는 모름) | 1,959건 (18.0%) | 316건 (2.9%) | 363건 |
| 직장인 (31세, 경기도, 시군은 모름) | 1,874건 (17.3%) | 313건 (2.9%) | 284건 |

"정보 부족"은 버리지 않고 되묻거나 원문을 확인할 서비스입니다. 거주 시군구를 모르는 경우, 개인과 사업자를 함께 받는 서비스, 코드와 원문의 나이가 다른 서비스가 여기에 들어갑니다. 원문에서 나이를 뽑는 규칙은 표본 50건에서 58%만 맞아, "불가"의 근거로는 쓰지 않습니다.

거주 시군구를 한 번 물으면 정보 부족이 대학생은 평균 80%, 직장인은 73% 줄어듭니다. 개인과 사업자를 함께 받는 서비스는 질문으로 풀리지 않아 원문을 읽어야 합니다. ([정보 부족 분해](docs/experiments/2026-12-29-needs-info-breakdown.md))

후보는 코드로 떨어지지 않았다는 뜻이지 받을 수 있다는 뜻이 아닙니다. 코드만 쓰면 1,575건이 세 명 모두에게 똑같이 나왔고, 지역을 더하면 233건으로 줄었습니다. 그래도 병사나 교직원만 받는 서비스가 청년 구직자의 후보에 남아 있습니다. 이런 직업은 조건 코드가 없어서 원문을 읽어야 합니다. ([규칙 엔진 실험](docs/experiments/2026-12-28-m2-rule-engine-v0.md), [지역 필터 실험](docs/experiments/2026-12-28-m2-region-filter.md))

**한계.** 후보 수는 쟀지만 판정이 맞는지는 아직 재지 않았습니다. 지역은 기관이 있는 곳으로 정하므로 실제 지원 대상 지역과 다를 수 있습니다. 그룹 안은 OR, 그룹 사이는 AND로 읽는 규칙도 공식 명세가 아니라 기존 구현 두 곳의 해석을 따른 것입니다. 나이 말고 다른 조건을 원문에서 뽑는 방법은 아직 정하지 않았습니다.

코드와 원문이 실제로 어긋난 사례는 [M0 실험 기록](docs/experiments/2026-12-23-m0-gov24-api-spike.md)에, 전체 수치는 [M0 필드 리포트](docs/experiments/m0-field-report.md)에 있습니다.

## AI를 쓰는 곳과 쓰지 않는 곳

자격 판정은 LLM에 맡기지 않는 것으로 설계했습니다. 같은 입력에 같은 답이 나와야 하고, 불가 사유를 댈 수 있어야 하기 때문입니다. 판정은 규칙 엔진이 `가능 / 정보 부족 / 불가` 세 상태로 내리고, LLM은 인터뷰 질문 문장과 원문을 인용한 설명만 맡습니다. 지금은 조건 코드와 지역으로 거르는 1차 판정만 있고 LLM 부분은 설계 단계입니다. 개발에서는 수집기, 리포트, 규칙 엔진 코드 작성을 Claude에 맡겼습니다. 결과는 단위 테스트 108개, 수집 실행 기록, 기관코드와의 대조, 별도 계산과의 비교로 확인했습니다.

최종 자격은 소관기관이 판단합니다. 이 서비스는 참고용입니다.

## 목표 구조

```text
정부24 API → 수집 파이프라인(raw 완료, staging/mart·변경 감지는 예정)
           → 지원대상 원문 중심의 규칙 엔진 판정 + 검색
           → 인터뷰 에이전트 → 근거 인용 설명 → 서류 체크리스트·마감 추적
```

검색 Recall@10, 판정 정확도, 인용 커버리지, 응답 시간, 질문당 비용은 구현한 뒤 잽니다. 아직 측정값이 없습니다.

## 실행

Python 3.10 이상이면 되고, 따로 설치할 패키지는 없습니다.

```bash
# 키 없이: 단위 테스트, 요청 계획 보기
python -m unittest ml/m0_spike/test_spike.py ml/m1_pipeline/test_collect.py ml/m1_pipeline/test_region_report.py ml/m2_rules/test_engine.py ml/m2_rules/test_needs_info_sheet.py ml/m2_rules/test_recall_sheet.py ml/m2_rules/test_score_labels.py ml/m2_rules/test_layers.py ml/m2_rules/test_layer_sheet.py ml/m2_rules/test_score_layers.py ml/m2_rules/test_llm_layers.py ml/m2_rules/test_income_question.py
python ml/m1_pipeline/collect.py detail --dry-run

# 키가 있으면: 전량 수집 (호출 33회)
python ml/m1_pipeline/collect.py list
python ml/m1_pipeline/collect.py detail

# 수집한 데이터로: 리포트 생성, 가상 인물별 후보 수
python ml/m1_pipeline/report.py
python ml/m2_rules/measure.py
python ml/m2_rules/needs_info.py

# 정밀도와 놓친 유형 집계 (빈 라벨이 있으면 남은 건수만 알려 줌)
python ml/m2_rules/score_labels.py

# 후보를 네 층으로 나눈 건수
python ml/m2_rules/layers.py

# 키워드 규칙과 LLM 분류 비교표 (저장된 결과만 읽음)
python ml/m2_rules/llm_layers.py report

# 연소득을 물었을 때 확정되는 자격 건수
python ml/m2_rules/income_question.py
```

실제 호출에는 공공데이터포털의 Decoding 키가 필요합니다. `.env.example`을 `.env`로 복사하고 `DATA_GO_KR_KEY`에 넣습니다. `.env`는 커밋하지 않습니다.

## 기록

- 작업 로그: [BUILDLOG.md](BUILDLOG.md)
- 설계 결정: [docs/adr/](docs/adr/README.md)
- 실험 기록: [docs/experiments/](docs/experiments/README.md)
- 마일스톤 회고: [docs/retrospectives/](docs/retrospectives/README.md)
- 전체 기획: [docs/design/project-plan.md](docs/design/project-plan.md)
