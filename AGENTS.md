# FinFlow 검증 규칙

## 1. 검색·프롬프트 변경
- 튜닝에 쓰지 않은 Holdout에서 검색 순위를 확인하고, 같은 변경에 대해 E2E 답변 회귀도 함께 실행한다.
- 동일한 스냅샷과 기준 시각으로 Hit@3·MRR@3, 근거 없는 단정, 직접 근거 부족 고지를 전후 비교한다.
- 개발셋 성능이 올라가도 Holdout 회귀가 있으면 원인을 확인하고 수정한 뒤 다시 검증한다.
- [Holdout·E2E 검증 사례](finflow/scripts/rag/evaluation_results/2026-12-11-market-cause-holdout-e2e/report.md)

## 2. 파이프라인·프롬프트 변경 배포
- Cloud Run 앱과 뉴스 Job 이미지를 동일한 커밋에서 빌드하고 같은 배포에 반영한다.
- 뉴스 Job 실행 결과에서 스냅샷과 예시 답변 번들이 생성됐는지 확인한다.
- 앱의 트래픽 0% 태그 리비전에서 헬스 체크, 예시·직접 입력 경로, Cloud Logging 오류를 확인한 뒤 트래픽을 전환한다.
- [앱·Job 배포 검증 사례](finflow/docs/deployments/2026-12-11-ead4341/README.md)

## 3. UI 여백·레이아웃 변경
- 브라우저의 `getBoundingClientRect()`와 계산된 스타일로 원인 요소와 실제 간격을 측정한다.
- 같은 뷰포트의 데스크톱·모바일 전후 스크린샷을 대조해 겹침과 여백을 확인한다.
- [보정 후 데스크톱 화면](finflow/docs/screenshots/2026-12-11-ui-redesign/desktop-1440x900-landing-spacing-fix.png)
