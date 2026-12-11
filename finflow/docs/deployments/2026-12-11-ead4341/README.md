# FinFlow Cloud Run 배포 기록: ead4341 (예시 질문 답변 사전 생성 · 앱 + 뉴스 Job)

`feat/precompute-suggestion-answers`의 `ead4341`(#91: 예시 질문 답변 스냅샷 번들링 사전 생성, `pipeline_version` 무효화, Gemini 504 지수 백오프 재시도)을 앱 서비스 `finflow-app`과 정기 뉴스 Job `finflow-news-job`에 반영했다. 2026년 12월 11일 19시 17분 KST부터 다음이 적용됐다.
- 앱: 새 리비전 `finflow-app-ead4341`이 일반 트래픽 100%를 받는다.
- 뉴스 Job: 정기 스케줄 Job `finflow-news-job`(매일 08·12·18시 KST)이 새 이미지와 `GEMINI_API_KEY` Secret 참조로 실행된다.

배포 순서는 변경 범위 격리와 동일 조건 속도 비교를 위해 2단계로 나눴다.
1. `main`(`46e55be`, PR #116 `#86`)을 먼저 `finflow-app-46e55be`로 단독 배포·검증하고 예시 6개 **Before** 기준선(평균 24.79초)을 확보했다.
2. `ead4341` 뉴스 Job을 임시 Job(`finflow-news-job-rc`)으로 단건 실행해 번들 스냅샷(`chroma/suggestion_answers.json`)을 생성·교차 검증한 뒤, 앱 `rc-ead4341`(트래픽 0%)에서 예시 6개 **After** 속도와 직접 입력 `realtime` 경로를 확인하고 운영 전환했다.

## 요약

| 항목 | 기록 |
| --- | --- |
| 배포 커밋 | `ead4341` (`feat/precompute-suggestion-answers`, #91) |
| 선행 기준선 리비전 | `finflow-app-46e55be` (`main` `46e55be`, Cloud Build `9b95ac8f-df1a-4c9b-a759-fab9c1fcb820`, `app@sha256:4ce795a66edea89f70444a63beaf99672ffe4791d8f71ae71229fe551364e141`). 트래픽 0%로 보존 |
| 빌드 | 격리 worktree(`/tmp/finflow-job-ead4341`, `/tmp/finflow-app-ead4341`)에서 기존 `cloudbuild.news-job.yaml`, `cloudbuild.app.yaml`로 빌드 후 worktree 삭제. Cloud Build Job `8af87abf-1f20-4232-b1d8-2c7945a6177e`(2m 40s), 앱 `75badaf1-1a11-4247-8b23-73b590909fb2`(2m 32s) 모두 성공 |
| 앱 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/app@sha256:367ca69126e3dcb7ae836999d4cc9cc463f0dbfde33be28a780d50fe1dccf492` |
| 뉴스 Job 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:ca4b396fdc4d9a3a126307ee6a4bccc5a58ccba36acfb3091e22b97d54d8cc2f` |
| IAM · Secret 변경 | `finflow-gemini-api-key` 단일 시크릿에만 `finflow-news-job@melodic-furnace-501500-g4.iam.gserviceaccount.com`에 `roles/secretmanager.secretAccessor` 부여(승인 후 적용). `finflow-news-job`에 `GEMINI_API_KEY=finflow-gemini-api-key:latest` 연결 |
| 앱·Job 기존 설정 | 앱 설정(서비스 계정, CPU 2·메모리 2 GiB, 동시성 160, 타임아웃 300초, 기존 env·시크릿)과 Job 기존 설정(서비스 계정, CPU 1·메모리 1 GiB, 타임아웃 1800초, Naver 시크릿, `finflow-news-daily` 매일 08·12·18시 KST `ENABLED`) 유지 |

## 롤백 정보

- 앱 롤백 대상: `finflow-app-46e55be` (트래픽 0% 보존)
- 뉴스 Job 직전 이미지: `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:86f7bae8ea1326f8038ab822f5b7e928d23f5179448473c14f7a86311d661ecd`

```bash
# 운영 앱을 46e55be로 즉시 복귀
gcloud run services update-traffic finflow-app \
  --to-revisions finflow-app-46e55be=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# 뉴스 Job을 직전 이미지로 복귀
gcloud run jobs update finflow-news-job \
  --image asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:86f7bae8ea1326f8038ab822f5b7e928d23f5179448473c14f7a86311d661ecd \
  --project melodic-furnace-501500-g4 --region asia-northeast3
```

## 스냅샷 번들링 및 Job 단건 검증 결과

운영 `finflow-news-job`을 바꾸기 전에 동일 설정 + `GEMINI_API_KEY`만 추가한 임시 Job `finflow-news-job-rc`를 1회 수동 실행(`finflow-news-job-rc-dwjjl`)하고 삭제했다.

| 항목 | 결과 |
| --- | --- |
| 실행 결과 / 소요 시간 | 성공 (`exit(0)`) · 전체 4m 15s (컨테이너 실행 3m 36s) |
| 오프라인 임베딩 로드 | `kekeappa/kor-static-embedding-128` (`HF_HUB_OFFLINE=1`) 정상 로드, 새 청크 77건 임베딩 1.54초 |
| `precompute_suggestions --bundle` | 3m 02.8s (`09:48:33Z → 09:51:36Z`), 예시 답변 **6/6개 저장**, Gemini 504 재시도 **0건** |
| Cloud Logging `WARNING` / `ERROR` | **0건** |
| 업로드 스냅샷 | 세대 `1796982701542565` · 크기 `13,421,425 bytes` (`12.8 MiB`) · `financial_terms` 1,121건 · `financial_news` 2,065건 (`suggestion_answers.json` `58,074 bytes`, 전체의 0.43%) |
| `bundle:<hash>` 교차 검증 | 번들 JSON과 압축 해제한 `chroma.sqlite3`의 `chroma_content_digest()` **100% 일치** (`bundle:134c9e3b73cc31ead0d28af96fcb7f576fccee961f1872223eaaa40508ccb292`) |
| `pipeline_version` 교차 검증 | Job 컨테이너 생성값과 `ead4341` 앱 코드 계산값 **100% 일치** (`f2569639edcfb49a3ec72ca7fbbe4dd173db129958501592be4d60847dc45e36`) |
| `lookup_answer()` 검증 | 6/6 모두 `lookup_hit=True`, 답변 544~1,552자 · 용어 1~3건 · 뉴스 5건 · 기준 시각 `2026-12-11T09:51:36Z` (`18:51 KST`) |
| 기존 운영 앱 호환성 | 번들 스냅샷 업로드 직후 `finflow-app-46e55be` `/`, `/_stcore/health` HTTP 200 및 `ERROR` 0건 확인 |

## Before (`finflow-app-46e55be`) vs After (`finflow-app-ead4341`) 속도 실측 비교

- **측정 조건**: 모바일 뷰포트 `390×844` (Chrome DevTools, `dpr=2`, touch) · 동일 서비스 `finflow-app` (`asia-northeast3`) · 각 문항 전 사이드바 `"새 질문"` 리셋 · Cloud Logging `[질문 처리 시간]` 1:1 매칭
- **Before**: `finflow-app-46e55be` (`rc-46e55be`), 스냅샷 세대 `1796979654484444` (`2026.12.11 18:00 KST`), 콜드 첫 화면 `first_render_ms=6,069.5ms`
- **After**: `finflow-app-ead4341` (`rc-ead4341`), 스냅샷 세대 `1796982701542565` (`2026.12.11 18:51 KST`), 콜드 첫 화면 `first_render_ms=5,708.1ms` (`snapshot_sync_ms=1,572.2ms`)
- **기준 시각 표시**: After 6/6 문항 모두 답변 카드 상단에 `2026.12.11 18:51 뉴스 기준으로 미리 만든 답변입니다.` 정상 표시

| # | `question_id` | 예시 질문 | Before 서버 `total` | After 서버 `latency_ms` | After 브라우저(클릭→렌더) | After `answer_source` | 서버 기준 단축률 |
|---:|---|---|---:|---:|---:|---|---:|
| 0 | `base-rate-definition` | 기준금리가 뭐야? | 19,614.5 ms | **37.3 ms** | **0.62초** (618 ms) | `precomputed` | -99.8% |
| 1 | `cpi-definition` | 소비자물가지수(CPI)는 무엇을 측정하나요? | 19,515.9 ms | **28.0 ms** | **0.66초** (661 ms) | `precomputed` | -99.9% |
| 2 | `kospi-weekly-cause` | 이번 주 코스피 변동 원인 | 26,987.6 ms | **30.7 ms** | **0.67초** (665 ms) | `precomputed` | -99.9% |
| 3 | `chip-stock-movement-cause` | 최근 반도체 주가가 움직인 이유 | 25,852.8 ms | **130.9 ms** *(5분 GCS 메타 갱신 시점)* | **0.52초** (516 ms) | `precomputed` | -99.5% |
| 4 | `usd-krw-movement-cause` | 최근 원·달러 환율이 움직인 이유 | 28,260.6 ms | **24.0 ms** | **0.60초** (598 ms) | `precomputed` | -99.9% |
| 5 | `fixed-variable-loan-rates` | 대출의 고정금리와 변동금리는 이자 부담이 어떻게 달라지나요? | 28,537.5 ms | **28.8 ms** | **0.61초** (608 ms) | `precomputed` | -99.9% |
| **평균** | **예시 6개 전체** | — | **24,794.8 ms (24.79초)** | **46.6 ms (중앙값 29.8 ms)** | **0.61초 (611 ms)** | **`precomputed` 6/6** | **-99.8%** |

### 직접 입력 `realtime` 경로 검증 (1건)
- 질문: `최근 환율 상승이 물가에 미치는 영향` (입력창 직접 제출)
- 결과: `answer_source="realtime"`, 서버 `latency_ms` **28,440.9 ms** (`timings_ms.total` **28,431.0 ms** — 분석 `3,866.2` / 용어 `2,328.1` / 재정렬 `3,626.0` / 뉴스 `452.9` / 생성 `17,899.9`), 브라우저 **28.43초**
- `"미리 만든 답변입니다."` 캡션 미표시 확인, 금융용어 3건 · 뉴스 5건 정상 렌더링, 브라우저 콘솔·Cloud Logging 에러 0건

## 전환 후 확인

- 일반 트래픽 100%: `finflow-app-ead4341` (`finflow-app-46e55be` 0% 보존)
- 운영 URL `/` 및 `/_stcore/health`: 모두 HTTP `200`
- Cloud Logging (`finflow-app-ead4341`, `severity>=ERROR`): **0건**
- 정기 `finflow-news-job`: 이미지·`GEMINI_API_KEY` 반영 및 `finflow-news-daily`(`0 8,12,18 * * *`, `Asia/Seoul`, `ENABLED`) 유지 확인

## 미검증 사항

- Before·After 각 6개 문항은 리비전당 1회씩 실측한 값이다(반복 분포 없음).
- 정기 스케줄(`finflow-news-daily`)의 다음 정기 실행(2026-12-12 08:00 KST)은 아직 확인하지 않았다(동일 이미지·설정의 수동 실행 `finflow-news-job-rc-dwjjl`로 선검증).
- 롤백 명령은 실행해 보지 않았다.
