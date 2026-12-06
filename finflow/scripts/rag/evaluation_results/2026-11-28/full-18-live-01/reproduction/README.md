# 18문항 평가 재현 자료

이 폴더는 2026년 11월 28일 실행 보존본이다. 기준은 Git HEAD `9e8dc0568683368bd26545d3957e10b404765008`, 스냅샷 세대 `1795834875310250`, 요청 모델 `gemini-flash-latest`다. 저장된 Gemini 응답은 모두 `gemini-3.8-flash`로 기록돼 있다. 고정 질문 세트 SHA-256은 `feb02d673d57a923747f8364a108f091a521e621c246821b94765a702ef11bdf`다. [고정 질문 세트](../cases.json) · [실행 메타데이터](../run-metadata.json) · [재현 해시 매니페스트](manifest.json)

| 파일 | 내용 |
| --- | --- |
| [run_live.py](run_live.py) | 당시 `/tmp`에서 사용한 실평가 스크립트의 바이트 동일 보존본. 코드와 색인을 일시 복제하고 18개 질문을 한 번씩 호출했다. 같은 이름의 결과 폴더 생성은 `exist_ok=False`로 보호한다. |
| [generate_report.py](generate_report.py) | 당시 `/tmp`에서 사용한 오프라인 보고서·집계 생성 스크립트. |
| [ai-review-notes.json](ai-review-notes.json) | 원래 보고서 생성에 입력된 AI 문항별 관찰 기록. |
| [frozen-code.patch](frozen-code.patch) | 기준 커밋에서 실행 당시 복제한 소스로 재구성하는 패치. 저장소 루트 기준 경로를 사용한다. |
| [manifest.json](manifest.json) | 위 파일과 원본 결과, 질문, 코드의 해시 및 재현 검증 결과. |

패치에는 당시 검색기가 사용한 `src/retriever.py`와 답변용 `src/prompt.py`의 추적 파일 변경, 당시 미추적 상태였던 실제 CLI `scripts/rag/evaluate.py`가 들어 있다. 실행 스크립트가 `src` 전체를 고정했기 때문에 당시 미추적 `src/news_snapshot.py`도 포함한다. 그 파일의 스냅샷 갱신은 이 CLI 호출 경로에서 사용되지 않았다. 거리 수정은 운영에 이미 있던 `4f884d7`의 변경을 오래된 로컬 작업트리에 반영한 것이다. [배포 코드 출처](../../post-keyword-distance/deployment-provenance.json)

## 오프라인 재현

FinFlow 프로젝트 디렉터리에서 실행하는 보고서 재생 명령이다. 임시 폴더에서 원본 `report.md`와 `summary.json`을 바이트 단위로 동일하게 생성해 검증했다.

```sh
finflow_run=scripts/rag/evaluation_results/2026-11-28/full-18-live-01
finflow_rebuild=$(mktemp -d)
cp "$finflow_run/live-raw.json" "$finflow_run/run-metadata.json" \
  "$finflow_run/request-audit.json" "$finflow_rebuild/"
.venv/bin/python "$finflow_run/reproduction/generate_report.py" \
  "$finflow_rebuild" "$finflow_run/reproduction/ai-review-notes.json"
cmp "$finflow_run/report.md" "$finflow_rebuild/report.md"
cmp "$finflow_run/summary.json" "$finflow_rebuild/summary.json"
```

소스 재현은 별도 임시 디렉터리에 기준 커밋의 파일을 꺼내 `git apply --check`와 `git apply`로 패치를 적용했다. 재구성한 Python 파일 13개는 당시 실행 메타데이터의 해시와 모두 일치했다. 평가에서 사용한 색인은 프로젝트의 `data/chroma`에 있으며 전체 파일 해시는 실행 메타데이터에 있다. 실평가 보존본은 프로젝트 설정의 Gemini 키를 실행 시점에 읽는다. 재현 폴더에는 스크립트, 패치, 해시, AI 검토 기록을 저장했다. [원본 결과](../live-raw.json)

## 확인 주체

사용자는 18문항 실제 평가 완료와 결과를 확인했다고 알렸다. 문항별 수동 판정이나 원문 근거 대조에 대한 사용자 기록은 제공되지 않았다. 보존한 문항별 관찰과 후속 개선 검토는 AI가 작성했다. [후속 검토](../priority-review.md)

공개 저장소에 올리며 `run-metadata.json`의 로컬 홈 경로를 `~/`로 바꿨다. 다른 값은 그대로이고, 바꾼 파일로도 보고서가 원본과 바이트 단위로 같게 재생된다. 원본과 공개본의 해시는 [매니페스트](manifest.json)의 `published_redaction`에 있다.
