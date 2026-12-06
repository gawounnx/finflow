# 방문 집계 (Cloud Logging → BigQuery)

앱이 이벤트마다 표준 출력에 JSON 한 줄(`log_type: finflow_event`)을 남기고, 로그 싱크가 이 줄만 BigQuery로 옮깁니다. 별도 수집 서버는 필요 없습니다.

| 구성 | 값 |
| --- | --- |
| 이벤트 코드 | `utils/event_logger.py` (`send_event` → `log_event_line`), heartbeat는 `app_ui.py`의 `send_heartbeat` |
| 로그 싱크 | `finflow-app-events`, 필터 `resource.type="cloud_run_revision" AND resource.labels.service_name="finflow-app" AND jsonPayload.log_type="finflow_event"` (요청 로그의 IP·User-Agent는 보내지 않음) |
| 데이터셋 | `melodic-furnace-501500-g4:finflow_analytics` (asia-northeast3, 기존 `finflow` 데이터셋과 같은 위치) |
| 싱크 권한 | 싱크 서비스 계정에 이 데이터셋에만 WRITER |
| 뷰 | [`views.sql`](views.sql): `events`, `sessions`, `daily_visits` |

## 남기는 값과 남기지 않는 값

- **남김:** 무작위 세션 ID(탭마다 새로 만드는 UUID), 이벤트 종류, 화면 이름, 질문 길이·근거 수·단계 시간 같은 숫자, 발생 시각, 자동화 브라우저 여부(`automated`).
- **남기지 않음:** 질문 원문, IP, User-Agent 원문, 쿠키. `automated`는 User-Agent에 `HeadlessChrome`, `bot` 같은 표시가 있는지만 앱에서 판정해 True/False로 남깁니다.

## 이벤트

| 이벤트 | 언제 |
| --- | --- |
| `page_view` | 세션(탭)이 처음 화면을 그릴 때 |
| `record_search` | 질문을 제출할 때 |
| `data_loaded` / `client_error` | 답변이 끝나거나 실패할 때 (단계별 시간 포함) |
| `heartbeat` | 탭이 열려 있는 동안 1분마다. 마지막 조작 후 30분이 지나면 멈춤 |

## 지표 정의

- **방문(세션) 수:** 하루(KST)에 시작한 세션 수입니다. 사람 수가 아닙니다. 같은 사람이 새로고침하거나 다른 기기로 들어오면 따로 셉니다.
- **질문 비율:** 질문을 한 번 이상 한 세션 ÷ 전체 세션입니다.
- **머문 시간:** 세션의 첫 이벤트부터 마지막 이벤트까지입니다. 1분 단위 근삿값입니다. 조작 없이 열어 둔 탭은 최대 30분까지 셉니다. heartbeat 도입 전 세션(`dwell_tracked_with_heartbeat = false`)은 질문하지 않으면 0초로 잡혀 실제보다 짧습니다.
- **제외:** `internal` 세션(자동화 브라우저, 배포 검증·측정 스크립트)은 `daily_visits`에서 뺍니다. 싱크 이전 세션은 `internal_sessions` 표로 표시했습니다.

## 자주 쓰는 SQL

```sql
-- 하루 방문·질문 비율·머문 시간
SELECT * FROM `melodic-furnace-501500-g4.finflow_analytics.daily_visits` ORDER BY kst_date DESC;

-- 시간대별 방문 (오늘, KST)
SELECT EXTRACT(HOUR FROM started_at AT TIME ZONE 'Asia/Seoul') AS hour_kst, COUNT(*) AS sessions
FROM `melodic-furnace-501500-g4.finflow_analytics.sessions`
WHERE NOT internal AND kst_date = CURRENT_DATE('Asia/Seoul')
GROUP BY hour_kst ORDER BY hour_kst;
```
