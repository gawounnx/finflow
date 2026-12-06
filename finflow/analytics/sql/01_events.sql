-- 이벤트 하나 = 한 줄. 로그 싱크 테이블과 싱크 이전 이벤트(backfill)를 합친다.
--   run_googleapis_com_stdout : 로그 싱크 finflow-app-events가 적재. 앱이 남긴 JSON 한 줄
--                               (jsonPayload.log_type = 'finflow_event')만 쓴다.
--   backfill_events           : 싱크 이전 이벤트. 수집 서버 전송이 실패할 때 앱이 로그에 남긴
--                               "[전송 payload]" 줄을 옮겨 넣은 것(2026-11-22~).
--   internal_sessions         : 배포 검증·측정 스크립트 세션. internal = TRUE로 표시한다.
-- 프로젝트·데이터셋 이름 자리는 scripts/analytics/register_views.py가 채운다.
CREATE OR REPLACE VIEW `{project}.{dataset}.events` AS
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
  FROM `{project}.{dataset}.run_googleapis_com_stdout`
  WHERE jsonPayload.log_type = 'finflow_event'
),
cutover AS (
  -- 싱크가 받기 시작한 뒤의 옛 형식 줄은 쓰지 않는다(같은 이벤트를 두 번 세지 않게).
  SELECT MIN(occurred_at) AS started_at FROM sink
),
backfill AS (
  SELECT
    occurred_at, event_type, session_id, page,
    TO_JSON_STRING(properties) AS properties,
    FALSE AS automated, revision, source
  FROM `{project}.{dataset}.backfill_events`
  WHERE occurred_at < IFNULL((SELECT started_at FROM cutover), TIMESTAMP '9999-12-31')
)
SELECT
  e.*,
  CAST(SAFE_CAST(JSON_VALUE(e.properties, '$.question_length') AS FLOAT64) AS INT64) AS question_length,
  DATE(e.occurred_at, 'Asia/Seoul') AS kst_date,
  (e.automated OR i.session_id IS NOT NULL) AS internal
FROM (SELECT * FROM sink UNION ALL SELECT * FROM backfill) AS e
LEFT JOIN `{project}.{dataset}.internal_sessions` AS i
  USING (session_id)
