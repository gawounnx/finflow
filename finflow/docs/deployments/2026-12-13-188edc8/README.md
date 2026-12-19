# FinFlow Cloud Run 배포 기록: 188edc8 (자유 질문 답변 지연 단축 · 앱 + 뉴스 Job)

`main`의 `188edc8`(PR #124: 답변 생성 사고 수준 LOW, 단일 용어 정의형 질문의 재정렬 생략)을 앱 서비스 `finflow-app`과 정기 뉴스 Job `finflow-news-job`에 반영했다. 2026년 12월 13일 16시 16분 KST부터 다음이 적용됐다.
- 앱: 새 리비전 `finflow-app-188edc8`이 일반 트래픽 100%를 받는다.
- 뉴스 Job: 정기 스케줄 Job `finflow-news-job`(매일 08·12·18시 KST)이 같은 커밋의 새 이미지로 실행된다.

배포 순서는 다음과 같다. 기존 앱이 검증이 끝날 때까지 트래픽을 받고, 새 번들이 올라간 뒤 예시 질문이 실시간 생성으로 돌아가는 구간을 줄이도록 정했다.
1. 같은 커밋으로 앱·Job 이미지 빌드
2. 앱을 트래픽 0% 태그 `rc-188edc8`로 먼저 배포
3. 임시 Job `finflow-news-job-rc` 1회 실행 → 번들 검증
4. 태그 앱 검증
5. 정기 Job 이미지 교체 → 트래픽 전환
6. 임시 Job 삭제

## 요약

| 항목 | 기록 |
| --- | --- |
| 배포 커밋 | `188edc8` (`main`, PR #124 병합) |
| 빌드 | 격리 worktree에서 기존 `cloudbuild.news-job.yaml`, `cloudbuild.app.yaml`로 빌드 후 worktree 삭제. Cloud Build Job `cdbf5b3d-5840-4963-af4f-916c79e07fd1`, 앱 `27bf963d-2949-4f71-945c-efec71182deb` 모두 성공 |
| 앱 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/app@sha256:63518504eed30b3ecfe5af0edf1502862f0cf5d3c68758a980faa7b92f44f2f5` |
| 뉴스 Job 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:2a272e75e6326654e9c0d54800fd31e0daf9bfccee16d9f909e11caf546c5863` |
| 설정 변경 | 없음. 앱은 이미지만 교체했다. 서비스 계정, CPU 2·메모리 2 GiB, 동시성 160, 타임아웃 300초, 기존 env·시크릿은 `f64db30`과 같다. Job도 이미지만 교체했다. 서비스 계정, CPU 1·메모리 1 GiB, 타임아웃 1800초, 시크릿, `finflow-news-daily` 스케줄은 유지했다 |

## 롤백 정보

- 앱 롤백 대상: `finflow-app-f64db30` (트래픽 0%, 태그 `rc-f64db30` 보존)
- 뉴스 Job 직전 이미지: `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:7295213e9eba2a771442ea1e6863dc9210d34532cffba6d1977efb980f05c88f`
- 배포 전 스냅샷 사본: `gs://dbai-2026-project/finflow/vectorstore/chroma/backups/latest-1797130969058204-before-188edc8.tar.gz` (원본 세대 `1797130969058204`, `16,103,755 bytes`). 2026-12-19 `2fb8835` 배포 후 삭제했다

```bash
# 운영 앱을 f64db30으로 즉시 복귀
gcloud run services update-traffic finflow-app \
  --to-revisions finflow-app-f64db30=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# 뉴스 Job을 직전 이미지로 복귀
gcloud run jobs update finflow-news-job \
  --image asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:7295213e9eba2a771442ea1e6863dc9210d34532cffba6d1977efb980f05c88f \
  --project melodic-furnace-501500-g4 --region asia-northeast3
```

- 앱을 되돌리면 예시 답변 번들의 `pipeline_version`이 맞지 않아, 다음 Job 실행 전까지 예시 질문이 실시간 생성으로 답한다. 스냅샷도 되돌리려면 위 사본을 `latest.tar.gz`로 복사한다.
- BigQuery `financial_news`는 `article_id` 중복 제외 후 `WRITE_APPEND`로 새 기사만 넣는다. 임시 Job 실행은 정기 실행 1회와 같은 효과이고 기존 행은 바꾸지 않는다(실행 전 315,377행).

## 실행 전 확인

- 실행 시각 16:10 KST: 정기 Job 실행 중인 작업 없음(마지막 `finflow-news-job-vnr9h`, 12:00 KST 성공), 다음 정기 실행 18:00 KST
- `latest.tar.gz` 세대가 백업한 `1797130969058204`와 같음을 확인했다

## 임시 Job 실행 및 번들 검증 결과

운영 Job과 같은 설정(서비스 계정, 리소스, env, 시크릿)에 새 이미지만 넣은 `finflow-news-job-rc`를 1회 실행(`finflow-news-job-rc-vxw5l`)하고 삭제했다.

| 항목 | 결과 |
| --- | --- |
| 실행 결과 / 소요 시간 | 성공 (`exit(0)`) · `07:10:54Z → 07:12:42Z` (1m 48s) |
| 뉴스 반영 | 새 청크 80/80건 ChromaDB 저장 |
| `precompute_suggestions --bundle` | 예시 답변 **6/6개 저장** |
| Cloud Logging `WARNING` / `ERROR` | **0건** |
| 업로드 스냅샷 | 세대 `1797145956000118` · `17,104,360 bytes` · `financial_terms` 1,121건 · `financial_news` 2,167건 |
| `bundle:<hash>` 교차 검증 | 번들 JSON과 스냅샷 `chroma.sqlite3`의 `chroma_content_digest()` 일치 (`bundle:3a197ceaf8b774ebafb4fd21d58476c271af8cd995661045b51d8abe3941fab6`) |
| `pipeline_version` 교차 검증 | 번들 값과 `188edc8` 앱 코드 계산값 일치 (`4f12fa9aefd859e3ada2f7430c5fa229d85ef29bcbf8e101c7a24a70d12e86c4`) |
| `lookup_answer()` 검증 | 6/6 적중. 답변 467~1,423자 · 뉴스 5건씩. 정의형 예시 2개는 근거 용어가 각각 `기준금리`, `소비자물가지수(CPI)` 하나뿐이다(재정렬 생략 동작) |

## 0% 태그(`rc-188edc8`) 검증

- **측정 조건**: Playwright Chromium, 모바일 뷰포트 `390×844` (`dpr=2`, touch). 자동화 세션이자 내부 기기로 표시했다. 문항마다 새 브라우저 컨텍스트를 썼고, Cloud Logging `[질문 처리 시간]`과 1:1로 대응했다.
- 배포 직후: `/`, `/_stcore/health` HTTP 200, 리비전 `WARNING` 이상 로그 0건

| `question_id` | 예시 질문 | 서버 `latency_ms` | 브라우저(클릭→캡션) | `answer_source` |
| --- | --- | ---: | ---: | --- |
| `base-rate-definition` | 기준금리가 뭐야? | 57.1 ms | 0.18초 | `precomputed` |
| `cpi-definition` | 소비자물가지수(CPI)는 무엇을 측정하나요? | 33.9 ms | 0.30초 | `precomputed` |
| `kospi-weekly-cause` | 이번 주 코스피 변동 원인 | 36.2 ms | 0.32초 | `precomputed` |
| `chip-stock-movement-cause` | 최근 반도체 주가가 움직인 이유 | 29.7 ms | 0.35초 | `precomputed` |
| `usd-krw-movement-cause` | 최근 원·달러 환율이 움직인 이유 | 39.0 ms | 0.24초 | `precomputed` |
| `fixed-variable-loan-rates` | 대출의 고정금리와 변동금리는 이자 부담이 어떻게 달라지나요? | 36.3 ms | 0.33초 | `precomputed` |

6/6 모두 `미리 만든 답변입니다.` 캡션이 표시됐고, 브라우저 콘솔 오류는 0건이었다.

### 직접 입력 `realtime` 경로 (1건)

- 질문: `최근 환율 상승이 물가에 미치는 영향` (2026-12-11 배포 기록과 같은 질문)
- 결과: `answer_source="realtime"`, 미리 만든 답변 캡션 미표시, 콘솔 오류 0건
- 서버 `timings_ms`: 분석 `3,764.9` / 재정렬 `2,129.5` / 생성 `6,248.2` / **첫 답변 조각 `11,180.6`** / **총 `15,525.5`** ms. 브라우저 기준 완료 15.53초
- 참고: 2026-12-11 배포 기록의 같은 질문은 총 `28,431.0` ms(생성 `17,899.9` ms)였다. 다만 둘 다 1회 측정이고, 그날그날의 뉴스와 스냅샷이 다르다.

## 전환 후 확인

- 일반 트래픽 100%: `finflow-app-188edc8` (16:16:49 KST 전환, `finflow-app-f64db30` 0% 보존)
- 운영 URL `/` 및 `/_stcore/health`: 모두 HTTP `200`
- Cloud Logging (`finflow-app`, `severity>=ERROR`, 전환 후): **0건**
- 정기 `finflow-news-job`: 새 이미지 반영, `finflow-news-daily`(`0 8,12,18 * * *`, `Asia/Seoul`, `ENABLED`) 유지
- 임시 Job `finflow-news-job-rc` 삭제

## 첫 정기 실행 확인 (2026-12-13 18:00 KST)

새 이미지로 도는 정기 스케줄의 첫 실행을 확인했다.

| 항목 | 결과 |
| --- | --- |
| 실행 ID | `finflow-news-job-ckkxq` |
| 실행 이미지 | `news-job@sha256:2a272e75e6326654e9c0d54800fd31e0daf9bfccee16d9f909e11caf546c5863` (`188edc8`) |
| 실행 결과 / 시각 | 성공 (`exit(0)`) · `09:00:08Z → 09:01:58Z` (18:00:08 → 18:01:58 KST, 1m 50s) |
| 뉴스 반영 | 새 청크 73/73건 ChromaDB 저장 |
| 예시 답변 번들 | **6/6개 저장** |
| Cloud Logging `WARNING` / `ERROR` | **0건** |
| 업로드 스냅샷 | 세대 `1797152512401184` · `18,948,372 bytes` · `financial_terms` 1,121건 · `financial_news` 2,163건 |
| 번들 교차 검증 | `chroma_content_digest()` 일치 (`bundle:3d0a6768a635c587f0375de625e685152413600d4c53792252c8b5b34bd702ee`), `pipeline_version`이 `188edc8` 앱 코드와 일치 (`4f12fa9aefd8…`), `lookup_answer()` 6/6 적중 |
| 운영 URL 확인 | 예시 6개 모두 `precomputed` (서버 34.8~69.0 ms, 브라우저 클릭→캡션 0.18~0.35초), 콘솔 오류 0건 |
| 앱 `ERROR` 로그 (전환 후 ~ 18:0x KST) | **0건** |

## 영향 구간

새 스냅샷 업로드(16:12 KST)부터 트래픽 전환(16:16:49 KST)까지 약 4.5분 동안, 기존 앱 `f64db30`은 `pipeline_version` 불일치로 예시 질문을 실시간 생성으로 답했다.

## 미검증 사항

- 태그·운영 검증은 문항당 1회 측정이다(반복 분포 없음).
- 롤백 명령은 실행해 보지 않았다.
