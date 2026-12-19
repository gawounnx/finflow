# FinFlow

[![tests](https://github.com/gawounnx/finflow/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/gawounnx/finflow/actions/workflows/tests.yml)

FinFlow는 금융 입문자가 뉴스 속 용어와 시장이 움직인 이유를 기사 원문과 함께 확인하는 금융 검색 서비스입니다. 한국은행의 기준금리 결정과 발표 전후 시장 반응도 한 화면에서 살펴볼 수 있습니다.

[서비스 바로가기](https://finflow-app-s4526ureta-du.a.run.app) · [포트폴리오](docs/portfolio.md) · [아키텍처](docs/architecture.md)

## 왜 FinFlow인가

일반 웹 검색에서는 용어 정의와 관련 기사를 따로 찾고, 어떤 기사가 질문에 답하는지 직접 판단해야 합니다. 범용 LLM에 같은 질문을 하면 답변은 빠르게 읽을 수 있지만, 실제로 보도된 설명과 일반적인 경제 원리를 구분하려면 원문을 다시 확인해야 합니다.

FinFlow는 검색 범위를 **한국은행 경제금융용어 770개(색인 청크 1,121건)**와 **최근 7일 금융 뉴스**로 좁혔습니다. 뉴스 색인은 12월 12일 운영 Job 실행 `finflow-news-job-8s5wt`에서 **2,127건**이었으며, 정기 수집에 따라 달라집니다. 별도 기준금리 화면에는 **금리 변경 결정 52건**의 한국은행 결정문 요약과 ECOS 기반 코스피·원/달러 환율 변화율을 제공합니다. [용어 색인 재현](finflow/scripts/terms/README.md) · [기준금리 카드 데이터](finflow/scripts/rate_decisions/README.md)

원인을 묻는 답변은 기사에서 확인되는 설명에 출처를 붙이고, 일반 경제 원리는 **“일반적으로는…”**으로 구분합니다. 직접 근거가 부족하면 그 범위를 먼저 밝힙니다. [원인 답변 평가](finflow/scripts/rag/evaluation_results/2026-12-11-market-cause-holdout-e2e/report.md)

## 주요 화면

**첫 화면** · 예시 질문과 뉴스 갱신 상태를 확인하고, 아래에서 기준금리 결정과 발표 전후 시장 지표를 살펴볼 수 있습니다.

![예시 질문 카드 간격을 보정한 FinFlow 데스크톱 첫 화면](finflow/docs/screenshots/2026-12-11-ui-redesign/desktop-1440x900-landing-spacing-fix.png)

**답변 화면** · 핵심 요약, 인과 경로, 근거 기사 카드, 금융용어 해설을 순서대로 읽을 수 있습니다.

![핵심 요약부터 금융용어 해설까지 이어지는 데스크톱 답변 화면](finflow/docs/screenshots/2026-12-11-ui-redesign/desktop-1440x900-answer.png)

**모바일** · 예시 질문과 기준금리 정보가 한 열로 이어집니다.

![FinFlow 모바일 첫 화면](finflow/docs/screenshots/2026-12-11-ui-redesign/mobile-390x844-landing.png)

## 핵심 엔지니어링 성과

| 영역 | 결과 | 구현과 검증 |
| --- | --- | --- |
| 예시 질문 응답 속도 ([#91](https://github.com/gawounnx/finflow/issues/91)) | 예시 6개의 서버 평균 **24.79초 → 46.6ms**, 개선 후 브라우저 클릭부터 답변 표시까지 평균 **0.61초** | 뉴스 Job이 답변을 ChromaDB 스냅샷에 함께 올립니다. 색인 식별자와 `pipeline_version` 해시가 일치할 때 저장된 답변을 사용합니다. [PR #118](https://github.com/gawounnx/finflow/pull/118) · [배포·실측 기록](finflow/docs/deployments/2026-12-11-ead4341/README.md) |
| 자유 질문 응답 속도 ([PR #124](https://github.com/gawounnx/finflow/pull/124)) | 로컬 반복 실험(질문 3개 × 3회 평균)에서 첫 답변 조각 **15.62초 → 6.04초**, 완료 **18.86초 → 9.19초**. 운영 0% 태그에서 직접 입력 1건은 첫 답변 조각 11.2초, 완료 **15.5초**(단건 측정) | 답변 생성의 사고 수준을 LOW로 낮추고, 용어 하나의 뜻만 묻는 질문은 Gemini 재정렬을 건너뜁니다. E2E 근거 없는 단정 1/21과 은행주 한계 고지 3/3을 유지했습니다. [실험 리포트](finflow/scripts/rag/evaluation_results/2026-12-13-free-query-latency/report.md) · [배포 기록](finflow/docs/deployments/2026-12-13-188edc8/README.md) |
| 뉴스 검색과 답변 신뢰도 | 직접 근거가 있는 Holdout 6문항의 **MRR@3 1.000 → 0.472 → 1.000**. 근거 없는 단정으로 채점된 답변 **4/21 → 1/21**, `rate-and-bank-stocks`의 직접 근거 한계 고지 **0/3 → 3/3** | `8acec77 → ef1e67d → 1dff9d5` 순으로 비교했습니다. 개발셋의 개선이 Holdout에서 뒤집힌 원인을 찾아 기존 검색어의 확장어를 보존하도록 고쳤습니다. [#86](https://github.com/gawounnx/finflow/issues/86) · [PR #119](https://github.com/gawounnx/finflow/pull/119) · [평가 리포트](finflow/scripts/rag/evaluation_results/2026-12-11-market-cause-holdout-e2e/report.md) |
| 종목 질문의 근거 표시 ([#126](https://github.com/gawounnx/finflow/issues/126)) | 원인 근거로 분류한 기사 **24건(맞음 20·경계 3·틀림 1) → 17건(맞음 17)**, 조건부 전망·반대 방향 기사를 원인으로 쓴 경우 **4건 → 0건**. Holdout MRR@3 1.000과 근거 없는 단정 1/21은 유지 | 질문에 실제로 나온 종목명만 인정해 그 종목을 언급한 기사만 후보로 쓰고, 원인 근거와 최근 관련 동향을 나눠 보여 줍니다. 질문 방향(상승·하락)과 반대인 기사는 원인에서 뺍니다. 21개 답변의 분류를 기사 원문과 사람이 대조했습니다. [PR #127](https://github.com/gawounnx/finflow/pull/127) · [PR #128](https://github.com/gawounnx/finflow/pull/128) · [평가 리포트](finflow/scripts/rag/evaluation_results/2026-12-13-stock-entity-search/report.md) · [배포 기록](finflow/docs/deployments/2026-12-19-2fb8835/README.md) |
| 금융 대시보드 UI | 데스크톱·모바일 반응형 화면과 4단 답변 구조. 대표 질문 카드의 태그와 텍스트 간격 **−3px → +12px**, 전체 테스트 **399개 통과** | 화면 요소의 위치와 Streamlit 래퍼의 계산된 스타일을 측정해 카드 범위의 음수 마진을 보정했습니다. [PR #120](https://github.com/gawounnx/finflow/pull/120) · [PR #121](https://github.com/gawounnx/finflow/pull/121) |

속도는 모바일 뷰포트 `390×844`에서 예시마다 한 번씩 측정한 결과입니다. 서버 비교는 `46e55be`의 실시간 RAG 처리 시간과 `ead4341`의 클릭 콜백부터 결과 구성까지의 시간입니다. 자유 입력 질문은 실시간 분석으로 처리합니다. [측정 조건과 문항별 결과](finflow/docs/deployments/2026-12-11-ead4341/README.md)

## 아키텍처와 배포

```mermaid
flowchart TD
    S["Cloud Scheduler · 08시, 12시, 18시 KST"] --> J["Cloud Run Job · finflow-news-job"]
    J --> N["네이버 뉴스 수집·정제"]
    N --> B[("BigQuery · 뉴스 원본")]
    B --> V["최근 7일 청킹·임베딩"]
    V --> C[("ChromaDB · 용어 및 뉴스 색인")]
    T["한국은행 금융용어 PDF"] -. "용어 색인 생성" .-> C
    C --> P["예시 답변 생성"]
    P --> G[("GCS · 색인과 예시 답변을 묶은 스냅샷")]
    G --> A["Cloud Run 앱 · 검증 후 스냅샷 전환"]
    A --> E{"예시 답변의 세대·버전 일치"}
    E -->|"일치"| R["저장 답변 표시"]
    E -->|"그 외"| L["하이브리드 검색·재정렬·Gemini 생성"]
    F["한국은행 결정문·ECOS"] --> K["기준금리 카드 · 빌드에 포함"]
    K --> A
```

앱은 요청이 들어올 때 직전 확인 후 5분이 지났으면 GCS의 최신 세대를 확인합니다. 새 색인이 검증을 통과하면 색인과 답변 번들이 함께 바뀝니다. 답변의 색인 식별자, 질문 목록 또는 검색·생성 코드와 설정의 `pipeline_version`이 일치하지 않으면 실시간으로 처리합니다. [아키텍처](docs/architecture.md) · [번들 검증 코드](finflow/src/suggestion_answers.py)

12월 19일 확인 기준으로 운영 리비전 `finflow-app-2fb8835`가 일반 트래픽 100%를 처리합니다. 직전 리비전 `finflow-app-188edc8`은 0% 태그로 남아 있습니다. 뉴스 Job도 같은 커밋의 이미지로 실행됩니다. 배포할 때는 0% 태그에서 헬스 체크와 예시 질문·자유 입력 경로를 확인한 뒤 트래픽을 전환합니다. [배포 기록](finflow/docs/deployments/2026-12-19-2fb8835/README.md) · [예시 답변 도입 배포 기록](finflow/docs/deployments/2026-12-11-ead4341/README.md)

## 로컬 실행과 테스트

저장소 루트에서 실행합니다. 스냅샷 다운로드에는 해당 GCS 객체를 읽을 수 있는 Google Cloud 인증이 필요합니다. [환경 설정과 재현 절차](docs/reproduction.md)

```bash
cd finflow
python -m pip install -r requirements-dev.txt
cp .env.example .env
# .env에 GEMINI_API_KEY 입력
python scripts/vectorstores/download_chroma_snapshot.py
streamlit run app_ui.py
```

```bash
python -m pytest tests -q -rs
```

### 검증

`f64db30`의 UI 핫픽스 기록은 **399 passed, 2 skipped, 11 subtests passed**입니다. 같은 커밋의 GitHub Actions에서 전체 pytest 작업과 임베딩 실시간 비교 작업이 모두 통과했습니다. [PR #121 검증 기록](https://github.com/gawounnx/finflow/pull/121) · [GitHub Actions 실행](https://github.com/gawounnx/finflow/actions/runs/48832728843)

## 상세 문서

- [포트폴리오](docs/portfolio.md) · 캐시 정합성, 검색 과적합, 데이터 운영, 화면 문제를 해결한 과정
- [Holdout·E2E 평가 리포트](finflow/scripts/rag/evaluation_results/2026-12-11-market-cause-holdout-e2e/report.md) · 고정 스냅샷에서의 3단 비교와 원본 산출물
- [Cloud Run 배포 기록 (2fb8835)](finflow/docs/deployments/2026-12-19-2fb8835/README.md) · 현재 운영 리비전, 앱·Job 동시 배포 절차, 롤백 대상
- [Cloud Run 배포 기록 (188edc8)](finflow/docs/deployments/2026-12-13-188edc8/README.md) · 자유 질문 응답 속도 개선 배포와 운영 실측
- [Cloud Run 배포 기록 (ead4341)](finflow/docs/deployments/2026-12-11-ead4341/README.md) · 사전 생성 도입 당시의 리비전, 실측, 롤백 절차
- [앱·파이프라인 상세](finflow/README.md) · 환경 변수, 데이터 준비와 실행 절차
- [개인 기여와 로드맵](docs/contribution-and-roadmap.md) · 차가원([@gawounnx](https://github.com/gawounnx))의 개발 범위와 후속 과제
- [검증 규칙](AGENTS.md) · 검색·배포·UI 변경 시 확인할 항목
