# FinFlow — 금융 뉴스를 '용어 + 근거'로 읽게 돕는 RAG 서비스

[![tests](https://github.com/gawounnx/finflow/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/gawounnx/finflow/actions/workflows/tests.yml)

> 금융 입문자가 뉴스 속 낯선 용어를 물으면, 한국은행 공식 정의와 최근 7일 기사 근거를 함께 보여주는 개인 프로젝트입니다.
> 데이터 수집부터 색인 갱신, 검색, 배포까지 직접 설계하고 운영했습니다.

**[▶ 데모 앱](https://finflow-app-742422896041.asia-northeast3.run.app)** · [아키텍처](docs/architecture.md) · [평가](finflow/scripts/rag/README.md) · [개발 이력](docs/development-history.md)

<!-- TODO: 질문 → 답변 → 근거 확인 흐름 GIF (docs/assets/demo.gif) -->
<!-- ![FinFlow 데모](docs/assets/demo.gif) -->

---

## 왜 만들었나

주식 투자를 시작하며 뉴스, 공시, 금융용어를 각기 다른 곳에서 찾아야 했고, 정보가 서로 연결되지 않아 기사 한 편을 이해하는 데에도 오래 걸렸습니다. 투자 판단 이전에 '용어를 몰라 기사를 못 읽는' 장벽부터 넘어야 했고, 저와 같은 투자 입문자도 비슷한 장벽을 겪을 것이라 생각했습니다.

FinFlow는 이 이동을 한 화면으로 줄입니다.

| 기존 방식 | FinFlow |
| --- | --- |
| 사전 검색 → 기사 재독 → 다른 기사 검색 | 질문 한 번에 **공식 정의 + 관련 기사 + 원문 링크** |
| 출처가 섞인 일반 LLM 답변 | **한국은행 용어집과 수집된 기사에만 근거**해 답변하고 출처 표시 |
| 시점이 불분명한 정보 | 기사 날짜를 표시하고, "금통위 직후 환율"처럼 **시점이 있는 질문은 해당 시점 보도를 우선** |

## 결과 한눈에

| 항목 | 수치 | 근거 |
| --- | --- | --- |
| 금융용어 색인 | 한국은행 PDF → 용어 **770건**, 벡터 청크 **1,121건** 재현 | [재현 결과](finflow/scripts/terms/README.md#4-검증-방법과-결과) |
| 뉴스 갱신 | 하루 3회(08·12·18시) 자동 수집, 최근 7일 보관, 재실행 시 중복 **0건** | [평가 기록](docs/evaluation.md) |
| 응답 평가 | 18문항 자동 기준 **15~16/18 통과**, 실행 오류 0건 (키워드 채점이라 실행마다 ±1 변동 → LLM 채점 도입 예정) | [PR #21](https://github.com/gawounnx/finflow/pull/21), [11월 28일 평가 원본 기록](finflow/scripts/rag/evaluation_results/2026-11-28/) |
| 회귀 테스트 | GitHub Actions에서 PR마다 **381건** 통과 (앱·뉴스·스냅샷·용어 파이프라인, 지연 시간 측정, 방문 집계 SQL 뷰). 임베딩 기준값 비교는 모델이 없으면 건너뛰지 않고 실패 처리, sentence-transformers 실시간 비교는 별도 job | [CI](https://github.com/gawounnx/finflow/actions/workflows/tests.yml), [PR #82](https://github.com/gawounnx/finflow/pull/82) |
| 응답 시간 | warm 평균 **29.0s → 17.1s (-41%)**, p95 41.7s → 23.0s | [PR #21](https://github.com/gawounnx/finflow/pull/21) |
| 기준금리 결정 카드 | 2004년 이후 금리 변경 52건: 한국은행 결정문 요약 + 코스피·원/달러 1일·1주·1달 변화율 (ECOS → BigQuery `finflow.rate_decisions`) | [PR #111](https://github.com/gawounnx/finflow/pull/111) |

## 개선 기록

측정 → 개선 → 재측정 순서로 진행하고, 개선 하나마다 PR 하나에 Before/After를 남깁니다.

| 개선 | 지표 | Before | After | 근거 |
| --- | --- | --- | --- | --- |
| 질문 분석·용어 재정렬의 LLM 추론 수준 조정 | 응답 시간 평균 (warm) | 29.0s | **17.1s (-41%)** | [PR #21](https://github.com/gawounnx/finflow/pull/21) |
| 〃 | 응답 시간 p95 | 41.7s | **23.0s (-45%)** | 〃 |
| 〃 | 검색 정확도 (용어 recall, 뉴스 적중률) | 기준 | **동일** | 〃 |
| 〃 | 답변 통과 문항 (18문항, 키워드 기준) | 16/18 | 15/18 (줄어든 1건은 전후 설정 각 3회 재실행 6/6 통과 → 출력 표현 변동) | 〃 |
| PyTorch 제거 | 콜드 첫 화면 (브라우저, 배포 직후 새 리비전 1회) | 35.0s | **11.35s (-68%)** | [PR #74](https://github.com/gawounnx/finflow/pull/74), [배포 기록](finflow/docs/deployments/2026-12-07-5b61568/README.md) |
| 〃 | 첫 화면 중 import (서버 로그 1회) | 28.9s | **5.29s (-82%)** | 〃 |
| 〃 | 검색 임베딩 결과 | 기준 | **동일** (저장된 문서 벡터 3,415건 최대 차이 1.04e-7, 질문 180개 top-10 180/180 동일) | 〃 |
| 근거(용어·뉴스)를 답변보다 먼저 표시 | 근거가 보이는 시각 (18문항 평균, 로컬 1회씩) | 18.01s | **6.05s (-66%)** | [PR #72](https://github.com/gawounnx/finflow/pull/72) |
| 임베딩 모델을 이미지에 포함 | 새 인스턴스 첫 질문의 용어 검색 (`term_search`, 트래픽 0% 리비전 각 2회 평균) | 5.37s | **2.27s (-58%)**. 배포 후 운영 1회 2.00s | [PR #80](https://github.com/gawounnx/finflow/pull/80), [배포 기록](finflow/docs/deployments/2026-12-07-dd16fcb-b20fb0c-5665cd3/README.md) |
| 원인 질문 답변은 뉴스 근거로만, 일반론은 "일반적으로는"으로 구분 | 근거 없이 원인을 단정한 답변 (원인 질문 7개 × 3회, 고정 색인) | 9/21 | **2/21** | [PR #102](https://github.com/gawounnx/finflow/pull/102), [보고서](finflow/scripts/rag/evaluation_results/2026-12-07-cause-grounding/report.md) |
| 〃 | "이번 주 코스피 변동 원인"의 뉴스 근거 원인 문장 (답변당 평균, 3회) | 2.67 | **6.0** (원인 설명 유지) | 〃 |
<!-- 다음 개선부터 한 줄씩 추가 -->

### 사례: 근거 없는 원인 단정 줄이기

- **문제**: 뉴스에 원인이 없는 "외국인 순매도가 이어지는 이유"에 3번 모두 "주요 이유는 환차손 우려와 위험회피심리 때문"처럼 단정했습니다. 뉴스 요약에는 '환차'와 '위험회피'라는 말이 없었습니다.
- **해결**: 원인 질문일 때만 답변 프롬프트에 [원인 질문 규칙]을 붙였습니다. 원인은 뉴스에 서술된 것만 기사와 함께 말하고, 뉴스에 원인이 없으면 먼저 밝히고, 뉴스에 없는 일반 원리는 "일반적으로는"으로 구분합니다.
- **결과**: 근거 없이 원인을 단정한 답변 9/21 → 2/21 (원인 질문 7개 × 3회, 고정 색인). "이번 주 코스피 변동 원인"의 뉴스 근거 원인 문장은 2.67 → 6.0으로 원인 설명이 줄지 않았습니다. ([PR #102](https://github.com/gawounnx/finflow/pull/102), [보고서](finflow/scripts/rag/evaluation_results/2026-12-07-cause-grounding/report.md))

## 구조

```mermaid
flowchart TD
    T["금융용어 색인<br/>수동 생성"] -. 수동 반영 .-> S[("GCS 스냅샷")]
    N["뉴스 색인<br/>정기 자동 갱신"] -- 자동 업로드 --> S
    S -- 앱에 적용 --> D[("앱 ChromaDB<br/>용어 · 뉴스")]
    U["사용자 질문"] --> A["질문 분석"]
    A --> B["금융용어 검색·재정렬"]
    B --> C["뉴스 검색"]
    C --> E["답변·출처 표시"]
    D -. 읽기 .-> B
    D -. 읽기 .-> C
```

금융용어 색인은 필요할 때 직접 만들어 스냅샷에 수동으로 반영하고, 뉴스 색인은 정기 작업이 자동으로 갱신해 같은 스냅샷에 올립니다. 단계별 상세도와 운영 설정은 [아키텍처와 기술 결정](docs/architecture.md#전체-흐름)에 있습니다.

| 영역 | 코드와 문서 |
| --- | --- |
| 금융용어 색인 | [금융용어 파이프라인과 재현](finflow/scripts/terms/README.md) |
| 뉴스 갱신 | [뉴스 파이프라인](finflow/scripts/pipelines/run_news_pipeline.py) |
| 앱·검색 | [앱과 실행 환경](finflow/README.md) |
| 방문 분석 | [이벤트 로그 → BigQuery 뷰](finflow/analytics/README.md) |

## 기술 결정

| 결정 | 이유 | 대가 |
| --- | --- | --- |
| 원본 테이블(BigQuery)과 검색 색인(ChromaDB) 분리 | BigQuery는 `article_id`로 이미 적재된 기사를 걸러 중복 적재를 막고, 색인 단계는 여기서 최근 7일 기사를 읽어 청크를 만듦. 색인을 다시 만들 때도 같은 테이블을 기준으로 씀 | 두 저장소의 버전 관리 필요 |
| ChromaDB를 **GCS 스냅샷**으로 배포 | Cloud Run은 디스크가 휘발성이라 색인을 이미지와 분리해 재배포 없이 교체 | 앱이 화면 요청 시 직전 확인 후 5분이 지났으면 새 세대를 확인하고, 내려받아 검증한 뒤 교체하는 로직 필요 |
| 뉴스 검색 = 키워드 + 벡터 하이브리드 | 금통위·환율처럼 고유명사와 시점이 중요한 질문에서 키워드 일치를 반영하기 위함 (벡터 단독과의 비교는 측정 예정) | 점수 가중치 튜닝 필요 |
| 정적 임베딩을 직접 계산 | 모델이 표 조회+평균이라 PyTorch 불필요. sentence-transformers와 같은 값인지는 저장해 둔 기준값 테스트로 확인 ([개발 이력](docs/development-history.md#첫-접속-시간-개선-pytorch-제거)) | 신경망 모델로 바꾸면 재도입 필요 (그때는 코드가 바로 멈추도록 막아 둠) |
| 방문 분석 = 앱 이벤트 → Cloud Logging → BigQuery → SQL 뷰 | 별도 수집 서버 없이 앱이 이벤트를 JSON 한 줄로 남기고, 로그 싱크로 BigQuery에 쌓아 SQL 뷰로 집계. 익명 세션 ID만 남기고 개인 정보(IP·User-Agent 원문·질문 원문)는 수집하지 않음 | 싱크의 중복 적재와 옛 형식 이벤트의 중복을 뷰에서 걸러야 함. 뷰 SQL은 샘플 데이터 테스트(CI)로 확인 |
| 빈 DB·인증 실패를 정상으로 보지 않음 | clone 직후 빈 색인이 "정상"으로 보이던 버그 발견 | 상태 점검·예외 처리 코드 추가 ([트러블슈팅](docs/troubleshooting.md)) |

## 다음 단계

멘토 피드백을 받아 아래 순서로 개선하고 있습니다. <!-- Milestone을 만든 뒤 링크 추가: 진행 상황은 [Milestone: v2](https://github.com/gawounnx/finflow/milestone/1)에서 확인할 수 있습니다. -->

1. **측정 먼저**: 단계별 응답 시간과 검색 지표(Hit@5, MRR) 기준선 기록
2. **품질**: 평가 세트를 40문항 이상으로 확장하고, 생성 품질(Faithfulness, Answer Relevance)은 LLM-as-a-Judge로 측정
3. **속도**: 병목 구간 병렬화·LLM 호출 축소, 개선 전후 수치 기록
4. **근거 품질 → 첫 응답 속도**: 원인 질문의 뉴스 근거를 출처 등급·템플릿 중복 기준으로 순위 조정([#86](https://github.com/gawounnx/finflow/issues/86)) → 예시 질문 답변을 뉴스 Job에서 미리 만들어 바로 표시([#91](https://github.com/gawounnx/finflow/issues/91))
5. **사용자 검증**: 금융 입문자 5~10명 대상, 포털 검색 대비 사용성 테스트

## 실행

```bash
cd finflow
python -m pip install -r requirements-dev.txt
cp .env.example .env          # Gemini 설정 입력
python scripts/vectorstores/download_chroma_snapshot.py
streamlit run app_ui.py
```

자세한 데이터 준비, 테스트, 컨테이너 실행은 [실행·재현 안내](docs/reproduction.md)를 참고하세요. 현재 운영 중인 2026-12-07 배포(앱·뉴스 Job)의 이미지, 검증 범위, 롤백 방법은 [배포 기록](finflow/docs/deployments/2026-12-07-35671a4-6391028-72e6efb/README.md)에 있습니다.

## 만든 사람

차가원 (@gawounnx). 금융 데이터 수집부터 검색 품질 평가, 응답 속도 개선, 배포 운영까지 직접 설계하고 개선해 온 개인 프로젝트입니다. 작업 범위와 기여 내역은 [개인 기여](docs/contribution-and-roadmap.md)에 정리해 두었습니다.

데이터 출처: 한국은행 「2026 경제금융용어 800선」, 네이버 뉴스 검색 API, 한국은행 ECOS API, 통화정책방향 결정문
