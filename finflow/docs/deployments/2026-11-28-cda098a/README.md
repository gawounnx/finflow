# FinFlow Cloud Run 배포 기록: cda098a

`main`의 `cda098a`(뉴스 검색 개선)를 기존 Cloud Run 서비스 `finflow-app`에 배포했다. 2026년 11월 28일 21시 58분 KST부터 새 리비전 `finflow-app-cda098a`가 일반 트래픽 100%를 받는다. 이전 운영 리비전 `finflow-app-00014-kos`는 트래픽 0%로 남아 있어 바로 롤백할 수 있다.

## 요약

| 항목 | 기록 |
| --- | --- |
| 배포 커밋 | `cda098aefeb2defd38b8d0e9b5665a32282b3047` |
| 빌드 | 깨끗한 체크아웃에서 기존 `finflow/cloudbuild.app.yaml`로 빌드했다. Cloud Build `2c9e019b-ede3-4017-a0aa-55696640a61d` 성공. [빌드 로그](https://console.cloud.google.com/cloud-build/builds/2c9e019b-ede3-4017-a0aa-55696640a61d?project=742422896041) |
| 배포 이미지 | `asia-northeast3-docker.pkg.dev/melodic-furnace-501500-g4/finflow/app@sha256:d802ccab39b5aa0b14839865a165197422486b2d905581d8a7e7fe1b79b0a2bf` |
| 배포 전 리비전 | `finflow-app-00014-kos`, 일반 트래픽 100%, 이미지 `sha256:53be6ad489b5aec8d6c869fcf54a60ae349cc0db6d9b7298619a52c40f67a11a` |
| 배포 후 리비전 | `finflow-app-cda098a`(태그 `rc-cda098a`), 일반 트래픽 100% |
| 서비스 | 프로젝트 `melodic-furnace-501500-g4`, 리전 `asia-northeast3`, 서비스 `finflow-app` |
| URL | [운영 URL](https://finflow-app-742422896041.asia-northeast3.run.app), [기본 서비스 URL](https://finflow-app-s4526ureta-du.a.run.app), [검증 태그 URL](https://rc-cda098a---finflow-app-s4526ureta-du.a.run.app) |
| 원본 기록 | [verification.json](verification.json): 트래픽 상태(배포 전·태그 배포 후·전환 후), 설정 지문, 화면 확인 결과, 답변과 검색 근거, 요청 로그 |

## 진행 순서

1. 깨끗한 체크아웃에서 `cda098a`를 빌드했다.
2. 운영 리비전과 설정을 기록했다(21:51 KST).
3. 새 리비전을 트래픽 0%의 태그 `rc-cda098a`로 배포했다(21:53 KST).
4. 태그 URL에서 화면과 질문 두 개를 확인했다.
5. 새 리비전으로 일반 트래픽 100%를 전환했다(21:58 KST).
6. 운영 URL과 트래픽 상태를 다시 확인했다.

## 실제로 확인한 내용

### 설정과 데이터 공급

- 다음 설정은 배포 전, 태그 배포 후, 전환 후 모두 같았다. `verification.json`의 설정 지문이 세 시점 모두 일치하고, `changed_configuration_fields`는 빈 값이다.
  - 서비스 계정과 IAM 호출 권한
  - 환경 변수 목록과 Secret Manager 참조(`GEMINI_API_KEY`)
  - 포트 8080, CPU 2, 메모리 2 GiB
  - 동시성 160, 요청 제한 300초, 최대 인스턴스 10
- 이미지에는 빈 ChromaDB 디렉터리만 들어 있고, 런타임에 기존 GCS 스냅샷을 내려받는 방식을 유지했다.
- GCS 스냅샷 객체의 세대는 세 시점 모두 `1795856482992279`였다. 화면의 최근 갱신 시각은 2026년 11월 28일 18시 01분 KST였다.
- 운영 색인 재생성과 BigQuery 적재는 실행하지 않았다.

### 태그 URL 검증 (트래픽 0%, 기존 리비전이 100% 유지)

화면은 HTTP 200을 반환했고 검색 입력창과 ‘정기 갱신’ 상태가 보였다. 화면 오류는 없었다. 질문 두 개를 각각 한 번씩 실제로 제출했다.

| 질문 | 답변 요지 | 근거 대조 |
| --- | --- | --- |
| 기준금리가 뭐야? | 금융통화위원회가 정하는 정책금리. 인상 사례로 11월 26일 3.00%→3.25% 인상을 들었다. | 핵심 정의는 인용된 금융용어 1위 `기준금리`(한국은행과 금융기관 간 RP·대기성 여수신 거래의 기준)와 맞는다. 인상 사례는 인용된 뉴스 2위 [오피니언뉴스](http://www.opinionnews.co.kr/news/articleView.html?idxno=147517)와 일치했다. |
| 최근 한국은행 기준금리 결정 내용을 알려줘. | 연 3.00%에서 3.25%로 0.25%포인트 인상, 석 달 만의 재인상 | 인상 폭과 수준은 인용된 뉴스 1위 [보험신보](http://www.fins.co.kr/news/articleView.html?idxno=110721), 2위 [뉴스로드](http://www.newsroad.co.kr/news/articleView.html?idxno=68486)와 일치했다. 답변 본문에는 날짜가 없지만, 두 보도의 요약에서 결정일이 11월 26일임을 확인했다. |

대조는 앱 화면에 표시된 근거 요약을 기준으로 했다.

### 전환 후 확인

- 새 브라우저에서 운영 화면을 열어 HTTP 200, 검색 입력창, ‘정기 갱신’ 표시를 다시 확인했다.
- 운영 URL과 기본 서비스 URL의 `/_stcore/health`가 모두 `200 OK`를 반환했다.
- Cloud Run 요청 로그에서 두 요청 모두 `finflow-app-cda098a`가 처리한 것을 확인했다.
- 2026년 11월 29일에 다시 확인한 결과는 다음과 같다.
  - 일반 트래픽 100%를 `finflow-app-cda098a`가 받고 있다.
  - 서비스 템플릿 이미지 digest는 위 배포 이미지와 같다.
  - 운영 URL의 health 응답은 200이다.

## 미검증 사항

- **운영 URL의 실제 답변:** 전환 후 운영 URL에서는 Gemini 질문을 제출하지 않았다. 답변 흐름은 같은 리비전의 태그 URL에서만 확인했다.
- **검색 개선 효과:** 이전 리비전 `00014-kos`와 같은 질문으로 비교하지 않았다. 뉴스 검색이 얼마나 나아졌는지는 이 배포 검증으로 판단할 수 없다. 질문 두 개는 품질 평가가 아닌 스모크 테스트다.
- **근거에 없는 답변 내용:**
  - 정의 답변의 “금융통화위원회가 1년에 8번 회의를 열어 결정한다”는 화면의 근거 요약에서 확인하지 못했다. 용어 요약이 중간에 잘려 있다.
  - 둘째 답변의 “석 달 만에”는 인용된 뉴스로드 보도와 일치한다. 그러나 인용되지 않은 검색 결과([딜라이트닷넷](https://www.delighti.co.kr/news/articleView.html?idxno=125673))는 제목에서 “한 달 만에”라고 해 서로 맞지 않는다. 어느 쪽이 맞는지는 확인하지 않았다.
- **근거 원문:** 뉴스 기사 본문 전체는 열어 보지 않았다.
- **검증 범위:** 1440px 너비의 데스크톱 Chrome에서만 확인했다. 모바일과 다른 브라우저는 확인하지 않았다.
- **롤백:** 아래 롤백 명령은 실행해 보지 않았다.

## 한계

- **정의 답변의 과도한 일반화:** 답변은 기준금리를 “우리나라 모든 금융 거래의 기본 잣대”라고 표현했다. 인용된 용어 정의는 한국은행과 금융기관 간 자금거래(RP, 대기성 여수신)에 적용되는 기준이라고 설명한다. 시장금리에 대한 영향은 간접적이므로, 이 표현은 실제 적용 범위보다 넓다. 프롬프트나 답변 검증에서 다룰 과제로 남긴다.
- **응답 시간:** 정의 질문은 43.70초, 최근 결정 질문은 24.32초가 걸렸다.
  - 측정 구간은 맥의 Chrome에서 입력을 시작한 시점부터 답변과 근거가 표시될 때까지다.
  - 질문마다 한 번씩만 잰 값이다. 콜드 스타트, 네트워크, Gemini 지연을 나눠서 보지 않았으므로 대표값으로 쓰기 어렵다.
  - 40초대 응답은 사용자가 기다리기에 길다. 지연을 줄이는 작업은 이번 배포 범위 밖이다.
- **브라우저 자동화 문제:** 첫 답변 뒤 자동화 스크립트가 화면 초기화 조건을 확인하지 못해 시간 초과(`Timed out: reset search`)가 났다. 그래서 둘째 질문은 새 세션에서 제출했다. 앱 오류는 아니며, 질문은 두 건 모두 한 번씩만 전송했다.

## 롤백

이전 리비전으로 일반 트래픽만 되돌린다. 이미지를 다시 빌드하거나 배포할 필요는 없다.

```sh
gcloud run services update-traffic finflow-app \
  --project=melodic-furnace-501500-g4 \
  --region=asia-northeast3 \
  --to-revisions=finflow-app-00014-kos=100

gcloud run services describe finflow-app \
  --project=melodic-furnace-501500-g4 \
  --region=asia-northeast3 \
  --format='json(status.traffic)'
```

롤백한 뒤에는 운영 URL의 `/_stcore/health`와 화면의 ‘정기 갱신’ 표시를 다시 확인한다.
