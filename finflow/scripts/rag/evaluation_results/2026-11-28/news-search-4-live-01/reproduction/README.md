# 뉴스 검색 재현 자료

이 폴더에는 4문항 실평가 당시 사용한 로컬 스크립트와 검토 입력을 바이트 단위로 동일하게 보존했다. 소스 기준 커밋은 `9e8dc0568683368bd26545d3957e10b404765008`이고, 4문항 질문 세트 SHA-256은 `da96bf800fbd6317683d9c11a9cddb2922e12a4ade324291a15de8322e2541b8`이다. 평가 스냅샷 세대는 `1795834875310250`이다. [실행 메타데이터](../run-metadata.json) · [보존 파일 해시](manifest.json)

| 파일 | 용도 |
| --- | --- |
| [trace_search.py](trace_search.py) | 저장 검색어와 시각을 기준으로 후보와 순위를 추적하는 오프라인 스크립트. 검색에 사용하는 ChromaDB는 해시를 확인한 임시 복제본이다. |
| [run_live.py](run_live.py) | 4문항 실제 실행에 사용한 스크립트 보존본. 당시 임시 오프라인 입력은 [저장된 순위 기록](../offline-rankings.json)과 동일하다. 결과 폴더의 덮어쓰기를 막는다. 아래 '보존 스크립트의 실행 조건'을 참고한다. |
| [generate_report.py](generate_report.py) | 저장된 두 실행의 결과와 오프라인 순위를 읽어 보고서를 생성하는 스크립트. |
| [ai-review-notes.json](ai-review-notes.json) | 기존 보고서 생성에 사용한 AI 검토 기록. |
| [live-news-search.patch](live-news-search.patch) | 이전 18문항 실행 소스에 적용한, 4문항 실평가 시점의 뉴스 검색 변경분. |

`live-news-search.patch`를 임시 디렉터리의 기준 소스에 적용해 두 변경 파일의 SHA-256을 실평가 메타데이터와 대조했다. 나머지 당시 작업트리 변경은 앞선 18문항 평가의 소스 패치에 있다. 실평가 시점의 코드와 이후 오프라인에서 보완한 코드는 각각의 검증 기록에 표시했다. [18문항 소스 패치](../../full-18-live-01/reproduction/frozen-code.patch) · [최종 오프라인 검증](../final-verification.md)

보고서는 임시 폴더에 `full-18-live-01/live-raw.json`과 `news-search-4-live-01/`의 `live-raw.json`, `run-metadata.json`, `offline-rankings.json`을 배치하고, `generate_report.py`에 임시 `news-search-4-live-01` 경로와 `ai-review-notes.json` 경로를 넘겨 재생했다. 생성된 `report.md`가 기존 보고서와 바이트 단위로 일치했다. [원래 보고서](../report.md)

공개 저장소에 올리며 `run-metadata.json`의 로컬 홈 경로를 `~/`로 바꿨다. 다른 값은 그대로이고, 바꾼 파일로도 보고서가 원본과 바이트 단위로 같게 재생된다. 원본과 공개본의 해시는 [매니페스트](manifest.json)의 `published_redaction`에 있다.

## 보존 스크립트의 실행 조건

`run_live.py`는 당시 파일을 바이트 그대로 보존한 기록이라, 지금 저장소에서 그대로 실행하면 멈춘다. 아래 목록은 스크립트의 `assert`와 파일 읽기를 순서대로 옮긴 것이다. 명령은 FinFlow 프로젝트 디렉터리 기준이다.

1. 실행 인자로 프로젝트 경로를 받는다: `python <이 폴더>/run_live.py <프로젝트 경로>`. 인자가 없으면 `IndexError`로 멈춘다.
2. 오프라인 입력을 고정 경로에서 읽는다. 저장소에는 이 파일이 없으므로 먼저 복사한다. 내용은 같다.
   `cp scripts/rag/evaluation_results/2026-11-28/news-search-4-live-01/offline-rankings.json /tmp/finflow_news_offline_verification_20261128.json`
3. 프로젝트 안에 `scripts/rag/evaluation_results/2026-11-28/`과 `full-18-live-01/`의 `cases.json`, `run-metadata.json`이 있어야 한다. 기준 커밋에는 이 기록이 없으므로 복사해 넣되, `news-search-4-live-01/`은 넣지 않는다(5번 참고).
4. 다음이 18문항 실행 당시와 같아야 한다.
   - `scripts/rag/evaluation_cases.json`의 SHA-256이 `feb02d67…`
   - git HEAD가 `9e8dc05`(`full-18-live-01/run-metadata.json`의 `git_commit`)
   - `src/news_retriever.py`와 `src/rag.py`만 당시 코드 해시와 다르고 나머지는 같음. 기준 커밋에 [18문항 소스 패치](../../full-18-live-01/reproduction/frozen-code.patch)를 적용한 뒤 [live-news-search.patch](live-news-search.patch)를 적용한 상태다.
   - `data/raw/naver_financial_news.json`이 없음
   - `data/chroma`의 파일 해시가 스냅샷 세대 `1795834875310250`의 기록과 같음
   - 프로젝트 `.env`에 `GEMINI_API_KEY`가 있고, 모델 설정이 `gemini-flash-latest`
   - Gemini 클라이언트의 재시도 횟수가 1회. 설치한 `google-genai` 버전에 따라 달라질 수 있다.
5. 결과 폴더 `news-search-4-live-01`을 `exist_ok=False`로 만든다. 이 검사는 시작 직후가 아니라 코드·ChromaDB를 임시 폴더로 복사하고 모듈을 불러온 뒤에 일어난다. 지금 저장소에는 이 폴더가 있으므로 먼저 다른 곳으로 옮겨 두어야 한다.

실제 Gemini를 다시 호출하지 않고 결과를 확인하려면 위의 보고서 재생 절차를 쓴다.
