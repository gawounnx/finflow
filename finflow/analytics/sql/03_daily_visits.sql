-- 하루(KST) 집계. 배포 검증·측정 세션(internal)은 뺀다.
CREATE OR REPLACE VIEW `{project}.{dataset}.daily_visits` AS
SELECT
  kst_date,
  COUNT(*) AS sessions,
  COUNTIF(questions > 0) AS question_sessions,
  ROUND(SAFE_DIVIDE(COUNTIF(questions > 0), COUNT(*)), 3) AS question_rate,
  SUM(questions) AS questions,
  ROUND(AVG(dwell_seconds), 1) AS avg_dwell_seconds,
  LOGICAL_AND(has_heartbeat_tracking) AS dwell_tracked_with_heartbeat
FROM `{project}.{dataset}.sessions`
WHERE NOT internal
GROUP BY kst_date
