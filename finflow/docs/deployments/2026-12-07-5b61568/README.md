# FinFlow Cloud Run 배포 기록: 5b61568 (앱 + 뉴스 Job)

`main`의 `5b61568`을 앱 서비스 `finflow-app`과 뉴스 Job `finflow-news-job`에 함께 반영했다. 이 커밋에는 PR #66, #72, #73, #74, #75가 들어 있다. 2026년 12월 7일 02시 07분 KST부터 다음이 적용됐다.
- 앱: 새 리비전 `finflow-app-5b61568`이 일반 트래픽 100%를 받는다.
- 뉴스 Job: 스케줄 Job이 새 이미지로 실행된다.

## 요약

| 항목 | 기록 |
| --- | --- |
| 배포 커밋 | `5b61568` (PR #75 merge) |
| 빌드 | 깨끗한 체크아웃(빈 `data/chroma`)에서 기존 `cloudbuild.app.yaml`, `cloudbuild.news-job.yaml`로 빌드. Cloud Build 앱 `1ea5c565-cd3a-4921-b4fd-68107db65478`, Job `657cd37d-7133-4021-9ad2-ea1e4da3f410` 모두 성공 |
| 앱 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/app@sha256:2ae319033cebb136b393bcd61f54f867e32c6d3006fb859648ab41eba7c36d75` (287.9 MiB, 이전 629.4 MiB) |
| 뉴스 Job 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:f9ba7b0fc60a9a2327286bef596bf20f77bda3f1f18f17ddbca37b07d5615057` (287.8 MiB, 이전 624.5 MiB) |
| 앱 배포 전 리비전 | `finflow-app-3a733dc`, 이미지 `app@sha256:9877eac8bdda4ac4972f61d568c974b5d8eb22189a8c38bc5963b95c3aee33d2`. 트래픽 0%로 남김 |
| 앱 설정 | 설정 지문 `bc0ae8f0a44065bd`가 배포 전·태그 배포 후·전환 후 모두 같음(이미지만 바뀜) |
| 뉴스 Job 설정 | 이미지 외 설정(환경 변수, Secret Manager 참조, 서비스 계정, CPU 1·메모리 1 GiB, 제한 1800초, 재시도 0)이 교체 전후 같음 |
| 스케줄 | Cloud Scheduler `finflow-news-daily`(매일 08·12·18시 KST)는 Job 이름으로 실행하므로 바꾸지 않음 |

## 롤백 정보

### 뉴스 Job: 교체 전 이미지 (2026-11-22 빌드)

| 항목 | 값 |
| --- | --- |
| 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:3ffbccc1f3682e2fdedb61e21e91c3f10e6496be5ec346c54762840e730d91e9` |
| 이미지 생성 | 2026-11-22T16:18:34Z (11-23 01:18 KST) |
| Job 설정 마지막 변경 | 2026-11-22T16:19:01Z, Job generation 5 |
| 내용 | PyTorch·sentence-transformers로 임베딩. 그 뒤 merge된 파이프라인 스크립트 변경은 들어 있지 않음 |
| 교체 전 최근 실행 | 2026-12-04 08시 ~ 12-06 18시 KST 6회 모두 성공. 마지막 실행 `finflow-news-job-h667w`: 기사 132건 수집, 새 청크 85건, 임베딩 8.12초, 반영 후 뉴스 청크 1,844건 |

```bash
# 뉴스 Job을 11/22 이미지로 되돌리기 (이미지만 바뀌고 나머지 설정은 그대로)
gcloud run jobs update finflow-news-job \
  --image asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:3ffbccc1f3682e2fdedb61e21e91c3f10e6496be5ec346c54762840e730d91e9 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# 앱을 이전 리비전으로 되돌리기
gcloud run services update-traffic finflow-app --to-revisions finflow-app-3a733dc=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3
```

두 계산이 같은 벡터를 만든다는 것을 확인했다(아래). 그래서 어느 쪽 Job이 만든 스냅샷이든 앱은 그대로 쓸 수 있다. 롤백 명령은 실행해 보지 않았다.

## 진행 순서 (KST)

1. 02:00 앱·Job 이미지 빌드를 시작하고, 앱 서비스·Job·스케줄러 설정을 기록했다.
2. 02:03 빌드가 끝났다(Job 2분 35초, 앱 2분 42초).
3. 02:03 운영 Job 설정을 그대로 복사하고 이미지만 바꾼 임시 Job `finflow-news-job-rc`로 수동 실행 1회(`finflow-news-job-rc-xcbgs`)를 했다.
4. 02:04 앱을 트래픽 0% 태그 `rc-5b61568`로 배포하고, 태그 URL에서 콜드 첫 화면과 질문 1개를 확인했다.
5. 02:07 수동 실행 결과를 확인한 뒤 스케줄 Job `finflow-news-job`의 이미지를 교체하고, 앱 트래픽 100%를 새 리비전으로 옮겼다. 임시 Job은 삭제했다(실행 로그는 Cloud Logging에 남아 있음).

## 실제로 확인한 내용

### 뉴스 Job 수동 실행 (새 이미지)

| 항목 | 교체 전 마지막 실행 (`h667w`, 12-06 18시) | 새 이미지 수동 실행 (`rc-xcbgs`, 12-07 02:03) |
| --- | ---: | ---: |
| 결과 | 성공 | 성공 |
| 실행 생성 → 완료 | 87초 | 79초 |
| 수집 기사 (중복 제거) | 132건 | 128건 |
| BigQuery 신규 적재 | 132건 | 128건 |
| 새 청크 / 임베딩 | 85건 / 8.12초 | 98건 / 4.20초 |
| 반영 후 뉴스 청크 | 1,844건 | 1,942건 |
| 스냅샷 업로드 전 검증 | 통과 | 통과 (금융용어 1,121, 뉴스 1,942) |

- 실행마다 수집량이 달라 시간은 참고값이다. 두 실행 모두 1회씩이다.
- 수동 실행은 정기 실행과 같은 일을 했다. 실제 기사를 수집했고 BigQuery 적재, GCS 원본 업로드, 스냅샷 업로드까지 마쳤다.
- 새 스냅샷은 세대 `1796576702134475`다. 이 스냅샷의 벡터 3,063건을 sentence-transformers 5.6.1로 다시 계산해 대조했다. 대상은 뉴스 1,942건(새로 만든 98건 포함)과 금융용어 1,121건이다.
  - 최대 차이: 뉴스 1.04e-7, 금융용어 5.96e-8
  - 1e-6을 넘는 행: 0건

### 앱 태그 URL (트래픽 0%, 기존 리비전 100% 유지)

| 항목 | Before (`3a733dc` 배포 때 같은 방법) | After (`5b61568`) |
| --- | ---: | ---: |
| 콜드 첫 화면, 브라우저 (입력창 표시까지) | 35.0초 | **11.35초** |
| 콜드 첫 화면, 서버 로그 `first_render_ms` | 31.4초 | **8.37초** |
| 그중 `app_imports_ms` | 28.9초 | **5.29초** |
| 그중 `snapshot_sync_ms` | 2.5초 | 2.6초 |
| 웜 접속 (브라우저) | – | 1.40초, 1.39초 |

- 측정 방법: 배포 직후 아직 화면을 그린 적 없는 새 리비전(`DEPLOYMENT_ROLLOUT`으로 시작된 인스턴스)에 처음 접속했다.
- **Before·After 모두 1회 측정이다.**
- After 로그 원문:
  ```
  [첫 화면 시간] {"app_imports_ms": 5289.3, "snapshot_download_ms": 492.5, "snapshot_extract_ms": 943.0, "snapshot_inspect_ms": 968.2, "snapshot_sync_ms": 2596.5, "page_view_event_ms": 0.8, "first_render_ms": 8372.8}
  ```
- 질문 1개("기준금리가 오르면 대출 이자는 어떻게 되나요?")를 제출했다.
  - 진행 문구가 5단계로 순서대로 바뀌었다(0.16 → 3.08 → 8.64 → 11.92 → 12.56초).
  - 27.7초에 답변 카드가 표시되고 진행 문구가 사라졌다.
- 이 리비전의 ERROR 로그는 0건이었다.

### 전환 후

- 일반 트래픽 100%: `finflow-app-5b61568`
- 운영 URL `/`, `/_stcore/health`: 200

## 미검증 사항

- 운영 URL에서는 질문을 제출하지 않았다. 답변 흐름은 같은 리비전의 태그 URL에서만 확인했다.
- 새 Job 이미지의 정기 실행(08시 KST부터)은 아직 확인하지 않았다. → 12-07 08시 첫 정기 실행이 성공했다([다음 배포 기록](../2026-12-07-dd16fcb-b20fb0c-5665cd3/README.md#뉴스-job-정기-실행-08시-kst-새-이미지-첫-정기-실행)).
- 콜드 첫 화면은 1회씩 측정한 값이다. 반복 측정 분포는 없다.
- 롤백 명령은 실행해 보지 않았다.
