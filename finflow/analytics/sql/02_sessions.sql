-- 세션 하나 = 브라우저 탭 하나(쿠키가 없어 사람 수가 아니다. 새로고침하면 새 세션).
-- 머문 시간 = 첫 이벤트 ~ 마지막 이벤트. heartbeat(1분, 조작 없이 30분 넘으면 멈춤)가 있는
-- 세션은 탭을 열어 둔 시간에 가깝고, 싱크 이전 세션은 heartbeat가 없어 짧게 잡힌다.
CREATE OR REPLACE VIEW `{project}.{dataset}.sessions` AS
SELECT
  session_id,
  MIN(occurred_at) AS started_at,
  MAX(occurred_at) AS last_event_at,
  DATE(MIN(occurred_at), 'Asia/Seoul') AS kst_date,
  TIMESTAMP_DIFF(MAX(occurred_at), MIN(occurred_at), SECOND) AS dwell_seconds,
  COUNTIF(event_type = 'record_search') AS questions,
  COUNTIF(event_type = 'heartbeat') AS heartbeats,
  LOGICAL_OR(internal) AS internal,
  LOGICAL_OR(source = 'log_sink') AS has_heartbeat_tracking
FROM `{project}.{dataset}.events`
GROUP BY session_id
