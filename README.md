# FinFlow

금융 뉴스를 읽다가 낯선 용어를 만나면 뜻을 찾아 다시 기사로 돌아와야 합니다. FinFlow는 금융 입문자가 질문하면 한국은행 금융용어를 바탕으로 뜻을 설명하고, 관련 뉴스의 맥락과 출처를 함께 보여주는 차가원의 개인 프로젝트입니다.

## 핵심 기능

- **금융용어 설명** — “기준금리가 뭐야?” 같은 질문에 용어 근거를 찾아 쉽게 설명합니다.
- **관련 뉴스 검색** — 질문에 맞는 최근 7일 기사에서 제목, 요약, 날짜와 원문 링크를 제공합니다. 금통위 결정과 직후 환율을 묻는 질문에는 대상·사건·시점이 일치하는 직접 보도를 우선합니다.
- **근거 확인** — 답변과 함께 검색된 금융용어와 기사를 확인할 수 있습니다.

## 구조

```mermaid
flowchart TD
    subgraph TERMS["① 금융용어 색인 생성 · 로컬 수동 실행"]
        direction TB
        T1["한국은행 PDF<br/>2026 경제금융용어 800선"] --> T2["추출 → 파싱 → 정제"]
        T2 --> T3["청킹<br/>BigQuery 조회 또는 정제 JSON"]
        T3 --> T4["임베딩"]
        T4 --> T5[("ChromaDB financial_terms<br/>기본 경로 data/terms/chroma")]
    end

    subgraph NEWS["② 뉴스 정기 갱신 · 운영"]
        direction TB
        N0["Cloud Scheduler finflow-news-daily<br/>매일 08·12·18시 KST"] --> N1["Cloud Run Job finflow-news-job"]
        N1 --> N2["기존 GCS 스냅샷 내려받기<br/>financial_terms 포함"]
        N2 --> N3["네이버 뉴스 API 수집·검증"]
        N3 --> N4["GCS 원본 JSON 업로드"]
        N4 --> N5["BigQuery 적재<br/>이미 있는 article_id 제외"]
        N5 --> N6["BigQuery에서 읽어 청킹<br/>최근 7일, 실행당 최대 2,000건"]
        N6 --> N7["임베딩"]
        N7 --> N8["ChromaDB financial_news 갱신<br/>최근 7일 보관, financial_terms는 그대로"]
        N8 --> SNAP[("GCS 스냅샷 latest.tar.gz<br/>두 컬렉션을 함께 묶음")]
    end

    subgraph ASK["③ 사용자 질문 처리 · Cloud Run 앱 finflow-app"]
        direction TB
        LOCAL[("앱 로컬 ChromaDB<br/>financial_terms · financial_news")]
        Q0["사용자 질문"] --> Q1["Gemini 질문 분석<br/>용어 검색어·뉴스 검색어 생성"]
        Q1 --> Q2["금융용어 키워드·벡터 검색"]
        Q2 --> Q3["Gemini 용어 재정렬"]
        Q3 --> Q4["뉴스 하이브리드 검색<br/>키워드·벡터, 최근 의도 시 최신 가산점"]
        Q4 --> Q5["Gemini 답변 생성"]
        Q5 --> Q6["Streamlit 화면<br/>답변 + 용어 근거 + 뉴스 출처"]
        LOCAL -. 읽기 .-> Q2
        LOCAL -. 읽기 .-> Q4
    end

    T5 -. "서비스 DB 반영·스냅샷 업로드는 수동<br/>자동화·검증 안 됨" .-> SNAP
    SNAP -- "화면 요청 시 새 세대 확인<br/>직전 확인 후 5분이 지났을 때만<br/>검증 후 교체" --> LOCAL
```

| 영역 | 흐름과 코드 |
| --- | --- |
| 앱·검색 | Streamlit → 질문 분석 → 금융용어·뉴스 검색 및 용어 재정렬 → Gemini 답변과 출처 표시. [앱과 실행 환경](finflow/README.md) |
| 뉴스 갱신 | Cloud Scheduler → Cloud Run Job → 네이버 뉴스 수집·검증 → GCS·BigQuery → 청킹·임베딩 → ChromaDB → GCS 스냅샷. [뉴스 파이프라인](finflow/scripts/pipelines/run_news_pipeline.py) |
| 금융용어 색인 | 한국은행 PDF → 추출·파싱·정제 → 청킹(BigQuery 조회 또는 정제 JSON) → 임베딩 → ChromaDB. [금융용어 재현](finflow/scripts/terms/README.md) |

앱과 뉴스 Job은 GCS 스냅샷으로 색인을 공유합니다. 뉴스 Job은 금융용어 컬렉션을 보존하고 뉴스 컬렉션을 갱신합니다. [아키텍처와 기술 결정](docs/architecture.md)

운영 뉴스 갱신은 Cloud Scheduler → Cloud Run Job 경로 하나입니다. Airflow DAG([finflow/dags/](finflow/dags/naver_news_pipeline_dag.py))는 부트캠프에서 오케스트레이션을 익히려고 만든 별도 실행 경로입니다. 수집 → 검증 → GCS → BigQuery까지만 실행하고 ChromaDB와 스냅샷은 갱신하지 않습니다. Cloud Run 이미지 빌드에서도 제외됩니다.

## 검증

- **오프라인 회귀 테스트** — 최신 `main`에 병합하기 전 PR #6에서 앱·뉴스·스냅샷과 금융용어 파이프라인 테스트 198건 통과. [PR #6](https://github.com/gawounnx/finflow/pull/6)
- **금융용어 재현** — PR #6에서 원본 PDF로 용어 770건과 ChromaDB 청크 1,121건을 재현했습니다. BigQuery 적재는 dry-run으로 확인했습니다. [재현 결과와 미검증 범위](finflow/scripts/terms/README.md#4-검증-방법과-결과)
- **응답 평가** — 앱과 같은 RAG 함수로 실행하는 CLI와 18문항 세트가 있습니다. 최종 PR 브랜치에서는 실제 Gemini로 3문항을 실행해 답변과 검색 근거를 대조했습니다. 자동 기준은 기대 검색 근거와 답변 표현의 충족 여부를 측정합니다. [평가 실행과 재현](finflow/scripts/rag/README.md), [검증 결과](https://github.com/gawounnx/finflow/pull/13)
- **운영 확인** — 2026년 11월 26일 운영 앱 질문 1건의 답변과 출처를 확인했습니다. [운영 확인 기록](docs/evaluation.md)

사용자 수요와 이해도는 아직 측정하지 않았습니다.

## 개인 기여

금융용어 PDF 파싱·정제와 색인 생성, 금융용어·뉴스 검색과 출처 표시, 뉴스 수집·증분 갱신, Streamlit 화면, 스냅샷 복구와 Cloud Run 배포를 구현했습니다. 재현 스크립트, 회귀 테스트, 평가 기록으로 확인할 수 있는 작업 범위를 남겼습니다. [개인 기여와 출처](docs/contribution-and-roadmap.md), [개발 이력](docs/development-history.md)

## 실행

Python 3.12와 GCS 스냅샷 읽기 권한을 준비합니다. `.env`에는 프로젝트에서 사용하는 Gemini 설정을 입력합니다.

```bash
cd finflow
python -m pip install -r requirements-dev.txt
cp .env.example .env
python scripts/vectorstores/download_chroma_snapshot.py
streamlit run app_ui.py
```

2026년 11월 26일 배포를 확인한 [공개 앱](https://finflow-app-742422896041.asia-northeast3.run.app)과 화면 검증을 기록한 [PR #11](https://github.com/gawounnx/finflow/pull/11)을 확인할 수 있습니다. 데이터 준비, 테스트, 컨테이너 실행은 [실행·재현 안내](docs/reproduction.md)를 참고합니다.

## 학습 배경과 참고 자료

BDAI 데이터 엔지니어링 부트캠프에서 배운 수집·적재·검색 흐름을 금융 입문자용 서비스로 확장했습니다. 용어 원본은 한국은행 「2026 경제금융용어 800선」, 기사 수집은 네이버 뉴스 검색 API를 사용합니다. [학습·자료 출처](docs/contribution-and-roadmap.md), [금융용어 입력 준비](finflow/scripts/terms/README.md#1-입력-준비)
