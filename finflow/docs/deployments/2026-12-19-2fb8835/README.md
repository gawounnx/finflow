# FinFlow Cloud Run 배포 기록: 2fb8835 (종목 질문의 검색 범위와 근거 표시 · 앱 + 뉴스 Job)

`main`의 `2fb8835`를 앱 서비스 `finflow-app`과 정기 뉴스 Job `finflow-news-job`에 반영했다. 이 커밋에는 #126의 두 PR이 모두 들어 있다.
- PR #127 (`0378734`): 원인 근거와 최근 관련 동향을 후보 ID로 나눠 보여 주고, 뉴스 보관 기간보다 긴 기간을 물으면 고지를 붙이며, 보유·매도 질문에는 확인 항목을 준다. 머지 후 단독 배포하지 않았다.
- PR #128 (`2fb8835`): 질문 원문에 실제로 나온 종목명만 인정하고, 그 종목을 언급한 기사만 후보로 쓴다. 질문 방향(상승·하락·방향 없음)과 반대 방향 기사를 원인 근거에서 빼는 규칙을 더했다.

2026년 12월 19일 18시 30분 KST부터 다음이 적용됐다.
- 앱: 새 리비전 `finflow-app-2fb8835`이 일반 트래픽 100%를 받는다.
- 뉴스 Job: 정기 스케줄 Job `finflow-news-job`(매일 08·12·18시 KST)이 같은 커밋의 새 이미지로 실행된다.

프롬프트가 바뀌어 `pipeline_version`이 달라지므로 앱과 Job을 같은 커밋으로 함께 배포했다. 순서는 [188edc8 배포](../2026-12-13-188edc8/README.md)와 같다.
1. 같은 커밋으로 앱·Job 이미지 빌드
2. 앱을 트래픽 0% 태그 `rc-2fb8835`로 먼저 배포
3. 임시 Job `finflow-news-job-rc` 1회 실행 → 번들 검증
4. 태그 앱 검증
5. 정기 Job 이미지 교체 → 트래픽 전환
6. 임시 Job 삭제

## 요약

| 항목 | 기록 |
| --- | --- |
| 배포 커밋 | `2fb8835` (`main`, PR #128 병합, 2026-12-19 18:19 KST). 같은 커밋의 GitHub Actions `tests` 통과 ([실행](https://github.com/gawounnx/finflow/actions/runs/50470023878)) |
| 검색·답변 품질 검증 | 배포 전 PR #128에서 실행. Holdout MRR@3 1.000 유지, E2E 근거 없는 단정 1/21, 은행주 근거 부족 고지 3/3. [평가 리포트](../../../scripts/rag/evaluation_results/2026-12-13-stock-entity-search/report.md) |
| 빌드 | 격리 worktree에서 기존 `cloudbuild.news-job.yaml`, `cloudbuild.app.yaml`로 빌드 후 worktree 삭제. Cloud Build Job `a877f456-592e-4209-a0ad-8dc9c1f1523b`, 앱 `8f769116-d48d-42a9-9eb5-0196db910da9` 모두 성공 |
| 앱 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/app@sha256:0f5a4d1faaf90f9f3e268d00ded810c53b77b799f291612e4a000116cc05ab53` |
| 뉴스 Job 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:5a055fcd6a0ec13ed920e69a1f9a79564db182f5c78151dd4d696a38227a2f09` |
| 설정 변경 | 없음. 앱 리비전의 서비스 계정, 동시성, 타임아웃, 리소스, env는 `188edc8` 리비전과 diff가 없다. Job도 이미지만 교체했고 `finflow-news-daily` 스케줄은 유지했다 |

## 롤백 정보

- 앱 롤백 대상: `finflow-app-188edc8` (트래픽 0%, 태그 `rc-188edc8` 보존)
- 뉴스 Job 직전 이미지: `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:2a272e75e6326654e9c0d54800fd31e0daf9bfccee16d9f909e11caf546c5863`
- 배포 전 스냅샷 사본: `gs://dbai-2026-project/finflow/vectorstore/chroma/backups/latest-1797670936462084-before-2fb8835.tar.gz` (원본 세대 `1797670936462084`, `17,151,412 bytes`)

```bash
# 운영 앱을 188edc8로 즉시 복귀
gcloud run services update-traffic finflow-app \
  --to-revisions finflow-app-188edc8=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# 뉴스 Job을 직전 이미지로 복귀
gcloud run jobs update finflow-news-job \
  --image asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:2a272e75e6326654e9c0d54800fd31e0daf9bfccee16d9f909e11caf546c5863 \
  --project melodic-furnace-501500-g4 --region asia-northeast3
```

- 앱을 되돌리면 예시 답변 번들의 `pipeline_version`이 맞지 않아, 다음 Job 실행 전까지 예시 질문이 실시간 생성으로 답한다. 스냅샷도 되돌리려면 위 사본을 `latest.tar.gz`로 복사한다.
- BigQuery `financial_news`는 `article_id` 중복 제외 후 `WRITE_APPEND`로 새 기사만 넣는다. 임시 Job 실행은 정기 실행 1회와 같은 효과이고 기존 행은 바꾸지 않는다(실행 전 317,901행, 후 317,947행).
- 188edc8 배포 때 만든 스냅샷 사본(`latest-1797130969058204-before-188edc8.tar.gz`)은 이번 배포 후 삭제했다. GCS의 스냅샷 백업은 위 사본 하나만 남아 있다.

## 실행 전 확인

- 18:19 KST: 정기 Job 실행 중인 작업 없음(마지막 `finflow-news-job-bwj6k`, 18:00 KST 성공), 다음 정기 실행 12월 20일 08:00 KST
- 백업 직전 `latest.tar.gz` 세대가 `1797670936462084`임을 확인하고 그 세대를 지정해 복사했다

## 임시 Job 실행 및 번들 검증 결과

`finflow-news-job`을 export해 이름과 이미지만 바꾼 `finflow-news-job-rc`를 만들었다(실행 템플릿 diff는 이미지 한 줄). 1회 실행(`finflow-news-job-rc-8vpvv`)한 뒤 삭제했다.

| 항목 | 결과 |
| --- | --- |
| 실행 결과 / 소요 시간 | 성공 (`exit(0)`) · `09:24:50Z → 09:26:39Z` (1m 49s) |
| 뉴스 반영 | 새 청크 19/19건 ChromaDB 저장 (반영 후 뉴스 청크 1,844건) |
| `precompute_suggestions --bundle` | 예시 답변 **6/6개 저장** |
| Cloud Logging `WARNING` / `ERROR` | **0건** |
| 업로드 스냅샷 | 세대 `1797672393339090` · `18,697,678 bytes` · `financial_terms` 1,121건 · `financial_news` 1,844건 |
| `bundle:<hash>` 교차 검증 | 번들 JSON과 스냅샷 `chroma.sqlite3`의 `chroma_content_digest()` 일치 (`bundle:e23c4346d39beba3f93c45ea219038921b1180afb8a7c239721052ceab338514`) |
| `pipeline_version` 교차 검증 | 번들 값과 `2fb8835` 앱 코드 계산값 일치 (`b11b06941afb63854c839cf145287dbb1340e3271503fac7211abb1518dc2baa`). `188edc8`의 값(`4f12fa9aefd8…`)과 달라, 새 프롬프트로 만든 답변임을 확인했다 |
| `lookup_answer()` 검증 | 6/6 적중. 답변 558~869자 · 뉴스 5건씩 |

## 0% 태그(`rc-2fb8835`) 검증

- **측정 조건**: Playwright Chromium, 모바일 뷰포트 `390×844` (`dpr=2`, touch). 자동화 세션이자 내부 기기로 표시했다. 문항마다 새 브라우저 컨텍스트를 썼고, Cloud Logging `[질문 처리 시간]`과 1:1로 대응했다.
- 배포 직후: `/`, `/_stcore/health` HTTP 200

| `question_id` | 예시 질문 | 서버 `latency_ms` | 브라우저(클릭→캡션) | `answer_source` |
| --- | --- | ---: | ---: | --- |
| `base-rate-definition` | 기준금리가 뭐야? | 66.5 ms | 0.23초 | `precomputed` |
| `cpi-definition` | 소비자물가지수(CPI)는 무엇을 측정하나요? | 40.3 ms | 0.33초 | `precomputed` |
| `kospi-weekly-cause` | 이번 주 코스피 변동 원인 | 53.8 ms | 0.36초 | `precomputed` |
| `chip-stock-movement-cause` | 최근 반도체 주가가 움직인 이유 | 48.9 ms | 0.35초 | `precomputed` |
| `usd-krw-movement-cause` | 최근 원·달러 환율이 움직인 이유 | 45.6 ms | 0.21초 | `precomputed` |
| `fixed-variable-loan-rates` | 대출의 고정금리와 변동금리는 이자 부담이 어떻게 달라지나요? | 47.5 ms | 0.37초 | `precomputed` |

6/6 모두 `미리 만든 답변입니다.` 캡션이 표시됐고, 브라우저 콘솔 오류는 0건이었다.

### 직접 입력 `realtime` 경로 (2건)

| 질문 | `answer_source` | 분석 | 재정렬 | 생성 | 첫 답변 조각 | 총 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 최근 환율 상승이 물가에 미치는 영향 (이전 배포 기록과 같은 질문) | `realtime` | 2,799.6 | 2,007.0 | 4,807.9 | 8,854.2 | **11,122.0** ms |
| 삼성전자 주가가 최근 왜 떨어졌나요? (#126 대상 경로) | `realtime` | 2,589.9 | 2,048.4 | 3,780.9 | 8,015.5 | **9,824.2** ms |

- 두 질문 모두 미리 만든 답변 캡션이 표시되지 않았고, 콘솔 오류는 0건이었다.
- 종목 질문의 답변 화면은 `원인 근거 0건 · 최근 관련 동향 3건`으로 나눠 표시했다. 핵심 요약은 "제공된 뉴스에는 삼성전자 주가가 최근 하락한 것에 대한 직접적인 원인이나 근거가 충분히 나와 있지 않습니다"로 시작했다. 메모리 반도체 가격 하락 우려를 다룬 기사는 원인 근거로 세지 않고 "다만 … 언급되어 있으며"로 덧붙여 소개했다.
- 브라우저 쪽 완료 시간은 대기 조건이 스트리밍 중간에 걸려 신뢰할 수 없어 기록하지 않았다. 위 표는 서버 `timings_ms`이다.
- 태그 리비전의 Cloud Logging `WARNING` 이상: **0건**

## 전환 후 확인

- 일반 트래픽 100%: `finflow-app-2fb8835` (18:30:43 KST 전환, `finflow-app-188edc8` 0% 보존)
- 운영 URL `/` 및 `/_stcore/health`: 모두 HTTP `200`
- 운영 URL 예시 6개: 모두 `precomputed`, 리비전 `finflow-app-2fb8835`. 서버 35.5~53.1 ms, 브라우저 클릭→캡션 0.17~0.35초, 콘솔 오류 0건
- Cloud Logging (`finflow-app`, `severity>=ERROR`, 전환 후 ~ 18:31 KST): **0건**
- 정기 `finflow-news-job`: 새 이미지 반영, `finflow-news-daily`(`0 8,12,18 * * *`, `Asia/Seoul`, `ENABLED`) 유지
- 임시 Job `finflow-news-job-rc` 삭제

## 영향 구간

새 스냅샷 업로드(18:26 KST)부터 트래픽 전환(18:30:43 KST)까지 약 4분 동안, 기존 앱 `188edc8`은 `pipeline_version` 불일치로 예시 질문을 실시간 생성으로 답했다.

## 미검증 사항

- 새 이미지로 도는 첫 정기 실행(12월 20일 08:00 KST)은 이 기록 시점에 아직 오지 않았다.
- 태그·운영 검증은 문항당 1회 측정이다(반복 분포 없음).
- 롤백 명령은 실행해 보지 않았다.
