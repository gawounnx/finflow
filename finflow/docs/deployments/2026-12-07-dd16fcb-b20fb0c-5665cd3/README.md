# FinFlow Cloud Run 배포 기록: dd16fcb, b20fb0c, 5665cd3 (앱) + 뉴스 Job 정기 실행

2026년 12월 7일 KST에 앱 서비스 `finflow-app`을 세 번 배포했다. 세 번 모두 같은 순서를 따랐다.

1. `main`의 merge 커밋을 기존 `cloudbuild.app.yaml`로 빌드한다.
2. 트래픽 0% 태그 리비전으로 띄워 확인한다.
3. 일반 트래픽 100%를 옮긴다.

뉴스 Job은 직전 배포([5b61568](../2026-12-07-5b61568/README.md))에서 새 이미지로 바꿨다. 이 문서에는 그 이미지의 첫 정기 실행(08시 KST) 결과도 함께 적는다.

## 요약

| 배포 | 커밋 (포함된 PR) | 바뀐 것 | 100% 전환 (KST, Cloud Run 감사 로그) |
| --- | --- | --- | --- |
| dd16fcb | `dd16fcb` (#76, #77) | 질문 한 건의 단계별 처리 시간을 로그 한 줄로 남김 (#77은 문서만) | 12-07 02:17:31 |
| b20fb0c | `b20fb0c` (#80) | 임베딩 모델을 이미지에 넣어 첫 질문의 모델 다운로드 제거 | 12-07 02:51:25 |
| 5665cd3 | `5665cd3` (#82, #83) | 방문 이벤트를 로그 한 줄로 남기고 BigQuery 로그 싱크와 SQL 뷰로 집계 (#82는 CI만) | 12-07 04:15:29 |

| 항목 | dd16fcb | b20fb0c | 5665cd3 |
| --- | --- | --- | --- |
| Cloud Build | `3136bbea-e036-4b1d-89b4-36d11bf43b74` | `9c927671-9889-480b-89e2-c2a07895a80c` | `f153ac63-4cfc-497c-9aa7-71057bfc8ab7` (asia-northeast3) |
| 이미지 (`…/finflow/app@`) | `sha256:da946e87d306b8507182831ab4e1c0f01fa4ecfd3d5b30533f8ce04fb25be0d4` | `sha256:c71b3490d515aacca59fa2fbccb39e480e5c07ea6c9c0132159f48bf8b80b6ba` | `sha256:1afa096224ee249c65a07725d49b9c2ebd985c9e8db655089082df4b2a7ab771` |
| 리비전 | `finflow-app-dd16fcb` | `finflow-app-b20fb0c` | `finflow-app-5665cd3` |
| 직전 리비전 (트래픽 0%로 남김) | `finflow-app-5b61568` | `finflow-app-dd16fcb` | `finflow-app-b20fb0c` |
| 설정 | 설정 지문 `bc0ae8f0a44065bd` 그대로(이미지만 바뀜) | 설정 지문 그대로(이미지만 바뀜) | 이미지만 바뀜 |

이미지 주소 앞부분은 `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/app`이다. 프로젝트는 `melodic-furnace-501500-g4`, 리전은 `asia-northeast3`이다.

## 롤백 정보

리비전은 모두 남아 있다. 직전 리비전으로 트래픽만 옮기면 된다. 롤백 명령은 실행해 보지 않았다.

```bash
# 5665cd3 → b20fb0c (방문 이벤트 로그 이전)
gcloud run services update-traffic finflow-app --to-revisions finflow-app-b20fb0c=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# b20fb0c → dd16fcb (모델을 이미지에 넣기 전)
gcloud run services update-traffic finflow-app --to-revisions finflow-app-dd16fcb=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3
```

5665cd3을 되돌리면 앱은 방문 이벤트를 새 형식 로그로 남기지 않는다. 그동안의 이벤트는 수집 서버 전송 실패 로그로만 남는다. BigQuery의 로그 싱크와 뷰는 그대로 두어도 된다. 다시 배포한 뒤 그 기간의 이벤트를 `backfill_events`로 옮기면 된다([방문 분석 문서](../../../analytics/README.md)).

## dd16fcb (#76 질문 처리 시간 로그)

- 태그 URL에서 콜드 첫 화면을 쟀다. 브라우저 기준 11.91초, 서버 로그 `first_render_ms` 기준 8.81초로 직전 배포와 비슷했다(1회 측정).
- 태그 URL에서 질문 1개를 넣었다. 단계 시간이 Cloud Run 로그에 한 줄로 남았다. 이 리비전의 ERROR 로그는 0건이었다.
  ```
  [질문 처리 시간] {"outcome": "ok", "question_length": 25, "reference_count": 3, "news_count": 5, "timings_ms": {"query_analysis": 3552.8, "term_search": 5746.6, "term_rerank": 2948.8, "news_search": 674.1, "sources_ready_at": 13127.5, "answer_first_chunk_at": 22670.7, "answer_generation": 12767.4, "total": 25948.3}}
  ```
- 이 로그에서 새 인스턴스의 첫 질문 `term_search`가 5.7초로 길었다. 원인은 Hugging Face 모델 다운로드였다. 이 문제는 #78로 남겼고 다음 배포(b20fb0c)에서 고쳤다.
- 전환 후 운영 URL의 `/`와 `/_stcore/health` 모두 200이었다.

## b20fb0c (#80 임베딩 모델을 이미지에 넣음)

- 새 리비전에서 첫 질문의 `term_search`는 2,003ms였다(1회).
  - PR #80의 Before는 같은 조건에서 2회 평균 5,368ms였다.
  - 로그에 Hugging Face 다운로드("Fetching 3 files")와 ERROR가 없었다.
- 콜드 첫 화면은 서버 기준 6.44초, 브라우저 기준 8.62초였다(1회). 이번 변경과 직접 관계는 없다.
- 전환 후 운영 URL의 `/`와 `/_stcore/health` 모두 200이었다.
- PR #80을 측정할 때 브랜치 이미지가 `app:latest`를 덮어썼다. 그래서 측정 뒤 `latest`를 운영 이미지로 되돌렸다. 브랜치 빌드가 `latest`를 붙이지 않게 하는 일은 #79로 남겼다.

## 5665cd3 (#83 방문 이벤트 로그와 BigQuery 집계)

- **merge 전 검증:** PR 브랜치 이미지를 별도 태그로 빌드해 트래픽 0% 리비전에서 확인했다. 확인한 항목은 아래와 같고, 결과는 [PR #83](https://github.com/gawounnx/finflow/pull/83)의 "실제 환경 검증"에 있다. 검증용 리비전과 이미지는 끝난 뒤 지웠다.
  - 로그 싱크 적재
  - 300초 재연결 뒤 세션 유지
  - 적재 중복 처리
- **태그 URL 확인:** 헤드리스 브라우저로 접속했다.
  - `page_view`와 60초 뒤 `heartbeat`가 JSON 한 줄로 남고 `jsonPayload`로 파싱됐다.
  - 두 이벤트 모두 `automated=true`였다.
- **전환 후:**
  - 운영 URL `/_stcore/health`가 200이었다.
  - 운영 데이터셋 `finflow_analytics`에 `events`, `sessions`, `daily_visits` 뷰를 등록했다(`scripts/analytics/register_views.py`).
  - 등록 전에 같은 스크립트의 `--check`로 샘플 기대값이 맞는지 확인했다.
- **옛 형식 이벤트 보충:**
  - 배포 직전까지 옛 리비전이 수집 서버 전송 실패 로그로만 남긴 이벤트를 `backfill_events`에 옮겼다.
  - 전환하고 6분 뒤 한 번 더 확인했다. 전환 뒤 옛 리비전이 남긴 이벤트는 없었다.
  - 뷰는 같은 이벤트(세션 ID·종류·발생 시각)가 싱크에도 있으면 한 번만 센다.
- 이 문서에는 방문 수치를 적지 않는다. 집계는 BigQuery 뷰에서 본다.

## 뉴스 Job 정기 실행 (08시 KST, 새 이미지 첫 정기 실행)

직전 배포에서 스케줄 Job `finflow-news-job`의 이미지를 `news-job@sha256:f9ba7b0fc60a9a2327286bef596bf20f77bda3f1f18f17ddbca37b07d5615057`(PyTorch 없는 임베딩)로 바꿨다. 이 이미지의 첫 정기 실행은 Cloud Scheduler `finflow-news-daily`가 시작한 `finflow-news-job-c4x9q`이고, 성공했다.

| 항목 | 교체 직후 수동 실행 (`rc-xcbgs`, 12-07 02:03) | 첫 정기 실행 (`c4x9q`, 12-07 08:00) |
| --- | ---: | ---: |
| 이미지 | `f9ba7b0f…` | `f9ba7b0f…` (같음) |
| 결과 | 성공 | 성공 |
| 실행 생성 → 완료 | 79초 | 54초 |
| 수집 기사 (중복 제거) | 128건 | 126건 |
| BigQuery 신규 적재 | 128건 | 126건 |
| 새 청크 / 임베딩 | 98건 / 4.20초 | 103건 / 4.53초 |
| 보관 기간(7일)이 지나 뺀 청크 | – | 88건 |
| 반영 후 뉴스 청크 | 1,942건 | 1,957건 |
| 스냅샷 업로드 전 검증 | 통과 | 통과 (금융용어 1,121, 뉴스 1,957) |

- 새 스냅샷 세대는 `1796598055839456`(2026-12-06T23:00:55Z)이다. 앱은 다음 화면 요청 때 이 세대를 확인해 받는다.
- 실행 로그에 ERROR와 Traceback은 없었다.
- 실행마다 수집량이 달라 시간은 참고값이다. 두 실행 모두 1회씩이다.

## 미검증 사항

- 세 배포 모두 롤백 명령은 실행해 보지 않았다.
- 콜드 첫 화면과 첫 질문 시간은 배포마다 1회씩 잰 값이다.
- 운영 URL에서는 질문을 제출하지 않았다. 답변 흐름은 태그 URL에서만 확인했다.
- 조작 없이 열어 둔 탭은 재연결 때마다 heartbeat가 이어져 머문 시간이 길게 잡힐 수 있다(#85).
