# 아키텍처와 기술 결정

## 실제 확인 범위

앱, 금융용어·뉴스 파이프라인, Airflow DAG와 배포 설정은 [FinFlow 앱 안내](../finflow/README.md)에 정리돼 있습니다. 아래 구조는 코드 기준입니다. 2026-11-26에 앱과 뉴스 Job을 Cloud Run에서 실행한 기록과 검증 범위는 [검증 기록](../README.md#검증)에 있습니다. 2026-12-07 02:07 KST에 운영에 반영한 `5b61568` 배포(앱·뉴스 Job, 배포 기록 기준)의 확인 범위는 [배포 기록](../finflow/docs/deployments/2026-12-07-5b61568/README.md)을 참고합니다. 2026-11-28 `cda098a` 배포의 확인 범위는 [배포와 데이터 수명](#배포와-데이터-수명)에 있습니다.

## 전체 흐름

루트 README 요약도를 단계와 리소스 단위로 펼친 상세도입니다. 단계 순서는 [금융용어 파이프라인](../finflow/scripts/terms/README.md), [뉴스 파이프라인](../finflow/scripts/pipelines/run_news_pipeline.py), [질문 처리](../finflow/src/rag.py) 코드를 따릅니다.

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

- **① 금융용어 색인:** 로컬에서 수동으로 실행합니다. 기본 출력은 서비스 DB(`data/chroma`)와 분리된 `data/terms/chroma`입니다. 서비스 DB 반영과 스냅샷 업로드 절차는 자동화하지 않았고 검증하지도 않았습니다.
- **② 뉴스 갱신:** 운영 경로는 Cloud Scheduler → Cloud Run Job 하나입니다. Job은 기존 스냅샷을 내려받아 `financial_terms`는 그대로 두고 `financial_news`만 갱신한 뒤 스냅샷(`finflow/vectorstore/chroma/latest.tar.gz`)을 다시 올립니다.
- **③ 질문 처리:** 금융용어 검색과 재정렬이 끝난 뒤 뉴스 검색을 실행합니다. 두 검색은 병렬로 실행되지 않습니다. 스냅샷 확인 시점은 [배포와 데이터 수명](#배포와-데이터-수명)을 참고합니다.
- **Airflow DAG(`finflow/dags/`):** 부트캠프에서 오케스트레이션을 익히려고 만든 별도 실행 경로입니다. 수집 → 검증 → GCS → BigQuery까지만 실행하고 ChromaDB와 스냅샷은 갱신하지 않습니다. DAG 자체 스케줄은 매시간(`0 * * * *`)이지만 Airflow를 직접 띄웠을 때만 동작하며, Cloud Run 이미지 빌드에서도 제외됩니다.

## 저장소별 데이터

| 데이터 | 저장 위치 | 사용 |
|---|---|---|
| 금융용어 | BigQuery 용어 테이블(적재 스크립트 기본값은 dry-run), ChromaDB `financial_terms` | 금융용어 검색 |
| 금융 뉴스 | 날짜별 GCS 원본 JSON, BigQuery `financial_news`, ChromaDB `financial_news`(최근 7일) | 뉴스 검색 |
| 벡터 스냅샷 | GCS `latest.tar.gz`(`data/chroma` 전체, 두 컬렉션) | 앱과 뉴스 Job이 공유 |
| 주식 시세 | GCS 원본 / BigQuery `stock_prices` | [실험 코드](../finflow/experiments/stock_pipeline/), 현재 앱에는 미연결 |

초기 코드의 데이터셋은 `data_sample`, 후속 뉴스·배포 기록에는 `finflow`가 등장합니다. 이름만 바꾸어 동일 테이블이 존재한다고 가정하지 않고 실제 데이터셋·리전을 확인해야 합니다.

## 결정과 대안

| 선택 | 해결 문제 | 비용·한계 | 더 단순한 대안 |
|---|---|---|---|
| BigQuery와 ChromaDB 분리 | 숫자 SQL 조회와 문장 의미 검색의 서로 다른 요구 | 두 저장소의 데이터 버전 관리 필요 | 수치가 거의 없으면 JSON/SQLite + ChromaDB |
| GCS 원본 보관 | 수집 결과 추적·재처리 | 저장 비용, 원본과 테이블 연결 관리 | 개인 로컬 파일 보관 |
| 128차원 임베딩 | 작은 벡터로 금융용어 검색 구성 | 다른 모델 대비 우수성 미측정 | 키워드 검색을 기준선으로 비교 |
| Streamlit | 사용자 질문·응답 화면을 빠르게 구현 | 세밀한 UX 제어·서비스 확장에 제약 | 초기에는 CLI |
| Airflow | 수집·검증·업로드·적재 단계 관찰 | 별도 Python 환경·scheduler 운영 부담 | 단일 파이프라인 스크립트 + 스케줄러 |
| Cloud Run 앱·Job | 상시 서버 관리 없이 시연·배치 분리 | cold start, 메모리, 외부 API 비용·권한 관리 | 로컬 시연과 수동 수집 |

## 배포와 데이터 수명

코드 기준 데이터 공급 방식은 두 가지입니다([finflow/README.md 4장](../finflow/README.md)).
- **이미지에 포함:** 빌드 전에 스냅샷을 내려받아 `data/chroma`를 이미지에 넣습니다.
- **런타임 로드:** `FINFLOW_BUCKET` 또는 `CHROMA_SNAPSHOT_OBJECT`를 설정하면 앱이 GCS 스냅샷을 사용합니다. 앱 화면 실행 시 최신 스냅샷을 확인합니다. 첫 확인은 즉시 수행하고, 이후에는 직전 확인으로부터 5분이 지난 경우에만 다시 확인합니다. 백그라운드에서 주기적으로 확인하는 방식은 아닙니다. 새 세대가 있으면 임시 폴더에 내려받아 검증한 뒤 적용합니다.

과거 빌드 실패 원인이었던 `COPY data/chroma`는 `data/chroma/.gitkeep`과 `.dockerignore` 수정으로 보완했습니다. 2026-11-28 `cda098a` 배포에서 확인한 범위는 다음과 같습니다. [배포 기록](../finflow/docs/deployments/2026-11-28-cda098a/README.md)

- **빌드:** 깨끗한 체크아웃에서 `finflow/cloudbuild.app.yaml`로 앱 이미지를 빌드했고, Cloud Build가 성공했습니다.
- **데이터 공급:** 위 두 방식 중 런타임 로드만 썼습니다. 이미지에는 빈 ChromaDB 디렉터리만 들어 있고, 앱이 기존 GCS 스냅샷을 내려받습니다. 배포하는 동안 스냅샷 세대가 바뀌지 않아, 새 세대로 교체되는 동작은 이 배포에서 관찰하지 않았습니다.
- **Cloud Run 동작:** 트래픽 0%인 태그 URL에서 화면과 질문 2건의 답변·근거를 확인한 뒤 트래픽을 전환했습니다. 전환 후 운영 URL에서는 화면과 health 응답만 확인했고 질문은 제출하지 않았습니다.
- **비밀 값:** Gemini 키는 Secret Manager 참조(`GEMINI_API_KEY`)로 주입하며, 배포 전후 설정이 같았습니다.
- **확인하지 않은 것:** 롤백 명령, 이미지에 스냅샷을 넣는 방식, 금융용어 색인을 운영 스냅샷에 수동으로 반영하는 절차는 확인하지 않았습니다. 이 배포에서는 운영 색인 재생성과 BigQuery 적재를 실행하지 않았습니다.

Cloud Run의 로컬 변경은 영구 저장으로 간주하지 않습니다.

## 남은 설계 판단

- 현재 앱은 질문마다 금융용어와 뉴스를 모두 검색하고, 주가는 조회하지 않음. 질문 유형별 라우팅이 필요한지 결정
- 뉴스 검색 결과는 프롬프트와 화면 출처에 함께 쓰임. 답변에서 용어 근거와 뉴스 근거를 구분해 보여 주는지 확인
- 근거가 부족하면 답변을 보류하는 조건 정의
- 벡터 데이터·모델·청킹 설정의 버전과 생성 일자 함께 기록
- 뉴스 수집·적재 경로 정리: Airflow DAG(`finflow/dags/`)와 Cloud Run Job 파이프라인(`finflow/scripts/pipelines/run_news_pipeline.py`)이 모두 수집 → GCS → BigQuery를 실행함. 운영은 Cloud Run Job이 맡고 있으므로 DAG를 학습용으로 남길지, 같은 스크립트를 부르는 오케스트레이션으로 바꿀지, 없앨지 결정
- FastAPI는 필요성이 확인되기 전까지 필수 구성으로 추가하지 않음
