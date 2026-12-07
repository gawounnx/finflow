# 방문 집계 (Cloud Logging → BigQuery)

앱이 이벤트마다 표준 출력에 JSON 한 줄(`log_type: finflow_event`)을 남기고, 로그 싱크가 이 줄만 BigQuery로 옮깁니다. 별도 수집 서버는 필요 없습니다.

| 구성 | 값 |
| --- | --- |
| 이벤트 코드 | `utils/event_logger.py` (`send_event` → `log_event_line`), heartbeat는 `app_ui.py`의 `send_heartbeat` |
| 로그 싱크 | `finflow-app-events`, 필터 `resource.type="cloud_run_revision" AND resource.labels.service_name="finflow-app" AND jsonPayload.log_type="finflow_event"` (요청 로그의 IP·User-Agent는 보내지 않음) |
| 데이터셋 | `melodic-furnace-501500-g4:finflow_analytics` (asia-northeast3, 기존 `finflow` 데이터셋과 같은 위치) |
| 싱크 권한 | 싱크 서비스 계정에 이 데이터셋에만 WRITER |
| 뷰 | [`sql/`](sql/): `01_events.sql` → `02_sessions.sql` → `03_daily_visits.sql` (이 순서로 등록) |

## 뷰 등록과 검증

```bash
cd finflow
python scripts/analytics/register_views.py --dry-run   # 실행할 SQL 확인
python scripts/analytics/register_views.py --check     # 샘플 데이터로 BigQuery에서 결과 검증(임시 데이터셋, 끝나면 삭제)
python scripts/analytics/register_views.py             # finflow_analytics에 뷰 등록
```

- 샘플과 기대값은 [`sample/sample_data.json`](sample/sample_data.json)입니다. 들어 있는 경우는 다음과 같습니다.
  - 같은 이벤트가 싱크와 옛 형식에 둘 다 있는 중복(세션 ID·종류·발생 시각이 같으면 싱크 쪽만 셈)
  - 싱크가 같은 로그 항목을 여러 번 적재한 중복(같은 `insertId`는 한 번만 셈. 스트리밍 재시도로 실제 생긴 적이 있음)
  - 싱크가 받기 시작한 뒤에도 옛 형식으로만 남은 이벤트(새 코드가 아직 없는 리비전). 그대로 셈
  - 측정 세션·자동화 브라우저 제외
  - 다른 종류의 로그 줄
  - KST 자정 경계
- CI는 `tests/test_analytics_views.py`로 같은 샘플을 검증합니다. BigQuery SQL을 sqlglot으로 DuckDB용으로 바꿔 돌립니다.
  - 적재 형식 문제처럼 DuckDB로는 드러나지 않는 것이 있습니다. 예를 들어 JSON 열에 문자열을 넣으면 `JSON_VALUE`가 NULL이 됩니다.
  - 그래서 SQL을 바꾸면 `--check`도 실행합니다.

## 남기는 값과 남기지 않는 값

- **남김:** 무작위 세션 ID(탭마다 새로 만드는 UUID), 이벤트 종류, 화면 이름, 질문 길이·근거 수·단계 시간 같은 숫자, 발생 시각, 자동화 브라우저 여부(`automated`), 운영자 본인 기기 여부(`internal_device`).
- **남기지 않음:** 질문 원문, IP, User-Agent 원문, 쿠키 값. `automated`는 User-Agent에 `HeadlessChrome`, `bot` 같은 표시가 있는지만 앱에서 판정해 True/False로 남깁니다.
- **쿠키:** 앱이 직접 쓰는 쿠키는 운영자가 내부 기기로 표시한 브라우저의 `ff_internal` 하나뿐입니다. 일반 방문자에게는 쓰지 않습니다.

## 내부 트래픽 제외 방식

운영자와 자동화가 만든 접속은 `events` 뷰에서 `internal = TRUE`가 되고, `daily_visits`에서 빠집니다. 판정은 세 가지이고, 하나라도 맞으면 internal입니다.

| 방식 | 대상 | 판정 위치 | 이벤트·표의 값 |
| --- | --- | --- | --- |
| 자동화 브라우저 | 헤드리스 브라우저, 크롤러 | 앱이 User-Agent의 `HeadlessChrome`, `bot` 같은 표시를 보고 세션마다 판정 | `automated` |
| 내부 기기 | 운영자의 폰·노트북 브라우저 | 앱이 비밀 파라미터로 한 번 등록한 브라우저의 쿠키를 보고 세션마다 판정 | `internal_device` |
| 수동 목록 | 로그 싱크 이전의 배포 검증·측정 세션 | BigQuery `internal_sessions` 표 | `session_id` |

- 판정은 이벤트를 남길 때 정해집니다. 나중에 바꾸지 않으며, 기능 배포 전 이벤트도 소급하지 않습니다. `internal_device`는 2026-12-07 배포부터 남고, 그 전 이벤트는 FALSE로 봅니다.
- 세션 단위로 묶습니다. 세션의 이벤트 중 하나라도 internal이면 `sessions.internal`이 TRUE입니다.

### 내부 기기 등록

1. 각 브라우저에서 한 번만 `https://<앱 주소>/?internal=<키>`로 들어옵니다.
   - 키는 Cloud Run 환경 변수 `FINFLOW_INTERNAL_KEY`의 값입니다. 저장소와 문서에는 적지 않습니다.
   - "이 브라우저를 내부 기기로 기억했어요" 알림이 뜨고, 주소창에서 파라미터는 지워집니다.
2. 이후에는 일반 주소로 들어와도 그 브라우저의 이벤트에 `internal_device=true`가 남습니다.

- 쿠키(`ff_internal`, 400일)에는 키가 아니라 키에서 만든 HMAC 값을 넣습니다.
- 쿠키는 주소마다 따로입니다. 운영 주소가 둘(`finflow-app-742422896041.asia-northeast3.run.app`, `finflow-app-s4526ureta-du.a.run.app`)이라 주소마다 등록합니다.
- 브라우저마다 따로 등록합니다. 같은 폰이라도 Safari, Chrome, 카카오톡 안 브라우저는 서로 다른 브라우저입니다.
- iPhone Safari는 스크립트로 쓴 쿠키를 7일만 유지합니다. 그래서 내부 기기로 들어올 때마다 쿠키를 다시 씁니다. 7일 넘게 들어오지 않았거나 방문 기록을 지웠다면 1번을 다시 합니다.
- 키가 노출되면 새 키로 바꿉니다. 바꾸면 모든 내부 기기 표시가 풀리므로 각 기기에서 새 키로 1번을 다시 합니다.
- `FINFLOW_INTERNAL_KEY`가 비어 있으면 이 기능은 꺼집니다.

### 측정·검증 스크립트

- 헤드리스 브라우저는 `automated`로 빠집니다.
- 모바일 User-Agent를 흉내 내는 측정은 `automated`로 잡히지 않습니다. 이때는 내부 기기 주소(`?internal=<키>`)로 들어가 `internal_device`로 빠지게 합니다.

## 이벤트

| 이벤트 | 언제 |
| --- | --- |
| `page_view` | 세션(탭)이 처음 화면을 그릴 때 |
| `suggestion_click` | 첫 화면 예시 질문 버튼을 누를 때. `suggestion_index`(예시 번호)와 `question_length`만 남김 |
| `record_search` | 질문을 제출할 때. `origin`이 `suggestion`(예시 버튼) 또는 `typed`(직접 입력). 예시면 `suggestion_index`도 남김 |
| `data_loaded` / `client_error` | 답변이 끝나거나 실패할 때 (단계별 시간 포함) |
| `heartbeat` | 탭이 열려 있는 동안 1분마다. 마지막 조작 후 30분이 지나면 멈춤 |

## 지표 정의

- **방문(세션) 수:** 하루(KST)에 시작한 세션 수입니다. 사람 수가 아닙니다. 같은 사람이 새로고침하거나 다른 기기로 들어오면 따로 셉니다.
- **질문 비율:** 질문을 한 번 이상 한 세션 ÷ 전체 세션입니다.
- **머문 시간:** 세션의 첫 이벤트부터 마지막 이벤트까지입니다. 1분 단위 근삿값입니다. 조작 없이 열어 둔 탭은 최대 30분까지 세도록 만들었지만, 지금은 약 5분마다 웹소켓이 다시 연결될 때 화면이 다시 실행되면서 이 제한이 지켜지지 않습니다(#85). heartbeat 도입 전 세션(`dwell_tracked_with_heartbeat = false`)은 질문하지 않으면 0초로 잡혀 실제보다 짧습니다.
- **제외:** `internal` 세션은 `daily_visits`에서 뺍니다. 판정 방식은 [내부 트래픽 제외 방식](#내부-트래픽-제외-방식)에 있습니다.

## 자주 쓰는 SQL

```sql
-- 하루 방문·질문 비율·머문 시간
SELECT * FROM `melodic-furnace-501500-g4.finflow_analytics.daily_visits` ORDER BY kst_date DESC;

-- 시간대별 방문 (오늘, KST)
SELECT EXTRACT(HOUR FROM started_at AT TIME ZONE 'Asia/Seoul') AS hour_kst, COUNT(*) AS sessions
FROM `melodic-furnace-501500-g4.finflow_analytics.sessions`
WHERE NOT internal AND kst_date = CURRENT_DATE('Asia/Seoul')
GROUP BY hour_kst ORDER BY hour_kst;

-- 배포 전후 질문 비율 (Before/After). 경계 시각과 기간 길이를 바꿔 쓴다.
DECLARE boundary TIMESTAMP DEFAULT TIMESTAMP '2026-12-07 00:00:00+09';
DECLARE span INTERVAL DEFAULT INTERVAL 7 DAY;
SELECT
  IF(started_at < boundary, 'before', 'after') AS period,
  COUNT(*) AS sessions,
  COUNTIF(questions > 0) AS question_sessions,
  ROUND(SAFE_DIVIDE(COUNTIF(questions > 0), COUNT(*)), 3) AS question_rate
FROM `melodic-furnace-501500-g4.finflow_analytics.sessions`
WHERE NOT internal AND started_at BETWEEN boundary - span AND boundary + span
GROUP BY period ORDER BY period DESC;

-- 예시 질문 버튼: 누른 세션 수와 예시별 클릭 수
SELECT JSON_VALUE(properties, '$.suggestion_index') AS suggestion_index,
  COUNT(*) AS clicks, COUNT(DISTINCT session_id) AS sessions
FROM `melodic-furnace-501500-g4.finflow_analytics.events`
WHERE NOT internal AND event_type = 'suggestion_click'
GROUP BY suggestion_index ORDER BY suggestion_index;
```
