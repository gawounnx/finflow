# FinFlow Cloud Run 배포 기록: 35671a4, 6391028, 72e6efb (앱) + 뉴스 Job 이미지 교체

2026년 12월 7일 KST에 앱 서비스 `finflow-app`을 세 번 배포했다. 세 번 모두 같은 순서를 따랐다.

1. `main`의 merge 커밋을 기존 `cloudbuild.app.yaml`로 빌드한다.
2. 트래픽 0% 태그 리비전으로 띄워 확인한다.
3. 일반 트래픽 100%를 옮긴다.

첫 배포(35671a4) 때 스케줄 Job `finflow-news-job`의 이미지도 바꿨다. 새 Job 이미지는 임시 Job으로 먼저 실행해 확인한 뒤에 교체했다.

## 요약

| 배포 | 커밋 (포함된 PR) | 바뀐 것 | 100% 전환 (KST, Cloud Run 감사 로그) |
| --- | --- | --- | --- |
| 35671a4 | `35671a4` (#88, #89, #90) | 첫 화면 예시 질문을 한 번에 답변, 예시 클릭 기록, 뉴스 예시 근거 점검 (#88·#89는 문서만) | 12-07 08:22:54 |
| 뉴스 Job | `35671a4` (#90) | Job 마지막 단계에 뉴스 예시 근거 기사 수 점검 추가 | 12-07 08:20:39 (Job 교체) |
| 6391028 | `6391028` (#93) | 운영자 본인 기기를 내부 접속으로 표시해 방문 집계에서 제외 | 12-07 11:46:38 |
| 72e6efb | `72e6efb` (#94, #95, #96) | 모바일: 질문하면 답변 자리로 스크롤, 터치 영역 44px, 상단 막대 배경, 사이드바 기본 접기 (#96은 평가 스크립트만) | 12-07 13:02:33 |

| 항목 | 35671a4 | 6391028 | 72e6efb |
| --- | --- | --- | --- |
| Cloud Build | `ab68d883-c109-4cbe-9d5a-6f4bb49abdbc` | `be421258-3812-4ffa-9280-ea2234833498` | `ceb1f976-cdc0-4476-8510-6793b02e2895` |
| 이미지 (`…/finflow/app@`) | `sha256:925288da9f62b5a153d542bc8daca6364ca6b85b5c158414c3b40fae95b98581` | `sha256:ec96ac663c688685e0c644fc2023bba694066b5725dc1c72b5444284bab1c4e9` | `sha256:f754e6616f581f4b7dcc621fa7149cc0a7a3904b8dfe8acf0fb4e158193974e9` |
| 리비전 | `finflow-app-35671a4` | `finflow-app-6391028` | `finflow-app-72e6efb` |
| 직전 리비전 (트래픽 0%로 남김) | `finflow-app-5665cd3` | `finflow-app-35671a4` | `finflow-app-6391028` |
| 설정 | 이미지만 바뀜 | 환경 변수 `FINFLOW_INTERNAL_KEY` 추가 | 이미지만 바뀜 |

| 항목 | 뉴스 Job |
| --- | --- |
| Cloud Build | `b224bcb4-6904-4842-8206-25c85dbb1e47` |
| 이미지 (`…/finflow/news-job@`) | `sha256:86f7bae8ea1326f8038ab822f5b7e928d23f5179448473c14f7a86311d661ecd` |
| 직전 이미지 | `sha256:f9ba7b0fc60a9a2327286bef596bf20f77bda3f1f18f17ddbca37b07d5615057` |

이미지 주소 앞부분은 `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/`이다. 프로젝트는 `melodic-furnace-501500-g4`, 리전은 `asia-northeast3`이다.

## 롤백 정보

앱 리비전은 모두 남아 있다. 직전 리비전으로 트래픽만 옮기면 된다. 롤백 명령은 실행해 보지 않았다.

```bash
# 72e6efb → 6391028 (모바일 화면 개선 이전)
gcloud run services update-traffic finflow-app --to-revisions finflow-app-6391028=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# 6391028 → 35671a4 (내부 기기 표시 이전)
gcloud run services update-traffic finflow-app --to-revisions finflow-app-35671a4=100 \
  --project melodic-furnace-501500-g4 --region asia-northeast3

# 뉴스 Job 이미지 되돌리기 (예시 근거 점검 이전)
gcloud run jobs update finflow-news-job \
  --image asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/news-job@sha256:f9ba7b0fc60a9a2327286bef596bf20f77bda3f1f18f17ddbca37b07d5615057 \
  --project melodic-furnace-501500-g4 --region asia-northeast3
```

- 6391028 이전으로 되돌리면 이벤트에 `internal_device`가 남지 않는다. 그동안 운영자 접속은 외부 방문으로 집계된다. 환경 변수 `FINFLOW_INTERNAL_KEY`는 서비스 설정에 남아 있어 다시 배포하면 그대로 쓴다.
- 뷰(`events`)는 `internal_device`가 없는 이벤트를 FALSE로 보므로 되돌려도 깨지지 않는다.

## 35671a4 (#90 예시 질문 한 번에 답변)

- 예시 버튼을 한 번 누르면 바로 답변을 만들고, `suggestion_click` 이벤트와 `record_search`의 `origin`을 남긴다.
- 감사 로그 기준으로 08:20:52에 트래픽 0% 리비전을 만들고 08:22:54에 100%로 옮겼다.
- 질문 비율의 Before/After는 BigQuery 뷰에서만 본다. 이 문서에는 방문 수치를 적지 않는다.

## 뉴스 Job 이미지 교체 (#90 예시 근거 점검)

새 이미지는 Job 마지막 단계에서 뉴스 예시 질문의 근거 기사 수를 세어 JSON 한 줄로 남긴다. 기준보다 적으면 `severity=WARNING`이고, Job은 실패시키지 않는다.

교체 전에 같은 설정의 임시 Job(`finflow-news-job-rc`)을 만들어 한 번 실행하고(`rc-sbtft`), 로그를 확인한 뒤 정식 Job의 이미지를 바꾸고 임시 Job을 지웠다(감사 로그: 08:18:24 생성, 08:20:39 교체, 08:20:42 삭제).

| 항목 | 임시 Job 실행 (`rc-sbtft`, 12-07 08시대) | 첫 정기 실행 (`ppc9k`, 12-07 12:00) |
| --- | ---: | ---: |
| 결과 | 성공 | 성공 (실행 55초) |
| 수집 기사 (중복 제거) | 120건 | 126건 |
| BigQuery 신규 적재 | 99건 | 126건 |
| 새 청크 / 임베딩 | 69건 / 4.48초 | 89건 / 4.36초 |
| 보관 기간(7일)이 지나 뺀 청크 | – | 91건 |
| 반영 후 뉴스 청크 | 2,026건 | 2,024건 |
| 예시 근거 점검 ("최근 원·달러 환율 흐름을 알려줘.", 기준 제목 10 / 전체 100) | INFO, 제목 34 / 전체 303 | INFO, 제목 40 / 전체 307 |

- 12:00 실행의 스냅샷 세대는 `1796612454094442`다. 업로드 전 검증은 통과했다(금융용어 1,121, 뉴스 2,024).
- 두 실행 모두 ERROR와 Traceback이 없었다.

## 6391028 (#93 내부 기기 표시)

- 배포 전에 Cloud Run 서비스에 `FINFLOW_INTERNAL_KEY`를 설정했다. 값은 저장소와 문서에 적지 않는다.
- 태그 URL에서 헤드리스 Chromium으로 확인했다.
  - 키를 붙여 들어오면 주소창에서 파라미터가 지워지고 알림이 뜨며, 이벤트에 `internal_device=true`가 남는다.
  - 같은 브라우저로 일반 주소에 다시 들어와도 `internal_device=true`다.
  - 새 브라우저는 `false`다. 쿠키 값에 키가 들어 있지 않다.
- 확인 이벤트로 싱크 테이블에 `jsonPayload.internal_device` 열이 생긴 뒤, `register_views.py --check`(샘플 기대값 일치)를 거쳐 `events`, `sessions`, `daily_visits` 뷰를 다시 등록했다.
- 전환 후 운영자가 폰과 노트북에서 두 운영 주소로 등록했다. 운영 로그에서 그 뒤 접속이 `internal_device=true`로 남는 것을 확인했다.
- 이 배포 전의 이벤트는 소급하지 않는다(외부 방문으로 남는다).

## 72e6efb (#94, #95 모바일 화면)

태그 URL에서 측정했다. 측정 브라우저는 내부 기기 주소로 들어가 모두 `internal_device=true`로 남았다. 화면마다 1회, 예시 "기준금리가 뭐야?"를 누른 뒤 쟀다.

| 화면 | 사이드바 | 답변 뒤 스크롤 | 답변 카드 위쪽 끝 | 예시 버튼 / 탭 / 한 줄 뉴스 링크 높이 | 가로 넘침 |
| --- | --- | ---: | ---: | --- | ---: |
| iPhone 390×844 (모바일 에뮬레이션) | 접힘 | 681px | 91px | 44 / 44 / 45px | 0 |
| Android 360×800 (모바일 에뮬레이션) | 접힘 | 681px | 91px | 44 / 44 / 45px | 0 |
| 가로 844×390 (모바일 에뮬레이션) | 접힘 | 465px | 91px | 44 / 44 / 45px | 0 |
| 데스크톱 1440×900 | 접힘 | 0 (움직이지 않음) | 440px | – | – |
| 노트북 1280×720 | 접힘 | 0 (움직이지 않음) | 440px | – | – |

- 이 리비전의 ERROR 로그와 Traceback은 없었다.
- 전환 후 두 운영 주소의 `/_stcore/health`가 200이었다.

## 미검증 사항

- 세 배포와 Job 이미지 모두 롤백 명령은 실행해 보지 않았다.
- 모바일 측정은 헤드리스 Chromium의 모바일 에뮬레이션이다. iPhone Safari 실기기(키보드, 답변 중 화면 튐, 내부 기기 쿠키 7일 제한)는 배포 후 운영자가 확인한다.
- 가로 화면(844×390)은 사이드바를 접어도 예시 버튼이 첫 화면 아래에 있다. 화면 높이 때문이다.
