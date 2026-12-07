-- 이벤트 하나 = 한 줄. 로그 싱크 테이블과 싱크 이전 이벤트(backfill)를 합친다.
--   run_googleapis_com_stdout : 로그 싱크 finflow-app-events가 적재. 앱이 남긴 JSON 한 줄
--                               (jsonPayload.log_type = 'finflow_event')만 쓴다.
--   backfill_events           : 싱크 이전 이벤트. 수집 서버 전송이 실패할 때 앱이 로그에 남긴
--                               "[전송 payload]" 줄을 옮겨 넣은 것(2026-11-22~).
--   internal_sessions         : 배포 검증·측정 스크립트 세션. internal = TRUE로 표시한다.
-- internal = 자동화 브라우저(automated) 또는 운영자 본인 기기(internal_device) 또는 internal_sessions.
-- internal_device는 2026-12-07 배포부터 남는다. 그 전 이벤트는 FALSE로 본다(소급하지 않음).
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
    IFNULL(jsonPayload.internal_device, FALSE) AS internal_device,
    resource.labels.revision_name AS revision,
    'log_sink' AS source
  FROM `{project}.{dataset}.run_googleapis_com_stdout`
  WHERE jsonPayload.log_type = 'finflow_event'
  -- 싱크는 같은 로그 항목을 두 번 이상 적재할 때가 있다(스트리밍 재시도. 2026-12-07 검증에서
  -- 새 필드로 스키마가 늘어날 때 같은 insertId가 4번 들어왔다). 로그 항목 하나만 남긴다.
  QUALIFY ROW_NUMBER() OVER (PARTITION BY insertId ORDER BY timestamp) = 1
),
backfill AS (
  SELECT
    b.occurred_at, b.event_type, b.session_id, b.page,
    TO_JSON_STRING(b.properties) AS properties,
    FALSE AS automated, FALSE AS internal_device, b.revision, b.source
  FROM `{project}.{dataset}.backfill_events` AS b
  -- 같은 이벤트가 싱크에도 있으면 싱크 쪽만 쓴다(두 번 세지 않게). 시각으로 자르지 않는 이유:
  -- 새 코드가 일부 리비전에만 있는 동안(태그 검증, 배포 중) 옛 형식으로만 남는 이벤트도 있다.
  WHERE NOT EXISTS (
    SELECT 1 FROM sink AS s
    WHERE s.session_id = b.session_id
      AND s.event_type = b.event_type
      AND s.occurred_at = b.occurred_at
  )
)
SELECT
  e.*,
  CAST(SAFE_CAST(JSON_VALUE(e.properties, '$.question_length') AS FLOAT64) AS INT64) AS question_length,
  DATE(e.occurred_at, 'Asia/Seoul') AS kst_date,
  (e.automated OR e.internal_device OR i.session_id IS NOT NULL) AS internal
FROM (SELECT * FROM sink UNION ALL SELECT * FROM backfill) AS e
LEFT JOIN `{project}.{dataset}.internal_sessions` AS i
  USING (session_id)
