-- FinFlow 방문 집계 뷰 (BigQuery, 데이터셋 finflow_analytics, asia-northeast3)
--
-- 데이터 출처
--   run_googleapis_com_stdout : 로그 싱크 finflow-app-events가 적재. 앱이 남긴 JSON 한 줄
--                               (jsonPayload.log_type = "finflow_event")만 들어온다.
--   backfill_events           : 싱크 이전 이벤트. 수집 서버 전송이 실패할 때 앱이 로그에 남긴
--                               "[전송 payload]" 줄을 한 번 옮겨 넣은 것(2026-11-22~).
--   internal_sessions         : 배포 검증·측정 스크립트(자동화 브라우저) 세션. 집계에서 뺀다.
--
-- 실행: bq query --use_legacy_sql=false < analytics/views.sql
-- (싱크 테이블은 첫 이벤트가 들어온 뒤 생기므로, 배포 후에 실행한다.)

CREATE OR REPLACE VIEW `melodic-furnace-501500-g4.finflow_analytics.events` AS
WITH sink AS (
  SELECT
    COALESCE(SAFE_CAST(jsonPayload.occurred_at AS TIMESTAMP), timestamp) AS occurred_at,
    jsonPayload.event_type AS event_type,
    jsonPayload.session_id AS session_id,
    jsonPayload.page AS page,
    TO_JSON_STRING(jsonPayload.properties) AS properties,
    IFNULL(jsonPayload.automated, FALSE) AS automated,
    resource.labels.revision_name AS revision,
    'log_sink' AS source
  FROM `melodic-furnace-501500-g4.finflow_analytics.run_googleapis_com_stdout`
  WHERE jsonPayload.log_type = 'finflow_event'
),
cutover AS (
  -- 싱크가 받기 시작한 뒤에는 옛 형식 줄을 쓰지 않는다(같은 이벤트가 두 번 세지지 않게).
  SELECT MIN(occurred_at) AS started_at FROM sink
),
backfill AS (
  SELECT
    occurred_at, event_type, session_id, page,
    TO_JSON_STRING(properties) AS properties,
    FALSE AS automated, revision, source
  FROM `melodic-furnace-501500-g4.finflow_analytics.backfill_events`
  WHERE occurred_at < IFNULL((SELECT started_at FROM cutover), TIMESTAMP '9999-12-31')
)
SELECT
  e.*,
  CAST(SAFE_CAST(JSON_VALUE(e.properties, '$.question_length') AS FLOAT64) AS INT64) AS question_length,
  DATE(e.occurred_at, 'Asia/Seoul') AS kst_date,
  (e.automated OR i.session_id IS NOT NULL) AS internal
FROM (SELECT * FROM sink UNION ALL SELECT * FROM backfill) AS e
LEFT JOIN `melodic-furnace-501500-g4.finflow_analytics.internal_sessions` AS i
  USING (session_id);


-- 세션 하나 = 브라우저 탭 하나(쿠키가 없어 사람 수가 아니다. 새로고침하면 새 세션).
-- 머문 시간 = 첫 이벤트 ~ 마지막 이벤트. heartbeat(1분, 조작 없이 30분 넘으면 멈춤)가 있는
-- 세션은 탭을 열어 둔 시간에 가깝고, 싱크 이전 세션은 heartbeat가 없어 짧게 잡힌다.
CREATE OR REPLACE VIEW `melodic-furnace-501500-g4.finflow_analytics.sessions` AS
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
FROM `melodic-furnace-501500-g4.finflow_analytics.events`
GROUP BY session_id;


-- 하루(KST) 집계. 배포 검증·측정 세션(internal)은 뺀다.
CREATE OR REPLACE VIEW `melodic-furnace-501500-g4.finflow_analytics.daily_visits` AS
SELECT
  kst_date,
  COUNT(*) AS sessions,
  COUNTIF(questions > 0) AS question_sessions,
  ROUND(SAFE_DIVIDE(COUNTIF(questions > 0), COUNT(*)), 3) AS question_rate,
  SUM(questions) AS questions,
  ROUND(AVG(dwell_seconds), 1) AS avg_dwell_seconds,
  APPROX_QUANTILES(dwell_seconds, 2)[OFFSET(1)] AS median_dwell_seconds,
  LOGICAL_AND(has_heartbeat_tracking) AS dwell_tracked_with_heartbeat
FROM `melodic-furnace-501500-g4.finflow_analytics.sessions`
WHERE NOT internal
GROUP BY kst_date;
